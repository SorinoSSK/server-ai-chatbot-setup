# =============================================================================
# File        : session_worker.py
# Description : Owns per-session task routing, coalescing, and lifecycle for the Bot Sanctuary application.
# Author      : SorinoSSK
# Created On  : 2026-09-09
#
# Features    :
#   - SessionWorker - one long-lived worker per session_id, coalescing queued messages into combined turns.
#   - Session registry management, including per-session on-disk directory lifecycle.
#   - Startup re-run of every task a prior run left unfinished, once per task.
#   - Admin-triggered and optional scheduled global session resets.
#   - Optional scheduled daily summary of every active session, queued behind that session's waiting messages.
#   - Graceful per-session and application-wide shutdown that drains outstanding work before exiting.
#   - Hands each coalesced batch off to utils_calls/call_dispatch_handler.py for the actual Call pipeline run -
#     unless it's recognised as a git repository reference, in which case it's handed to
#     utils_workspace/repository_pull.py instead (§6 Phase 2, CODE_TODO.md).
#   - Runs a session_compact_request on its own, in order with the session's other messages.
#
# Notes       :
#   - stop() abandons whatever remains queued; shutdown()/retire() both drain it fully before exiting.
#   - A session's on-disk directory is only ever removed via clear_session_directory(), never on worker creation.
#   - A global session reset may only be triggered by a whitelisted admin command or the optional daily schedule.
#   - The Call pipeline handed off to is Chat-only for now, with no handoff between Calls - see CODE_TODO.md.
#   - _process_batch() resolves coding_allowed per turn, from the coalesced batch's own final task_id, failing
#     closed (False) if the field is absent - enforced downstream by call_dispatch_handler.py::message_dissect()
#     against a call pass's own requested target_call (§5 Phase 6 plan, CODE_TODO.md).
#   - _process_batch() also only ever attempts repository_pull.extract_repository_reference() when
#     coding_allowed is True - a session without it never reaches the classifier at all, mirroring the same
#     tiered-access gate as the Call pipeline's own handoff enforcement (§6 Phase 2, CODE_TODO.md).
#   - clear_session_directory() only ever removes under settings.SESSION_DIR - settings.WORKSPACE_DIR (a sibling of SESSION_DIR under DATA_DIR, see config.py) is structurally untouched by it, deliberately - a repository workspace's own lifetime is the application's, not a session's, and the function should never be changed to reach into it (§6 Phase 1 plan, CODE_TODO.md).
#   - See README.md for the full coalescing, task tracking, and session reset design.
#
# =============================================================================
# I M P O R T   H E A D E R

import shutil
import logging
import queue
import threading

from datetime import time, timedelta

from ...config import settings
from ..utilities import application_time
from ..utils_agents.agent_interface import terminate_session
from ..utils_calls import call_dispatch_handler
from ..utils_workspace import repository_pull
from ..utils_postgres.active_task import UnfinishedTask, get_unfinished_tasks, mark_task_active, mark_task_complete, mark_task_rerun

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Task payload fields that can hold a media URL.
_MEDIA_URL_FIELDS = ("image_url", "video_url", "file_url")

# Messages handled by rerun_unfinished_tasks(), so a redelivered copy of one is not processed again.
_rerun_messages: list[dict] = []

_sessions: dict[str, "SessionWorker"] = {}
_sessions_lock = threading.Lock()

# Tracks a currently in-progress global session reset sweep - the set of session_ids signalled to retire that haven't yet reported back in.
# Non-empty means a sweep is in progress; a further reset request arriving while non-empty is rejected rather than accepted.
_pending_retirements: set[str] = set()
_sweep_lock = threading.Lock()

# Signals the background loop started by start_session_reset_schedule() to stop.
_session_reset_schedule_stop_event = threading.Event()
_session_reset_schedule_thread: threading.Thread | None = None

# Signals the background loop started by start_session_summary_schedule() to stop.
_session_summary_schedule_stop_event = threading.Event()
_session_summary_schedule_thread: threading.Thread | None = None

# Inbox item type for the timed summary. Only ever queued by this application itself.
_TIMED_SUMMARY_TYPE = "timed_summary"

# =============================================================================

def get_or_create_session_worker(session_id: str) -> "SessionWorker":
    """
    Retrieves the SessionWorker owning session_id, creating and starting one if this is a new session.

    Args:
        session_id (str):
            Session identifier to look up or create a worker for.

    Returns:
        SessionWorker:
            The existing or newly created worker for this session.
    """
    with _sessions_lock:
        worker = _sessions.get(session_id)
        if worker is None:
            worker = SessionWorker(session_id)
            _sessions[session_id] = worker
            worker.start()
            logger.info(f"Created SessionWorker for session_id={session_id}.")
        else:
            logger.debug(f"Reusing existing SessionWorker for session_id={session_id}.")

        return worker

def clear_session_directory(session_id: str) -> None:
    """
    Removes session_id's entire on-disk session directory, and terminates any live LLM session anchored to it.

    Args:
        session_id (str):
            Session identifier whose on-disk directory should be removed.

    Returns:
        None

    Notes:
        - Best-effort - a failure to remove the directory is logged but non-fatal.
        - Only called once a session's turn(s) are confirmed finished, never while one could still be in flight.
    """
    session_root = settings.SESSION_DIR / session_id
    terminate_session(session_root)

    try:
        shutil.rmtree(session_root)
    except FileNotFoundError:
        logger.debug(f"No on-disk session directory existed for session_id={session_id} - nothing to remove.")
    except Exception:
        logger.exception(f"Failed to remove on-disk session directory for session_id={session_id}.")
    else:
        logger.info(f"Removed on-disk session directory for session_id={session_id}.")

def remove_session_worker(session_id: str) -> "SessionWorker | None":
    """
    Removes and returns the SessionWorker owning session_id, if one exists.

    Args:
        session_id (str):
            Session identifier to remove.

    Returns:
        SessionWorker | None:
            The removed worker, if one existed; otherwise None.

    Notes:
        - Removal from the registry does not stop the worker's thread - the caller is responsible for calling stop() on it.
    """
    with _sessions_lock:
        return _sessions.pop(session_id, None)

def rerun_unfinished_tasks() -> None:
    """
    Re-runs every task a prior run left unfinished, or asks the user to resend it if it cannot be re-run.

    Args:
        None

    Returns:
        None

    Raises:
        OperationalError:
            If the unfinished tasks cannot be read.

    Notes:
        - Intended to run once at startup, before the message consumer starts.
        - A task is re-run once only, and not if it has expired or has no saved message.
        - A session's tasks are re-run together, oldest first, as one turn.
        - Errors are published before anything is queued, so the step can safely be repeated if RabbitMQ is lost.
    """
    from ..utils_queue.queue import RabbitMQPublisher

    tasks = get_unfinished_tasks()
    if not tasks:
        logger.info("No unfinished tasks found at startup - nothing to re-run.")
    else:
        _rerun_messages.extend(message for task in tasks for message in task.messages if message not in _rerun_messages)

        by_session: dict[str, list[UnfinishedTask]] = {}
        publisher = RabbitMQPublisher()
        try:
            for task in tasks:
                if task.messages and task.attempts == 0 and not task.expired:
                    by_session.setdefault(task.session_id, []).append(task)
                elif publisher.publish({
                    "task_id": task.task_id,
                    "session_id": task.session_id,
                    "type": "error",
                    "error_type": "task_interrupted",
                    "message": "I was interrupted before I could answer. Please send that again."
                }):
                    mark_task_complete(task.task_id)
                    logger.warning(f"Closed unfinished task_id={task.task_id} for session_id={task.session_id} without a re-run (attempts={task.attempts}, expired={task.expired}, messages={len(task.messages)}).")
                else:
                    logger.error(f"Failed to close unfinished task_id={task.task_id} for session_id={task.session_id} - will retry on next application startup.")
        finally:
            publisher.close()

        for session_id, session_tasks in by_session.items():
            for task in session_tasks:
                mark_task_rerun(task.task_id)
            get_or_create_session_worker(session_id).resubmit([message for task in session_tasks for message in task.messages])
            logger.warning(f"Re-running {len(session_tasks)} unfinished task(s) for session_id={session_id}.")

def session_clear_response(task_id: str) -> None:
    """
    Responds to an accepted session_clear_request by publishing the corresponding session_reset.

    Published before any session is actually cleared, so telegram_gateway need not wait for the clearing sweep to finish.

    Args:
        task_id (str):
            The task_id the session_clear_request arrived on.

    Returns:
        None

    Notes:
        - A failed publish is not retried or backstopped - see README.md's Limitations.
    """
    from ..utils_queue.queue import RabbitMQPublisher

    publisher = RabbitMQPublisher()
    try:
        if publisher.publish({"task_id": task_id, "type": "session_reset"}):
            logger.info(f"Accepted session_clear_request (task_id={task_id}) - published session_reset.")
        else:
            logger.error(f"Failed to publish session_reset for accepted session_clear_request (task_id={task_id}) - telegram_gateway will not learn this request was accepted.")
    finally:
        publisher.close()

def _reject_session_clear_request(task_id: str, session_id: str | None) -> None:
    """
    Rejects an inbound session_clear_request because a sweep is already in progress.

    Closes out the rejected request's own task_id with a literal error reply, and does nothing else - the currently in-progress sweep is left untouched.

    Args:
        task_id (str):
            The task_id the rejected session_clear_request arrived on.

        session_id (str | None):
            The requesting session, which telegram_gateway uses to find the chat.

    Returns:
        None

    Notes:
        - Sent as an error, not a silent completion, so the requesting admin sees why nothing happened.
    """
    from ..utils_queue.queue import RabbitMQPublisher

    publisher = RabbitMQPublisher()
    try:
        payload = {
            "task_id": task_id,
            "session_id": session_id,
            "type": "error",
            "error_type": "session_reset_in_progress",
            "message": "A global session reset is already in progress - please try again once it finishes."
        }
        if publisher.publish(payload):
            logger.info(f"Rejected session_clear_request (task_id={task_id}) - a session_clear_request sweep is already in progress.")
        else:
            logger.error(f"Failed to publish rejection for session_clear_request (task_id={task_id}) while a sweep was already in progress - its task_id may hang on telegram_gateway's side.")
    finally:
        publisher.close()

def _report_retirement(session_id: str) -> None:
    """
    Reports that session_id has finished retiring, clearing it from the currently in-progress sweep.

    Args:
        session_id (str):
            The session_id that just finished retiring.

    Returns:
        None

    Notes:
        - A no-op (logged) if session_id was not actually part of a pending sweep.
        - The sweep is considered complete once every signalled session has reported in this way.
    """
    with _sweep_lock:
        if session_id not in _pending_retirements:
            logger.debug(f"SessionWorker for session_id={session_id} retired, but is not part of any currently in-progress session_clear_request sweep - report ignored.")
            return
        else:
            _pending_retirements.discard(session_id)
            remaining = len(_pending_retirements)

    if remaining == 0:
        logger.info(f"session_id={session_id} was the last pending retirement - session_clear_request sweep complete.")
    else:
        logger.info(f"session_id={session_id} retired - sweep still waiting on {remaining} more session(s).")

def _begin_session_clear_sweep() -> "list[SessionWorker] | None":
    """
    Decides atomically whether a new global session reset sweep may begin, snapshotting every currently active SessionWorker if so.

    Shared by both an inbound session_clear_request and the optional timed schedule, so the accept/reject decision and the snapshot step are made in exactly one place regardless of which one is asking.

    Args:
        None

    Returns:
        list[SessionWorker] | None:
            The snapshot of every SessionWorker to retire, possibly empty, if accepted; None if a sweep is already in progress and this attempt must be rejected/skipped instead.
    """
    with _sweep_lock:
        if _pending_retirements:
            return None
        else:
            with _sessions_lock:
                snapshot = list(_sessions.values())
            _pending_retirements.update(worker.session_id for worker in snapshot)
            return snapshot

def _push_scheduled_session_reset() -> None:
    """
    Publishes the session_reset for a scheduled timed reset, immediately, before anything is actually cleared.

    Args:
        None

    Returns:
        None

    Notes:
        - Carries no task_id, since a timed reset has no requesting task to echo back.
        - A failed publish is not retried - the next scheduled occurrence (24h later) is the retry.
        - Uses its own disposable RabbitMQPublisher, same pattern as session_clear_response().
    """
    from ..utils_queue.queue import RabbitMQPublisher

    publisher = RabbitMQPublisher()
    try:
        if publisher.publish({"task_id": None, "type": "session_reset"}):
            logger.info("Published scheduled session_reset (SESSION_RESET_TIME).")
        else:
            logger.error("Failed to publish scheduled session_reset (SESSION_RESET_TIME) - telegram_gateway will not learn a reset just began.")
    finally:
        publisher.close()

def handle_session_clear_request(task_id: str, session_id: str | None) -> None:
    """
    Accepts or rejects an inbound session_clear_request, decided purely by whether a sweep is already in progress.

    On accept, publishes session_reset and signals every currently active session to retire, concurrently. On reject, the request's own task_id is closed with an error and the in-progress sweep is left untouched.

    Args:
        task_id (str):
            The task_id the session_clear_request arrived on, already validated non-empty by the caller.

        session_id (str | None):
            The requesting session, passed on if the request is rejected.

    Returns:
        None

    Notes:
        - An empty snapshot (no active SessionWorkers at all) is accepted the same as any other - there is simply nothing to wait for, so the next request is immediately eligible too.
    """
    snapshot = _begin_session_clear_sweep()
    if snapshot is None:
        _reject_session_clear_request(task_id, session_id)
    else:
        session_clear_response(task_id)
        if not snapshot:
            logger.info("session_clear_request accepted - no active SessionWorkers to clear.")
        else:
            for worker in snapshot:
                worker.retire()
            logger.info(f"session_clear_request accepted - signalled {len(snapshot)} active SessionWorker(s) to retire.")

def trigger_timed_session_reset() -> None:
    """
    Fires the optional daily timed global session reset, sharing the same accept/reject sweep mechanism as an inbound session_clear_request.

    Args:
        None

    Returns:
        None

    Notes:
        - Publishes session_reset with no task_id, since there is no requesting task to echo back. telegram_gateway has no authority to initiate this itself - it only ever reacts to whichever trigger produced it.
        - If a sweep is already in progress, this occurrence is silently skipped rather than rejected - there is no requesting task_id to notify of anything. The next scheduled occurrence (24h later) is the retry.
        - Called only by the background loop started by start_session_reset_schedule().
    """
    snapshot = _begin_session_clear_sweep()
    if snapshot is None:
        logger.info("Skipped scheduled session reset (SESSION_RESET_TIME) - a session_clear_request sweep is already in progress.")
    else:
        _push_scheduled_session_reset()
        if not snapshot:
            logger.info("Scheduled session reset (SESSION_RESET_TIME) accepted - no active SessionWorkers to clear.")
        else:
            for worker in snapshot:
                worker.retire()
            logger.info(f"Scheduled session reset (SESSION_RESET_TIME) accepted - signalled {len(snapshot)} active SessionWorker(s) to retire.")

def _seconds_until_next(daily_time: time) -> float:
    """
    Computes the number of seconds from now until the next occurrence of a daily wall-clock time.

    Args:
        daily_time (time):
            The hour and minute to wait for.

    Returns:
        float:
            Seconds until the next occurrence - today's, if it hasn't passed yet; otherwise tomorrow's.

    Notes:
        - "now" comes from application_time(), timezone-aware and anchored to settings.TZ - daily_time itself is a plain hour/minute, interpreted as a wall-clock time in that same zone.
        - A target exactly equal to now (the boundary itself) is treated as already passed, rolling to tomorrow - avoids a zero-second wait firing twice back to back.
    """
    now = application_time()
    target = now.replace(hour=daily_time.hour, minute=daily_time.minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)

    return (target - now).total_seconds()

def _session_reset_schedule_loop() -> None:
    """
    Background loop calling trigger_timed_session_reset() once every 24h at settings.SESSION_RESET_TIME, until stop_session_reset_schedule() is called.

    Args:
        None

    Returns:
        None

    Notes:
        - Recomputes the wait duration to the next occurrence on every iteration, rather than assuming a fixed 24h period - keeps this correct however far through the day it happened to start.
    """
    while not _session_reset_schedule_stop_event.wait(_seconds_until_next(settings.SESSION_RESET_TIME)):
        trigger_timed_session_reset()

def start_session_reset_schedule() -> None:
    """
    Starts the background daily timed session reset loop, if SESSION_RESET_TIME is configured and one is not already running.

    Args:
        None

    Returns:
        None

    Notes:
        - No-op (logged at info) if SESSION_RESET_TIME is unset - the default, meaning no timed reset at all.
        - No-op if already running (defensive guard, not the primary check) - mirrors the style of other start_*() functions in this codebase (e.g. telegram_gateway's start_pending_reset_ceiling_sweep()).
        - Runs until stop_session_reset_schedule() is called.
    """
    global _session_reset_schedule_thread

    if settings.SESSION_RESET_TIME is None:
        logger.info("SESSION_RESET_TIME is unset - no timed session reset scheduled.")
    elif _session_reset_schedule_thread is not None and _session_reset_schedule_thread.is_alive():
        return
    else:
        _session_reset_schedule_stop_event.clear()
        _session_reset_schedule_thread = threading.Thread(target=_session_reset_schedule_loop, daemon=True)
        _session_reset_schedule_thread.start()
        logger.info(f"Started timed session reset schedule - next at {settings.SESSION_RESET_TIME.strftime('%H:%M')} {settings.TZ} (daily).")

def stop_session_reset_schedule() -> None:
    """
    Stops the background timed session reset loop, if running.

    Args:
        None

    Returns:
        None

    Notes:
        - Does not wait for the loop to actually terminate - it will exit on its next wait() wake-up, which may be up to just under 24h away depending on SESSION_RESET_TIME. Harmless to call unconditionally even if SESSION_RESET_TIME is unset/the loop was never started - setting an Event nothing is waiting on is a no-op.
    """
    _session_reset_schedule_stop_event.set()

def trigger_timed_session_summary() -> None:
    """
    Queues the optional daily timed summary on every currently active session.

    Args:
        None

    Returns:
        None

    Notes:
        - telegram_gateway is not told, and no session is cleared.
        - The summary waits its turn in each session's own inbox, so messages already waiting are answered first and later ones afterwards.
        - Called only by the background loop started by start_session_summary_schedule().
    """
    with _sessions_lock:
        workers = list(_sessions.values())

    queued = sum(worker.queue_summary() for worker in workers)
    logger.info(f"Scheduled session summary (SESSION_SUMMARY_TIME) queued for {queued} of {len(workers)} active SessionWorker(s).")

def _session_summary_schedule_loop() -> None:
    """
    Background loop calling trigger_timed_session_summary() once every 24h at settings.SESSION_SUMMARY_TIME, until stop_session_summary_schedule() is called.

    Args:
        None

    Returns:
        None

    Notes:
        - Recomputes the wait duration on every iteration, the same as _session_reset_schedule_loop().
    """
    while not _session_summary_schedule_stop_event.wait(_seconds_until_next(settings.SESSION_SUMMARY_TIME)):
        trigger_timed_session_summary()

def start_session_summary_schedule() -> None:
    """
    Starts the background daily timed session summary loop, if SESSION_SUMMARY_TIME is configured and one is not already running.

    Args:
        None

    Returns:
        None

    Notes:
        - No-op (logged at info) if SESSION_SUMMARY_TIME is unset - the default, meaning no timed summary at all.
        - Runs until stop_session_summary_schedule() is called.
    """
    global _session_summary_schedule_thread

    if settings.SESSION_SUMMARY_TIME is None:
        logger.info("SESSION_SUMMARY_TIME is unset - no timed session summary scheduled.")
    elif _session_summary_schedule_thread is not None and _session_summary_schedule_thread.is_alive():
        return
    else:
        _session_summary_schedule_stop_event.clear()
        _session_summary_schedule_thread = threading.Thread(target=_session_summary_schedule_loop, daemon=True)
        _session_summary_schedule_thread.start()
        logger.info(f"Started timed session summary schedule - next at {settings.SESSION_SUMMARY_TIME.strftime('%H:%M')} {settings.TZ} (daily).")

def stop_session_summary_schedule() -> None:
    """
    Stops the background timed session summary loop, if running.

    Args:
        None

    Returns:
        None

    Notes:
        - Does not wait for the loop to terminate, and is harmless if it was never started, the same as stop_session_reset_schedule().
    """
    _session_summary_schedule_stop_event.set()

def shutdown_all_session_workers() -> None:
    """
    Signals every active SessionWorker to finish its outstanding work, then waits for each to stop.

    Args:
        None

    Returns:
        None

    Notes:
        - Intended to run once during application shutdown, after the message consumer has already stopped.
        - Distinct from SessionWorker.stop(), which abandons queued work instead of draining it.
        - Bounded by SESSION_SHUTDOWN_TIMEOUT_SECONDS per worker.
    """
    with _sessions_lock:
        workers = list(_sessions.values())

    if not workers:
        logger.info("No active SessionWorkers at shutdown - nothing to drain.")
    else:
        logger.info(f"Signalling {len(workers)} active SessionWorker(s) to finish their last queued task before shutdown.")
        for worker in workers:
            worker.shutdown()

        timeout = settings.SESSION_SHUTDOWN_TIMEOUT_SECONDS or None
        for worker in workers:
            worker._thread.join(timeout=timeout)
            if worker._thread.is_alive():
                logger.error(
                    f"SessionWorker for session_id={worker.session_id} did not finish within "
                    f"SESSION_SHUTDOWN_TIMEOUT_SECONDS={settings.SESSION_SHUTDOWN_TIMEOUT_SECONDS}s - "
                    f"abandoning it (process is exiting regardless)."
                )
            else:
                logger.info(f"SessionWorker for session_id={worker.session_id} finished its last task and stopped cleanly.")

def redact_media_urls(item: dict) -> dict:
    """
    Copies a task payload with its media URLs blanked, so that it can be stored.

    Args:
        item (dict):
            A decoded queue message.

    Returns:
        dict:
            A copy of item, with every media URL it carries replaced by an empty string.

    Notes:
        - A media URL embeds telegram_gateway's bot token, so it must never be stored.
    """
    return {key: "" if key in _MEDIA_URL_FIELDS else value for key, value in item.items()}

def _extract_item_text(item: dict) -> str:
    """
    Resolves the readable instruction text for a single coalesced batch item.

    Args:
        item (dict):
            One task payload from a coalesced batch.

    Returns:
        str:
            item["text"] if non-empty, otherwise a description built from a button_press, poll_answer, or delivery_failed field; otherwise an empty string.

    Notes:
        - button_press/poll_answer payloads always carry an empty text, so checking text first is safe.
        - poll_answer describes the answer by option index, relying on conversation history for meaning.
        - delivery_failed describes a previously rejected send, so the reply can retry it.
    """
    text = item.get("text") or ""
    if text:
        return text
    else:
        button_press = item.get("button_press")
        if button_press:
            purpose = button_press.get("purpose")
            payload = button_press.get("payload") or {}
            return f"[The user pressed a button - purpose: {purpose!r}, payload: {payload}.]"
        else:
            poll_answer = item.get("poll_answer")
            if poll_answer:
                indices = ", ".join(str(option_id) for option_id in poll_answer)
                return f"[The user answered the poll by selecting option index/indices: {indices}.]"
            elif item.get("type") == "delivery_failed":
                attempted_type = item.get("attempted_type")
                status_code = item.get("status_code")
                reason = item.get("reason")
                return (
                    f"[Your previous {attempted_type!r} reply failed to send - status_code={status_code}, "
                    f"reason: {reason}. Please try again, correcting the issue if possible.]"
                )
            else:
                return ""

def _extract_coding_allowed(batch: list[dict], final_task_id: str) -> bool:
    """
    Resolves the coding_allowed flag telegram_gateway stamped on a coalesced batch's own final task_id.

    Args:
        batch (list[dict]):
            One or more task payloads belonging to this session, oldest first.

        final_task_id (str):
            The batch's own final task_id (see _process_batch()) - whichever payload carries this task_id is
            this resolution's source, not simply batch's own last item positionally, in case they differ.

    Returns:
        bool:
            final_task_id's own payload's coding_allowed value, or False if that payload doesn't carry the
            field at all - an older/malformed payload, or a payload type telegram_gateway doesn't currently
            stamp it on (e.g. a poll_answer/delivery_failed push - see telegram_gateway's own CODE_TODO.md).

    Notes:
        - Fails closed - a missing field is treated as not permitted, never as permitted, matching
          telegram_gateway's own documented default ("False by default otherwise").
        - Searched from the end of batch, since final_task_id is itself resolved as the last occurrence of a
          task_id in batch, not necessarily its only occurrence - see _process_batch()'s own final_task_id derivation.
    """
    for item in reversed(batch):
        if item.get("task_id") == final_task_id:
            return item.get("coding_allowed", False)
    return False

def _close_intermediate_task_ids(task_ids: list[str], session_id: str) -> None:
    """
    Publishes a silent completion marker for every task_id, on a dedicated, disposable publish connection.

    Args:
        task_ids (list[str]):
            Every task_id in a coalesced batch except the last one.

        session_id (str):
            The session the batch belongs to.

    Returns:
        None

    Notes:
        - Runs on its own short-lived thread, so it does not delay the owning session worker.
    """
    from ..utils_queue.queue import RabbitMQPublisher

    publisher = RabbitMQPublisher()
    try:
        for task_id in task_ids:
            if publisher.publish({"task_id": task_id, "session_id": session_id, "type": "completed"}):
                mark_task_complete(task_id)
                logger.info(f"Closed intermediate coalesced task_id={task_id} (completed, no reply).")
            else:
                logger.error(f"Failed to close intermediate coalesced task_id={task_id} - it will remain open until a future session reset.")
    finally:
        publisher.close()

class SessionWorker:
    """
    Owns one session_id's entire task inbox end-to-end, for the worker's whole lifetime.

    Example:
        worker = get_or_create_session_worker(session_id)
        worker.submit(task_payload)
        ...
        worker.stop()
    """

    def __init__(self, session_id: str):
        from ..utils_queue.queue import RabbitMQPublisher

        self.session_id = session_id
        self.session_dir = settings.SESSION_DIR / session_id
        # Each entry is a list of messages.
        self.inbox: queue.Queue = queue.Queue(maxsize=settings.SESSION_INBOX_MAX_SIZE)
        self.dispatch_queue: queue.Queue = queue.Queue()
        self._publisher = RabbitMQPublisher()
        self._stop_event = threading.Event()
        self._shutdown_event = threading.Event()
        self._clear_event = threading.Event()
        # True once a turn has run since the last timed summary. Only used by this worker's own thread.
        self._used_since_summary = False
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"SessionWorker-{session_id}")

    def start(self) -> None:
        """
        Starts this worker's background thread.

        Args:
            None

        Returns:
            None
        """
        self._thread.start()

    def submit(self, data: dict) -> bool:
        """
        Queues a task payload for this session, durably recording its task_id and message first.

        Args:
            data (dict):
                A decoded queue message - a task, poll_timed_out, or delivery_failed payload.

        Returns:
            bool:
                True if queued successfully or already handled at startup; otherwise False if the inbox is full.

        Notes:
            - A full inbox drops the newest arrival and logs it critically, rather than blocking the shared message consumer.
            - The record is removed again if the inbox is full.
            - A message already handled by rerun_unfinished_tasks() is skipped once, since RabbitMQ redelivers one that was not acknowledged.
        """
        task_id = data.get("task_id")
        message = redact_media_urls(data)
        if message in _rerun_messages:
            _rerun_messages.remove(message)
            logger.warning(f"Skipped a redelivered message for session_id={self.session_id} (task_id={task_id}) - already handled at startup.")
            return True
        elif task_id:
            mark_task_active(task_id, self.session_id, message=message)
        else:
            logger.error(
                f"Received session-routed message with missing task_id for session_id={self.session_id} - "
                f"crash-recovery tracking skipped for it."
            )

        try:
            self.inbox.put_nowait([data])
        except queue.Full:
            logger.critical(
                f"Session inbox full (session_id={self.session_id}, max={settings.SESSION_INBOX_MAX_SIZE}) - "
                f"dropping task_id={task_id}."
            )
            if task_id:
                mark_task_complete(task_id)
            return False
        else:
            return True

    def resubmit(self, messages: list[dict]) -> None:
        """
        Queues messages that are already recorded, to be processed together.

        Args:
            messages (list[dict]):
                Saved task payloads belonging to this session, oldest first.

        Returns:
            None

        Notes:
            - Takes one place in the inbox, however many messages there are.
        """
        self.inbox.put(messages)

    def queue_summary(self) -> bool:
        """
        Queues a timed summary behind whatever is already waiting for this session.

        Args:
            None

        Returns:
            bool:
                True if queued; otherwise False if the inbox is full.

        Notes:
            - Not recorded as a task, so a summary lost to a crash is not re-run.
        """
        try:
            self.inbox.put_nowait([{"type": _TIMED_SUMMARY_TYPE}])
        except queue.Full:
            logger.warning(f"Session inbox full (session_id={self.session_id}) - skipped its timed summary.")
            return False
        else:
            return True

    def stop(self) -> None:
        """
        Signals this worker to stop after its current batch, without draining whatever else is queued.

        Args:
            None

        Returns:
            None

        Notes:
            - Immediate, not graceful - used when the session has already been cleared on telegram_gateway's side.
        """
        self._stop_event.set()

    def shutdown(self) -> None:
        """
        Signals this worker to finish processing whatever is currently queued, then stop.

        Args:
            None

        Returns:
            None

        Notes:
            - Does not block - the caller is responsible for joining this worker's thread afterwards.
        """
        self._shutdown_event.set()

    def retire(self) -> None:
        """
        Signals this worker to finish whatever is currently queued, then permanently retire.

        Removes itself from the session registry, clears its on-disk session directory, and terminates any live LLM session anchored to it once finished.

        Args:
            None

        Returns:
            None

        Notes:
            - A third terminal path alongside stop()/shutdown() - drains fully, including work already in progress.
            - Does not publish anything itself - session_reset is published once for the whole sweep it is part of.
            - Reports its own retirement once finished, which is what allows a global sweep to complete.
            - See README.md for the full session reset design.
        """
        self._clear_event.set()

    def _run(self) -> None:
        """
        Main loop - waits for a queued item, coalesces whatever else is ready, processes the batch, and repeats.

        Args:
            None

        Returns:
            None

        Notes:
            - stop() takes effect immediately, abandoning whatever remains queued.
            - shutdown()/retire() only take effect once the inbox is genuinely empty.
            - retire()'s own exit action runs here, once the loop actually exits.
        """
        while not self._stop_event.is_set():
            try:
                first = self.inbox.get(timeout=1)
            except queue.Empty:
                if self._shutdown_event.is_set() or self._clear_event.is_set():
                    break
                else:
                    continue
            else:
                batch = list(first)
                while True:
                    try:
                        batch.extend(self.inbox.get_nowait())
                    except queue.Empty:
                        break

                self._process_items(batch)

        self._publisher.close()

        if self._clear_event.is_set():
            remove_session_worker(self.session_id)
            clear_session_directory(self.session_id)
            _report_retirement(self.session_id)
            logger.info(f"SessionWorker for session_id={self.session_id} finished its last queued task and retired (session_cleared or a global session reset).")
        else:
            logger.info(f"SessionWorker for session_id={self.session_id} stopped.")

    def _process_items(self, items: list[dict]) -> None:
        """
        Processes queued messages in order, running each session_compact_request and timed summary on its own between the coalesced batches around it.

        Args:
            items (list[dict]):
                One or more payloads belonging to this session, oldest first.

        Returns:
            None
        """
        batch = []
        for item in items:
            if item.get("type") not in ("session_compact_request", _TIMED_SUMMARY_TYPE):
                batch.append(item)
            else:
                if batch:
                    self._process_batch(batch)
                    batch = []
                if item["type"] == _TIMED_SUMMARY_TYPE:
                    self._run_timed_summary()
                else:
                    call_dispatch_handler.execute_session_compact(self._publisher, self.session_id, item["task_id"], self.session_dir)

        if batch:
            self._process_batch(batch)

    def _run_timed_summary(self) -> None:
        """
        Runs a queued timed summary, unless it is not worth running.

        Args:
            None

        Returns:
            None

        Notes:
            - Skipped if no turn has run since the last one, or if this worker is shutting down or about to be cleared.
        """
        if self._shutdown_event.is_set() or self._clear_event.is_set():
            logger.info(f"session_id={self.session_id}: skipped its timed summary - this session is stopping.")
        elif not self._used_since_summary:
            logger.info(f"session_id={self.session_id}: skipped its timed summary - no new messages since the last one.")
        else:
            self._used_since_summary = False
            call_dispatch_handler.execute_timed_summary(self.session_id, self.session_dir)

    def _process_batch(self, batch: list[dict]) -> None:
        """
        Coalesces a batch of queued messages into a single turn, then runs and publishes that turn.

        Args:
            batch (list[dict]):
                One or more task payloads belonging to this session, oldest first.

        Returns:
            None

        Notes:
            - Every task_id in the batch except the last is closed out immediately.
            - The batch's text fields are combined into one input, as one continued thought.
            - coding_allowed is resolved once here, from the batch's own final task_id (see
              _extract_coding_allowed()), and handed to execute_dispatch_call() alongside the combined turn -
              enforced downstream against a call pass's own requested target_call (see this module's own header Notes).
            - When coding_allowed, the combined text is first checked for a recognised git repository reference
              (see repository_pull.extract_repository_reference() - §6 Phase 2, CODE_TODO.md). A recognised
              reference bypasses the Call pipeline entirely and is handed to
              repository_pull.execute_repository_pull() instead - this is the deterministic (non-LLM) classifier
              that decides between the two. Otherwise, the combined turn is delegated to
              call_dispatch_handler.execute_dispatch_call() for the normal Call pipeline run.
        """
        task_ids = [item.get("task_id") for item in batch if item.get("task_id")]
        if not task_ids:
            logger.error(f"session_id={self.session_id}: coalesced batch contained no usable task_id - dropped: {batch}")
        else:
            self._used_since_summary = True
            final_task_id = task_ids[-1]
            intermediate_task_ids = [task_id for task_id in task_ids if task_id != final_task_id]
            if intermediate_task_ids:
                threading.Thread(
                    target=_close_intermediate_task_ids,
                    args=(intermediate_task_ids, self.session_id),
                    daemon=True,
                    name=f"SessionWorker-{self.session_id}-closer"
                ).start()
            else:
                logger.debug(f"session_id={self.session_id}: single-task batch (task_id={final_task_id}) - no intermediate task_ids to close.")

            combined_text = "\n".join(text for text in (_extract_item_text(item) for item in batch) if text.strip())
            coding_allowed = _extract_coding_allowed(batch, final_task_id)

            repository_reference = repository_pull.extract_repository_reference(combined_text) if coding_allowed else None

            logger.info(
                f"session_id={self.session_id}: coalesced {len(batch)} message(s) (task_ids={task_ids}) into one "
                f"turn (final task_id={final_task_id}, coding_allowed={coding_allowed}, "
                f"repository_reference={repository_reference.raw_url if repository_reference else None!r})."
            )

            if repository_reference is not None:
                repository_pull.execute_repository_pull(self._publisher, self.session_id, final_task_id, repository_reference)
            else:
                call_dispatch_handler.execute_dispatch_call(self._publisher, self.session_id, final_task_id, combined_text, self.dispatch_queue, self.session_dir, coding_allowed)

# =============================================================================
