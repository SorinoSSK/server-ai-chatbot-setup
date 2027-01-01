# =============================================================================
# File        : gateway_inbound.py
# Description : File responsible for receiving incoming updates from the Telegram Bot API.
# Author      : SorinoSSK
# Created On  : 2026-08-29
#
# Features    :
#   - Long-polls the Telegram Bot API for new updates (messages, button presses, poll answers, etc.)
#   - Resolves incoming photo/video/document to a fetchable URL. Media with a non-blank caption is accepted straight away as a task input (caption = text); media without one is staged as a pending draft until an instruction (text) arrives, or the draft times out.
#   - Detects the global-reset admin command ("${BOT_NAME} refresh yourself", from a chat_id in SESSION_RESET_ALLOWED_CHAT_IDS) on a plain text message and pushes a session_clear_request instead of a normal task - see _is_reset_command()/_handle_system_command().
#   - Detects the summarise command ("${BOT_NAME} gather thoughts", from any allowed chat) on a plain text message, even while a draft is pending, and pushes a session_compact_request - see _is_summarise_command()/_handle_system_command().
#   - Answers the help command ("/help", from any allowed chat) with one button for each command that chat can use - see _is_help_command()/_handle_help_command().
#
# Notes       :
#   - Uses Telegram's getUpdates long polling method, not webhooks.
#   - Updates missing a chat_id/user_id, or from a chat not in TELEGRAM_ALLOWED_CHAT_IDS, are skipped (unauthorised chats get one reply - see utils_gatekeeper/gatekeeper.py).
#   - poll_answer updates carry no chat_id of their own and are routed separately - see _handle_poll_answer() - correlating instead via the poll_id saved in PostgreSQL (see utils_telegram/utilities/poll_response_handler.py).
#   - Captionless media is staged as a draft in PostgreSQL (see utils_postgres/user_draft.py) until a text update finalises it, or it times out - see utilities/image_draft_handler.py.
#   - Captioned media (caption non-blank after strip) never creates a draft and is checked before the pending-draft check, so it is pushed as its own task even while a draft is pending (the draft stays pending). An edited_message carrying a caption is ignored.
#   - Only one pending draft per session at a time.
#   - Album items (media_group_id) are never staged as a draft - the user is asked to resend one at a time; the reply is deduped per media_group_id.
#   - Accepted updates get a task_id via insert_task() before being queued - chat_id/user_id live only in PostgreSQL, with the task's session.
#   - offset only advances once an update is fully handled - a failed update is retried up to TELEGRAM_UPDATE_MAX_ATTEMPTS times, halting its batch meanwhile.
#
# =============================================================================
# I M P O R T   H E A D E R

import time
import json
import uuid
import logging
import requests
from psycopg2 import OperationalError
from psycopg2.errors import ForeignKeyViolation

from ...config import SystemCommand, settings
from ..utilities import ShutdownSignal
from ..utils_gatekeeper.gatekeeper import track_unauthorised_access
from ..utils_postgres.user_session import insert_session, get_chat_by_session
from ..utils_postgres.user_task import insert_task, delete_task
from ..utils_postgres.user_draft import insert_draft, get_draft, delete_draft
from ..utils_queue.queue import queue_push_task
from ..utils_session.session_reset_handler import push_system_command
from .gateway_outbound import send_message, log_sanitised_exception
from .utilities.typing_indicator import start_typing
from .utilities.image_draft_handler import (
    start_draft_timer,
    stop_draft_timer,
    continue_draft_timer
)
from .utilities.button_prompt_handler import validate_bot_callback
from .utilities.poll_response_handler import handle_poll_answer

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

_stop_polling_event = ShutdownSignal()

# Tracks failed attempts for the single update currently blocking offset advancement.
# In-memory only - never holds more than one entry, since a retry-pending update halts the batch (see poll_updates()) rather than letting others advance past it.
_update_attempts: dict[int, int] = {}

# Dedupes the "please resend one at a time" album reply per media_group_id - Telegram delivers each album item as its own separate update, all sharing one media_group_id.
# In-memory only - only ever touched from poll_updates()'s single thread, no lock needed.
_recent_media_groups: dict[str, float] = {}

# Maps a draft's media_type to the queue payload field it belongs in.
_MEDIA_FIELD_NAMES = {"image": "image_url", "video": "video_url", "file": "file_url"}

# =============================================================================

def _extract_chat_id(update: dict) -> int | None:
    """
    Extract the chat ID from a Telegram Update object, regardless of event type.

    Args:
        update (dict)

    Returns:
        int | None:
            The chat ID, or None if the event type carries no chat.

    Notes:
        - Covers message, edited_message, and callback_query only.
    """
    if "message" in update:
        return update["message"].get("chat", {}).get("id")
    elif "edited_message" in update:
        return update["edited_message"].get("chat", {}).get("id")
    elif "callback_query" in update:
        return update["callback_query"].get("message", {}).get("chat", {}).get("id")
    else:
        return None

def _extract_user_id(update: dict) -> int | None:
    """
    Extract the sender's user ID from a Telegram Update object, regardless of event type.

    Args:
        update (dict)

    Returns:
        int | None:
            The sender's user ID, or None if the event type carries no sender.

    Notes:
        - Covers message, edited_message, and callback_query only.
    """
    if "message" in update:
        return update["message"].get("from", {}).get("id")
    elif "edited_message" in update:
        return update["edited_message"].get("from", {}).get("id")
    elif "callback_query" in update:
        return update["callback_query"].get("from", {}).get("id")
    else:
        return None

def _summarise_update(update: dict) -> dict:
    """
    Builds a minimal, non-sensitive summary of an Update, safe for logging.

    Args:
        update (dict)

    Returns:
        dict:
            {"update_id", "event_type"}.

    Notes:
        - Logging the raw update dict risks writing sender PII (name, username, phone number for a shared contact) and free-text message content to disk logs - see NON_COMPLIANCE_REPORT.md CCR-002. Use this summary in log statements instead of the raw update.
    """
    if "message" in update:
        event_type = "message"
    elif "edited_message" in update:
        event_type = "edited_message"
    elif "callback_query" in update:
        event_type = "callback_query"
    elif "poll_answer" in update:
        event_type = "poll_answer"
    else:
        event_type = "unknown"

    return {"update_id": update.get("update_id"), "event_type": event_type}

def _extract_media(message: dict) -> dict | None:
    """
    Extracts photo/video/document details from a Telegram message, if present.

    Args:
        message (dict):
            The "message" (or "edited_message") object of an Update.

    Returns:
        dict | None:
            {"media_type", "file_id", "caption", "media_group_id"} or None if no media.

    Notes:
        - Photos arrive as an array of resolutions - the last entry is the largest.
    """
    if message.get("photo"):
        file_id = message["photo"][-1].get("file_id")
        media_type = "image"
    elif message.get("video"):
        file_id = message["video"].get("file_id")
        media_type = "video"
    elif message.get("document"):
        file_id = message["document"].get("file_id")
        media_type = "file"
    else:
        return None

    return {
        "media_type": media_type,
        "file_id": file_id,
        "caption": message.get("caption"),
        "media_group_id": message.get("media_group_id")
    }

def _resolve_file_url(file_id: str) -> str | None:
    """
    Resolves a Telegram file_id to a temporary, publicly-fetchable download URL via getFile.

    Args:
        file_id (str)

    Returns:
        str | None:
            The download URL if resolved successfully; otherwise None.

    Notes:
        - URL embeds the bot token and is only guaranteed valid for at least 1 hour - do not resolve it far in advance, and do not log it.
    """
    api_url = f"{settings.TELEGRAM_API_BASE_URL}/bot{settings.TELEGRAM_BOT_TOKEN}/getFile"

    for attempt in range(1, settings.TELEGRAM_SEND_MAX_ATTEMPTS + 1):
        try:
            response = requests.post(
                api_url,
                json={"file_id": file_id},
                timeout=settings.TELEGRAM_CLIENT_TIMEOUT
            )
            response.raise_for_status()
            file_path = response.json().get("result", {}).get("file_path")
            if not file_path:
                logger.error(f"getFile response for file_id={file_id} is missing file_path.")
                return None
            else:
                return f"{settings.TELEGRAM_API_BASE_URL}/file/bot{settings.TELEGRAM_BOT_TOKEN}/{file_path}"
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if attempt < settings.TELEGRAM_SEND_MAX_ATTEMPTS:
                logger.warning(f"Failed to resolve file_id={file_id} via getFile (attempt {attempt}/{settings.TELEGRAM_SEND_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.TELEGRAM_SEND_RETRY_DELAY)
            else:
                log_sanitised_exception(f"Failed to resolve file_id={file_id} via getFile after {settings.TELEGRAM_SEND_MAX_ATTEMPTS} attempts.")
                return None
        except requests.exceptions.RequestException:
            log_sanitised_exception(f"Failed to resolve file_id={file_id} via getFile. Not retrying.")
            return None

def _prune_recent_media_groups() -> None:
    """
    Removes media_group_id entries from _recent_media_groups older than settings.MEDIA_GROUP_DEDUPE_SECONDS.

    Args:
        None

    Returns:
        None
    """
    now = time.monotonic()
    for group_id, seen_at in list(_recent_media_groups.items()):
        if now - seen_at > settings.MEDIA_GROUP_DEDUPE_SECONDS:
            _recent_media_groups.pop(group_id, None)

def _should_reply_to_album(media_group_id: str) -> bool:
    """
    Determines whether an album reply should be sent for this media_group_id, deduping repeats.

    Args:
        media_group_id (str)

    Returns:
        bool:
            True if this is the first item seen for this media_group_id; otherwise False.

    Notes:
        - Pruned by age (MEDIA_GROUP_DEDUPE_SECONDS), not an "album finished" signal - Telegram gives no such signal.
        - Pruning itself happens in _handle_update().
    """
    if media_group_id in _recent_media_groups:
        return False
    else:
        _recent_media_groups[media_group_id] = time.monotonic()
        return True

def _send_still_curious(chat_id: int, media_type: str) -> None:
    """
    Replies that a pending draft's media is still on file, ignoring newly arrived media.

    Args:
        chat_id (int)

        media_type (str):
            "image" | "video" | "file" - used to word the reply message.

    Returns:
        None
    """
    send_message(
        chat_id,
        f"{settings.TELEGRAM_BOT_NAME} is still curious about the {media_type} you sent earlier - "
        f"is there anything you'd like {settings.TELEGRAM_BOT_NAME} to do with it?"
    )

def _ask_to_repeat(chat_id: int) -> None:
    """
    Asks the user to repeat a message that could not be handled.

    Args:
        chat_id (int)

    Returns:
        None
    """
    send_message(
        chat_id,
        f"Sorry, {settings.TELEGRAM_BOT_NAME} missed what you just said. "
        f"Could you repeat that, please?"
    )

def _matches_command(text: str, command: str) -> bool:
    """
    Checks whether text is the given command and nothing else.

    Args:
        text (str)

        command (str):
            The full command text - see the Chat Commands in config.py.

    Returns:
        bool:
            True if text, once normalised, exactly matches the normalised command; otherwise False.

    Notes:
        - Case-insensitive, with leading/trailing whitespace stripped and internal runs of whitespace collapsed - not a substring match, the normalised text must equal the normalised command in full.
        - Both sides of the comparison go through the identical normalisation, so a stray whitespace character in settings.TELEGRAM_BOT_NAME's configured value cannot silently make this function stop matching.
    """
    normalised_text = " ".join(text.split()).lower()
    normalised_command = " ".join(command.split()).lower()
    return normalised_text == normalised_command

def _is_reset_command(text: str) -> bool:
    """
    Checks whether text is the literal global-reset admin command - "${BOT_NAME} refresh yourself".

    Args:
        text (str)

    Returns:
        bool:
            True if text matches the command; otherwise False.

    Notes:
        - See _matches_command() for how text is compared.
    """
    return _matches_command(text, settings.COMMAND_RESET)

def _is_summarise_command(text: str) -> bool:
    """
    Checks whether text is the literal summarise command - "${BOT_NAME} gather thoughts".

    Args:
        text (str)

    Returns:
        bool:
            True if text matches the command; otherwise False.

    Notes:
        - See _matches_command() for how text is compared.
    """
    return _matches_command(text, settings.COMMAND_SUMMARY)

def _is_help_command(text: str) -> bool:
    """
    Checks whether text is the literal help command - "/help".

    Args:
        text (str)

    Returns:
        bool:
            True if text matches the command; otherwise False.

    Notes:
        - See _matches_command() for how text is compared.
    """
    return _matches_command(text, settings.COMMAND_HELP)

def _get_available_commands(chat_id: int, draft_pending: bool) -> list[str]:
    """
    Lists the commands a chat can use right now.

    Args:
        chat_id (int)

        draft_pending (bool):
            Whether media in this chat is waiting for an instruction.

    Returns:
        list[str]:
            The full text of each command, in display order.

    Notes:
        - The reset command is only listed for a chat in settings.SESSION_RESET_ALLOWED_CHAT_IDS, and not while a draft is pending, when its text would be read as the draft's instruction.
        - Only decides what is shown. _handle_update() checks the permission again when a command arrives.
    """
    commands = [settings.COMMAND_SUMMARY]
    if chat_id in settings.SESSION_RESET_ALLOWED_CHAT_IDS and not draft_pending:
        commands.append(settings.COMMAND_RESET)

    return commands

def _handle_help_command(chat_id: int, draft_pending: bool) -> None:
    """
    Replies with one button for each command the chat can use.

    Args:
        chat_id (int)

        draft_pending (bool):
            Whether media in this chat is waiting for an instruction.

    Returns:
        None

    Notes:
        - Pressing a button sends its text as the user's own message, so it is handled as if the command had been typed.
        - Answered by the gateway itself - no task is created and nothing is sent to the orchestrator.
    """
    send_message(
        chat_id,
        f"Here's what you can ask {settings.TELEGRAM_BOT_NAME} to do:",
        reply_markup={
            "keyboard": [[{"text": command}] for command in _get_available_commands(chat_id, draft_pending)],
            "resize_keyboard": True,
            "one_time_keyboard": True
        }
    )

def _handle_system_command(chat_id: int, session_id: str, command: SystemCommand) -> None:
    """
    Handles a system command - mints a real task_id (same as _push_task() would), then pushes the command instead of a normal task payload.

    Args:
        chat_id (int)

        session_id (str)

        command (SystemCommand):
            The command to handle.

    Returns:
        None

    Notes:
        - The caller confirms that the message text matches the command, and for a reset that chat_id is whitelisted - see _handle_update().
        - A reset does not special-case the requesting admin's own chat/session beyond this point - its own eventual open task is swept and resolved identically to any other chat's, once the orchestrator's session_reset comes back.
        - Mirrors _push_task()'s own failure-handling shape (apology message on a failed mint/push), for consistency.
        - A failed push deletes the just-created task - without this, the task_id would otherwise linger open for this chat indefinitely, with nothing ever going to close it.
    """
    try:
        task_id = insert_task(session_id)
    except (OperationalError, ForeignKeyViolation):
        task_id = None

    if not task_id:
        logger.error(f"Failed to create task for {command.value} from chat_id={chat_id}. Command dropped.")
        send_message(
            chat_id,
            f"{settings.TELEGRAM_BOT_NAME} have been working hard and might be sick. "
            f"Could you check on {settings.TELEGRAM_BOT_NAME}?"
        )
    elif not push_system_command(command, task_id, session_id, chat_id):
        logger.error(f"Failed to push {command.value} for chat_id={chat_id} (task_id={task_id}). Deleting the task. Command dropped.")
        delete_task(task_id)
        send_message(
            chat_id,
            f"{settings.TELEGRAM_BOT_NAME} is bedridden and will try to help you when "
            f"{settings.TELEGRAM_BOT_NAME} gets better."
        )
    else:
        start_typing(task_id, chat_id)
        logger.info(f"Pushed {command.value} task_id={task_id} for chat_id={chat_id} to the outbound queue.")

def _resolve_task_id(chat_id: int, session_id: str) -> str | None:
    """
    Creates a task for the session.

    Args:
        chat_id (int):
            Used only in this function's own log lines.

        session_id (str)

    Returns:
        str | None:
            The task_id; None if PostgreSQL cannot be reached, the session no longer exists or is waiting to be reset, or the task_id is not a valid UUID.
    """
    try:
        task_id = insert_task(session_id)
        if task_id is None:
            logger.warning(f"Session of chat_id={chat_id} is waiting to be reset. Task rejected.")
            return None
        else:
            uuid.UUID(task_id)
            return task_id
    except OperationalError:
        log_sanitised_exception(f"Failed to reach PostgreSQL for the task of chat_id={chat_id}.")
        return None
    except ForeignKeyViolation:
        logger.error(f"Session of chat_id={chat_id} no longer exists.")
        return None
    except ValueError:
        logger.error(f"Task of chat_id={chat_id} is not a valid UUID.")
        return None

def _push_task(chat_id: int, session_id: str, text: str, image_url: str = "", video_url: str = "", file_url: str = "") -> None:
    """
    Creates a task and pushes the task payload to RabbitMQ, notifying the user on failure.

    Args:
        chat_id (int)

        session_id (str)

        text (str)

        image_url (str, optional):
            Defaults to "".

        video_url (str, optional):
            Defaults to "".

        file_url (str, optional):
            Defaults to "".

    Returns:
        None

    Notes:
        - At most one of image_url/video_url/file_url is expected to be non-empty.
        - session_id is already resolved by _handle_update() and is mandatory on every outbound payload.
        - coding_allowed is always present on the payload - True if chat_id is in settings.SESSION_RESET_ALLOWED_CHAT_IDS, False otherwise (default).
        - start_typing() begins only after queue_push_task() succeeds.
        - A failed push deletes the just-created task, so it does not stay open.
    """
    task_id = _resolve_task_id(chat_id, session_id)
    if task_id is None:
        logger.error(f"Failed to resolve task_id for chat_id={chat_id}. Message dropped.")
        send_message(
            chat_id,
            f"{settings.TELEGRAM_BOT_NAME} is gathering some thoughts. "
            f"Could you get back to {settings.TELEGRAM_BOT_NAME} in a while?"
        )
        return
    else:
        if not queue_push_task({
            "task_id": task_id,
            "session_id": session_id,
            "text": text or "",
            "image_url": image_url or "",
            "video_url": video_url or "",
            "file_url": file_url or "",
            "coding_allowed": chat_id in settings.SESSION_RESET_ALLOWED_CHAT_IDS
        }):
            logger.error(f"Failed to push task_id={task_id} to RabbitMQ for chat_id={chat_id}. Deleting the task. Message dropped.")
            try:
                delete_task(task_id)
            except OperationalError:
                log_sanitised_exception(f"Failed to delete task_id={task_id} for chat_id={chat_id}.")

            send_message(
                chat_id,
                f"{settings.TELEGRAM_BOT_NAME} is bedridden and will try to help you when "
                f"{settings.TELEGRAM_BOT_NAME} gets better."
            )
        else:
            start_typing(task_id, chat_id)
            logger.info(f"Pushed task_id={task_id} for chat_id={chat_id} to the outbound queue.")

def _push_button_press(chat_id: int, purpose: str, payload: dict, task_id: str | None, session_id: str | None) -> None:
    """
    Pushes a validated button press to the outbound queue, against the task_id it was originally sent on.

    Args:
        chat_id (int)

        purpose (str):
            The button's caller-defined purpose tag (see button_prompt_handler.py::register_bot_button()).

        payload (dict):
            The button's caller-defined payload, carried through unchanged.

        task_id (str | None):
            The task_id the buttoned message was published against - not expected to be None for a bot_sanctuary-issued button in practice, since only "draft_continue" registers with task_id=None, and that purpose never reaches this function - see _handle_update().

        session_id (str | None):
            The session the buttoned message was sent for.

    Returns:
        None

    Notes:
        - Mirrors poll_response_handler.py::_push_poll_answer()'s task_id-reuse pattern for polls - never mints a new task_id, since bot_sanctuary already has this one open.
        - The press is dropped if the session no longer exists, since a reset has cleared the conversation it belongs to.
    """
    if not task_id:
        logger.error(f"Validated callback_query from chat_id={chat_id} for purpose={purpose!r} carries no task_id - button_press dropped.")
    else:
        chat = get_chat_by_session(session_id) if session_id else None
        if chat is None:
            logger.error(f"No session found for session_id={session_id} (task_id={task_id}). Button press dropped.")
        elif not queue_push_task({
            "task_id": task_id,
            "session_id": session_id,
            "text": "",
            "image_url": "",
            "video_url": "",
            "file_url": "",
            "button_press": {"purpose": purpose, "payload": payload}
        }):
            logger.error(f"Failed to push button_press for task_id={task_id} to RabbitMQ. Dropped.")
        else:
            logger.info(f"Pushed button_press (purpose={purpose!r}) for task_id={task_id} to RabbitMQ.")

def _handle_poll_answer(poll_answer: dict) -> None:
    """
    Routes a poll_answer update to poll_response_handler.py's debounce loop.

    Args:
        poll_answer (dict):
            Telegram's PollAnswer object - {"poll_id", "user", "option_ids", ...}.

    Returns:
        None

    Notes:
        - Carries no chat_id of its own - correlates back to one via the poll_id mapping created when the poll was sent (see message_handler.py::_handle_poll()).
          No separate TELEGRAM_ALLOWED_CHAT_IDS check is needed here, since that mapping only ever exists for a poll the gateway itself sent to an already-authorised chat.
        - A poll_id with no active timer (unknown, already closed, or expired) is logged and ignored, rather than treated as an error.
    """
    poll_id = poll_answer.get("poll_id")
    user_id = (poll_answer.get("user") or {}).get("id")
    option_ids = poll_answer.get("option_ids") or []

    if not poll_id or user_id is None:
        logger.warning(f"Ignored invalid poll_answer update: {poll_answer}")
    elif not handle_poll_answer(poll_id, user_id, option_ids):
        logger.warning(f"Received poll_answer for unknown/already-closed poll_id={poll_id}.")

def _resolve_session_id(chat_id: int, user_id: int) -> str | None:
    """
    Retrieves the user's session in the chat, creating it if there is none.

    Args:
        chat_id (int)

        user_id (int)

    Returns:
        str | None:
            The session_id; None if PostgreSQL cannot be reached or the session_id is not a valid UUID.
    """
    try:
        session_id = insert_session(chat_id, user_id)
        uuid.UUID(session_id)
        return session_id
    except OperationalError:
        log_sanitised_exception(f"Failed to reach PostgreSQL for the session of chat_id={chat_id}.")
        return None
    except ValueError:
        logger.error(f"Session of chat_id={chat_id} is not a valid UUID.")
        return None

def _handle_update(chat_id: int, user_id: int, update: dict) -> None:
    """
    Routes an accepted (authorised) update through the media/draft/finalisation flow.

    Args:
        chat_id (int)

        user_id (int)

        update (dict)

    Returns:
        None

    Notes:
        - See module Notes above for the overall draft flow.
        - Resolves the user's session first - without a valid one, the user is told and the update is dropped.
        - If PostgreSQL cannot be reached for the draft, the user is asked to repeat the message and nothing is sent.
        - Prunes _recent_media_groups on every update, not just album items.
        - callback_query updates are validated via validate_bot_callback() here, rather than falling through to the text branch (which would otherwise read them as empty-text).
        - Any purpose not otherwise handled above is pushed back onto the outbound queue as a button_press, against the same task_id the buttoned message was originally published on - mirrors utils_telegram/utilities/poll_response_handler.py::_push_poll_answer()'s existing task_id-reuse pattern for polls.
        - The global-reset admin command (_is_reset_command()/_handle_system_command(), CODE_TODO.md's Part 1) is only checked on a plain text message with no draft pending - never against a draft-finalising instruction. A draft's media always takes priority; the finalising text is only ever read as an instruction for that media, never as this command, even in the coincidental case where it happens to match the phrase exactly.
        - The help and summarise commands (_is_help_command()/_is_summarise_command()) are checked before the draft on a plain text message, for every allowed chat. A pending draft stays pending.
    """
    session_id = _resolve_session_id(chat_id, user_id)
    if session_id is None:
        logger.error(f"Failed to resolve session_id for chat_id={chat_id}. Update dropped.")
        _ask_to_repeat(chat_id)
        return
    else:
        _prune_recent_media_groups()

        if "callback_query" in update:
            callback_data = update["callback_query"].get("data") or ""
            result = validate_bot_callback(callback_data, chat_id)
            if result is None:
                logger.warning(f"Ignored unrecognised callback_query from chat_id={chat_id}.")
            elif result["purpose"] == "draft_continue":
                if not continue_draft_timer(chat_id):
                    logger.warning(f"Received draft_continue callback for chat_id={chat_id} but no active draft timer.")
            else:
                _push_button_press(chat_id, result["purpose"], result["payload"], result["task_id"], result["session_id"])
            return
        else:
            message = update.get("message") or update.get("edited_message") or {}
            media = _extract_media(message)

            try:
                existing_draft = get_draft(session_id)
            except OperationalError:
                log_sanitised_exception(f"Failed to look up the draft of chat_id={chat_id}. Message dropped.")
                _ask_to_repeat(chat_id)
                return

            if media and media["media_group_id"]:
                if _should_reply_to_album(media["media_group_id"]):
                    logger.info(f"Prompted chat_id={chat_id} to resend album (media_group_id={media['media_group_id']}) items individually.")
                    if existing_draft:
                        _send_still_curious(chat_id, existing_draft.media_type)
                    else:
                        send_message(
                            chat_id,
                            f"Ooh, {settings.TELEGRAM_BOT_NAME} loves a good album! Could you send them one "
                            f"at a time with instructions for each, please?"
                        )
                return
            elif media and (media["caption"] or "").strip():
                if "edited_message" in update and "message" not in update:
                    logger.info(f"Ignored edited caption on {media['media_type']} for chat_id={chat_id}.")
                    return
                else:
                    media_url = _resolve_file_url(media["file_id"])
                    if not media_url:
                        logger.error(f"Failed to resolve file_id={media['file_id']} for chat_id={chat_id}. Captioned {media['media_type']} not pushed.")
                        send_message(
                            chat_id,
                            f"{settings.TELEGRAM_BOT_NAME} had trouble receiving that - could you try resending it?"
                        )
                    else:
                        logger.info(f"Captioned {media['media_type']} for chat_id={chat_id} accepted as a task input.")
                        _push_task(chat_id, session_id, media["caption"].strip(), **{_MEDIA_FIELD_NAMES[media["media_type"]]: media_url})
                    return
            elif media:
                if existing_draft:
                    logger.info(f"New {media['media_type']} for chat_id={chat_id} ignored - {existing_draft.media_type} draft already pending.")
                    _send_still_curious(chat_id, existing_draft.media_type)
                    return
                else:
                    media_url = _resolve_file_url(media["file_id"])
                    if not media_url:
                        logger.error(f"Failed to resolve file_id={media['file_id']} for chat_id={chat_id}. Draft not created.")
                        send_message(
                            chat_id,
                            f"{settings.TELEGRAM_BOT_NAME} had trouble receiving that - could you try resending it?"
                        )
                        return
                    else:
                        try:
                            if insert_draft(session_id, media["media_type"], media_url):
                                start_draft_timer(chat_id, session_id, media["media_type"])
                            else:
                                logger.error(f"Another draft is already pending for chat_id={chat_id}. Message dropped.")
                        except (OperationalError, ForeignKeyViolation):
                            log_sanitised_exception(f"Failed to create draft for chat_id={chat_id}. Message dropped.")
                            _ask_to_repeat(chat_id)
                        return
            else:
                text = message.get("text") or ""
                if _is_help_command(text):
                    _handle_help_command(chat_id, existing_draft is not None)
                elif _is_summarise_command(text):
                    _handle_system_command(chat_id, session_id, SystemCommand.SUMMARY)
                elif existing_draft:
                    try:
                        delete_draft(session_id)
                    except OperationalError:
                        log_sanitised_exception(f"Failed to delete the draft of chat_id={chat_id}. Message dropped.")
                        _ask_to_repeat(chat_id)
                        return

                    stop_draft_timer(chat_id)
                    logger.info(f"Finalising {existing_draft.media_type} draft for chat_id={chat_id} into a task.")
                    _push_task(chat_id, session_id, text, **{_MEDIA_FIELD_NAMES[existing_draft.media_type]: existing_draft.media_url})
                elif chat_id in settings.SESSION_RESET_ALLOWED_CHAT_IDS and _is_reset_command(text):
                    _handle_system_command(chat_id, session_id, SystemCommand.RESET)
                else:
                    _push_task(chat_id, session_id, text)

def poll_updates() -> None:
    """
    Long-polls Telegram's getUpdates endpoint for new updates, advancing the offset per handled update.

    Runs until stop_polling() is called. Errors are caught internally to keep the loop alive.

    Args:
        None

    Returns:
        None

    Notes:
        - stop_polling() may take up to TELEGRAM_POLL_TIMEOUT + TELEGRAM_CLIENT_TIMEOUT to take effect if a request is in flight.
        - Requires PostgreSQL to be initialised.
    """
    api_url = f"{settings.TELEGRAM_API_BASE_URL}/bot{settings.TELEGRAM_BOT_TOKEN}/getUpdates"
    offset = None

    while not _stop_polling_event.is_terminating():
        try:
            # Timeout is the maximum time telegram will hold the connection open before returning an empty result.
            params = {
                "timeout": settings.TELEGRAM_POLL_TIMEOUT,
                "allowed_updates": json.dumps(settings.TELEGRAM_ALLOWED_UPDATES)
            }
            if offset is not None:
                params["offset"] = offset

            # Timeout is the maximum time the request will wait for a response before raising a timeout exception.
            response = requests.get(
                api_url,
                params=params,
                timeout=settings.TELEGRAM_POLL_TIMEOUT + settings.TELEGRAM_CLIENT_TIMEOUT
            )
            response.raise_for_status()
            payload = response.json()

            for update in payload.get("result", []):
                update_id = update["update_id"]

                try:
                    if "poll_answer" in update:
                        # Carries no chat_id of its own - see _handle_poll_answer() Notes.
                        _handle_poll_answer(update["poll_answer"])
                    else:
                        chat_id = _extract_chat_id(update)
                        user_id = _extract_user_id(update)

                        if chat_id is None or user_id is None:
                            logger.warning(f"Ignored invalid update - missing chat_id or user_id: {_summarise_update(update)}")
                        elif chat_id not in settings.TELEGRAM_ALLOWED_CHAT_IDS:
                            if track_unauthorised_access(chat_id):
                                logger.warning(f"First unauthorised access from chat_id={chat_id}: {_summarise_update(update)}")
                                send_message(
                                    chat_id,
                                    f"Hello, I'm {settings.TELEGRAM_BOT_NAME}! I'd love to get to know you, but I only "
                                    f"talk to family for now. Could you ask my brother to let you in?\n"
                                    f"Just share this chatroom ID with him: <code>{chat_id}</code>",
                                    parse_mode="HTML"
                                )
                            else:
                                logger.debug(f"Ignored update from unauthorised chat_id={chat_id}: {_summarise_update(update)}")
                        else:
                            logger.info(f"Received Telegram update: {_summarise_update(update)}")
                            _handle_update(chat_id, user_id, update)

                    # Only confirmed to Telegram once fully handled - see offset Notes above.
                    offset = update_id + 1
                    _update_attempts.pop(update_id, None)

                except Exception:
                    attempts = _update_attempts.get(update_id, 0) + 1
                    _update_attempts[update_id] = attempts

                    if attempts >= settings.TELEGRAM_UPDATE_MAX_ATTEMPTS:
                        log_sanitised_exception(f"Giving up on update_id={update_id} after {attempts} failed attempts: {_summarise_update(update)}")
                        offset = update_id + 1
                        _update_attempts.pop(update_id, None)
                    else:
                        log_sanitised_exception(f"Unexpected error processing update_id={update_id} (attempt {attempts}/{settings.TELEGRAM_UPDATE_MAX_ATTEMPTS}). Will retry next poll.")
                        break

        except requests.exceptions.RequestException:
            log_sanitised_exception("Telegram long polling request failed. Retrying...")
            time.sleep(5)
        except Exception:
            log_sanitised_exception("Unexpected error during Telegram long polling.")
            time.sleep(5)

def stop_polling() -> None:
    """
    Stop the Telegram long polling loop.

    Args:
        None

    Returns:
        None

    Notes:
        - Does not interrupt an in-flight request, nor wait for the loop to actually terminate.
    """
    _stop_polling_event.set()

# =============================================================================
