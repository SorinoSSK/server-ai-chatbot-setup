# =============================================================================
# File        : database.py
# Description : File responsible for initialising, managing, and terminating the Redis connection.
# Author      : SorinoSSK
# Created On  : 2026-08-29
#
# Features    :
#   - Manages a shared Redis connection used for session/task/draft/poll state storage.
#
# Notes       :
#   - Always use the helper functions in this file to read/write Redis state.
#
# =============================================================================
# I M P O R T   H E A D E R

import json
import time
import logging
import threading

import redis

from ...config import settings

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

_lock = threading.RLock()
_client = None

_chat_locks_guard = threading.Lock()
_chat_locks: dict[int, threading.Lock] = {}

# =============================================================================

def initialise_redis_connection() -> None:
    """
    Opens the shared Redis connection, reused across the application.

    Retries indefinitely, with a fixed delay between attempts, whenever Redis is not yet reachable, if REDIS_FORCE_INFINITE_RETRY is enabled - blocks the caller until a connection succeeds rather than giving up after a bounded number of attempts. Otherwise (the default), gives up after a single failed attempt, logging a warning and returning with the connection left unset.

    Args:
        None

    Returns:
        None

    Notes:
        - Startup-only behaviour in practice: _client is only None before the first successful connection (or after close_redis_connection() during shutdown), so this retry loop is only ever entered from initialise.py::initialise_application(); a transient Redis-not-up-yet race at container start only avoids crash-exiting the whole application while REDIS_FORCE_INFINITE_RETRY is enabled.
        - REDIS_FORCE_INFINITE_RETRY defaults to False - see _should_redis_retry_infinite() and CODE_TODO.md's "FIX — No retry on RabbitMQ/Redis startup connections" entry for why this is conditional here but unconditional on RabbitMQ's equivalent path (initialise_rabbitmq_connection()).
        - Once connected, ongoing operations rely on their own bounded retry instead (REDIS_TASK_MAX_ATTEMPTS) - see _redis_read()/_redis_write()/_redis_delete() - this function is not on that path.
        - Any exception other than redis.exceptions.RedisError still propagates immediately and is not retried.
    """
    global _client
    with _lock:
        if _client is None:
            while True:
                try:
                    _client = redis.Redis(
                        host=settings.REDIS_HOST,
                        port=settings.REDIS_PORT,
                        db=settings.REDIS_DB,
                        username=settings.REDIS_USERNAME,
                        password=settings.REDIS_PASSWORD,
                        socket_connect_timeout=settings.REDIS_SOCKET_CONNECT_TIMEOUT,
                        socket_timeout=settings.REDIS_SOCKET_TIMEOUT,
                        socket_keepalive=settings.REDIS_SOCKET_KEEPALIVE,
                        health_check_interval=settings.REDIS_HEALTH_CHECK_INTERVAL,
                        decode_responses=True
                    )
                    _client.ping()
                    logger.info("Redis connection initialised")
                    return

                except redis.exceptions.RedisError as e:
                    _client = None
                    if not _should_redis_retry_infinite():
                        logger.warning(f"Redis not reachable at startup: {e}. REDIS_FORCE_INFINITE_RETRY is disabled - giving up.")
                        break
                    else:
                        logger.warning(f"Redis not reachable yet at startup: {e}. Retrying in {settings.REDIS_CONNECT_RETRY_DELAY_SECONDS}s...")
                        time.sleep(settings.REDIS_CONNECT_RETRY_DELAY_SECONDS)
        else:
            logger.warning("Reinitialisation of Redis connection occured. No new Redis initialisation is made.")

def _get_redis_client() -> redis.Redis:
    """
    Retrieves the shared Redis client, initialising it first if needed.

    Args:
        None

    Returns:
        redis.Redis:
            The shared Redis client.

    Raises:
        redis.exceptions.RedisError:
            If the connection needs to be (re)initialised and cannot be established.
    """
    global _client
    with _lock:
        if _client is None:
            initialise_redis_connection()

        return _client

def close_redis_connection() -> None:
    """
    Closes the shared Redis connection if it exists.

    Args:
        None

    Returns:
        None
    """
    global _client
    with _lock:
        if _client is not None:
            _client.close()
            _client = None
            logger.info("Redis connection has been closed.")

def _should_redis_retry_infinite() -> bool:
    """
    Checks whether a Redis operation should retry indefinitely instead of giving up after a bounded number of
    attempts.

    Args:
        None

    Returns:
        bool:
            settings.REDIS_FORCE_INFINITE_RETRY - see module Notes for the trade-off this represents.
    """
    return settings.REDIS_FORCE_INFINITE_RETRY

def _redis_write(key: str, value: str, ttl_seconds: int | None = None, nx: bool = False) -> bool:
    """
    Writes a key-value pair to Redis, optionally with a TTL, retrying on a failed write (e.g. a connection issue).

    Args:
        key (str)

        value (str)

        ttl_seconds (int | None, optional):
            Seconds until expiry. No expiry if None. Defaults to None.

        nx (bool, optional):
            Only write if the key does not already exist. Defaults to False.

    Returns:
        bool:
            True if written; otherwise False (including a no-op skip from nx=True, or exhausted retries).

    Notes:
        - Accepts str only - callers must serialise complex values first (e.g. json.dumps).
        - Retries only a raised exception - an nx=True no-op skip (key already exists) is a legitimate outcome returned by Redis itself, not a failure, and returns immediately without retrying. Mirrors _redis_delete()'s retry shape.
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            client = _get_redis_client()
            return bool(client.set(key, value, ex=ttl_seconds, nx=nx))
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Failed to write key={key} to Redis (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Failed to write key={key} to Redis after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return False

def _redis_read(key: str) -> str | None:
    """
    Reads a value from Redis, retrying on a failed read (e.g. a connection issue).

    Args:
        key (str)

    Returns:
        str | None:
            The stored value if found; otherwise None (including a missing key, or exhausted retries).

    Notes:
        - Retries only a raised exception - a missing key is a legitimate outcome returned by Redis itself (None, no exception), not a failure, and returns immediately without retrying. Mirrors _redis_delete()'s retry shape.
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            client = _get_redis_client()
            return client.get(key)
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Failed to read key={key} from Redis (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Failed to read key={key} from Redis after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return None

def _redis_delete(key: str) -> bool:
    """
    Deletes a key from Redis, retrying on a failed delete (e.g. a connection issue).

    Args:
        key (str)

    Returns:
        bool:
            True if a key was deleted; otherwise False (including a missing key or exhausted retries).

    Notes:
        - Retries only a raised exception - a missing key returns 0 without raising, not a failure.
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            client = _get_redis_client()
            return bool(client.delete(key))
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Failed to delete key={key} from Redis (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Failed to delete key={key} from Redis after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return False

def _redis_sadd(key: str, member: str) -> bool:
    """
    Adds a member to a Redis SET, retrying on a failed write (e.g. a connection issue).

    Args:
        key (str)

        member (str)

    Returns:
        bool:
            True if the call succeeded (regardless of whether member was already present - SADD itself is idempotent); otherwise False once retries are exhausted.

    Notes:
        - Mirrors _redis_write()'s retry shape (REDIS_TASK_MAX_ATTEMPTS/REDIS_TASK_RETRY_DELAY).
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            client = _get_redis_client()
            client.sadd(key, member)
            return True
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Failed to add member to Redis set key={key} (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Failed to add member to Redis set key={key} after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return False

def _redis_smembers(key: str) -> set:
    """
    Retrieves every member of a Redis SET, retrying on a failed read (e.g. a connection issue).

    Args:
        key (str)

    Returns:
        set:
            Every member currently in the set; empty set if the key doesn't exist, or once retries are exhausted.

    Notes:
        - Mirrors _redis_read()'s retry shape (REDIS_TASK_MAX_ATTEMPTS/REDIS_TASK_RETRY_DELAY).
        - Does not distinguish "key doesn't exist" from "exhausted retries" in its return value - both come back as an empty set, same ambiguity already accepted elsewhere in this file (e.g. _redis_read() returning None for both a missing key and a failed read).
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            client = _get_redis_client()
            return client.smembers(key)
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Failed to read Redis set key={key} (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Failed to read Redis set key={key} after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return set()

def _redis_ping() -> bool:
    """
    Confirms Redis is reachable via PING, retrying the same way as _redis_write()/_redis_read()/_redis_delete().

    Args:
        None

    Returns:
        bool:
            True if Redis responded; otherwise False once retries are exhausted.

    Notes:
        - Used as a cheap up-front connectivity check by the handful of functions whose actual Redis command isn't covered by any of _redis_write()/_redis_read()/_redis_delete()/_redis_sadd()/_redis_smembers() (SCAN-based sweeps, SCARD) - see each caller's own Notes.
        - Does not retry the caller's own command - only confirms connectivity first. The caller's command still runs once, unretried, immediately after a successful ping.
        - Deliberately returns a plain bool, not the exception it caught - the underlying exception is already logged here (logger.exception() below) before returning False. Each caller treats a False result exactly like any other failure it already handles - falling back to that same function's own pre-existing fallback value, not a new/distinct return - see get_all_chat_draft_ids()/get_all_poll_ids()/delete_poll_mapping()'s own Notes.
    """
    for attempt in range(1, settings.REDIS_TASK_MAX_ATTEMPTS + 1):
        try:
            _get_redis_client().ping()
            return True
        except Exception:
            if attempt < settings.REDIS_TASK_MAX_ATTEMPTS:
                logger.warning(f"Redis ping failed (attempt {attempt}/{settings.REDIS_TASK_MAX_ATTEMPTS}). Retrying...")
                time.sleep(settings.REDIS_TASK_RETRY_DELAY)
            else:
                logger.exception(f"Redis ping failed after {settings.REDIS_TASK_MAX_ATTEMPTS} attempts.")
                return False

def _get_chat_lock(chat_id: int) -> threading.Lock:
    """
    Retrieves (creating if needed) the per-chat_id lock used to serialise create_poll_mapping() against reset_session() for the same chat_id.

    Args:
        chat_id (int)

    Returns:
        threading.Lock:
            The chat_id's dedicated lock, shared across all callers.

    Notes:
        - See CCR-013 (NON_COMPLIANCE_REPORT.md): without this, a task created in the narrow window around a session_reset could be written and indexed after reset_session() has already read session_tasks:<chat_id>, escaping deletion while its index entry is destroyed regardless.
          The same class of race applies to a poll's session_polls:<chat_id> indexing - see create_poll_mapping().
        - One Lock per chat_id, never removed - acceptable given chat_id count is bounded by TELEGRAM_ALLOWED_CHAT_IDS in this application's 1 user : 1 chat model.
        - Only sufficient because this application runs as a single process (see compose.dev.yml) - a horizontally-scaled deployment would need a Redis-side transaction/Lua script instead.
    """
    with _chat_locks_guard:
        lock = _chat_locks.get(chat_id)
        if lock is None:
            lock = threading.Lock()
            _chat_locks[chat_id] = lock
        return lock

def get_chat_draft(chat_id: int) -> dict | None:
    """
    Retrieves the pending draft (media awaiting an instruction) stored for a chat_id.

    Args:
        chat_id (int)

    Returns:
        dict | None:
            {"media_type", "media_url", "text", "has_caption"} if found and valid; otherwise None.

    Notes:
        - A connection-level read failure is retried inside _redis_read() itself.
    """
    value = _redis_read(f"draft:{chat_id}")

    if value is None:
        return None
    else:
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            logger.error(f"Stored draft for chat_id={chat_id} is not valid JSON: {value}")
            return None

def delete_chat_draft(chat_id: int) -> bool:
    """
    Deletes the pending draft stored for a chat_id.

    Args:
        chat_id (int)

    Returns:
        bool:
            True if the draft was deleted; otherwise False.
    """
    return _redis_delete(f"draft:{chat_id}")

def get_all_chat_draft_ids() -> list[int]:
    """
    Retrieves the chat_id of every currently pending draft in Redis.

    Args:
        None

    Returns:
        list[int]:
            chat_ids with a draft:<chat_id> key present; empty list on failure (including a failed ping - see Notes).

    Notes:
        - Used on startup to sweep up drafts whose in-memory keep-alive timer did not survive an application restart (see utils_telegram/utilities/image_draft_handler.py).
        - Confirms connectivity via _redis_ping() first (SCAN has no dedicated retrying primitive of its own). A failed ping is treated exactly like any other failure here - same empty-list fallback, just skipping the SCAN itself rather than attempting and failing it.
        - Uses SCAN (not KEYS) so it doesn't block Redis on a large keyspace.
    """
    if not _redis_ping():
        logger.error("Failed to sweep Redis for pending drafts - ping failed.")
        return []
    else:
        try:
            client = _get_redis_client()
            chat_ids = []
            for key in client.scan_iter(match="draft:*"):
                try:
                    chat_ids.append(int(key.split(":", 1)[1]))
                except (IndexError, ValueError):
                    logger.error(f"Skipped malformed draft key while sweeping Redis: {key}")

            return chat_ids
        except Exception:
            logger.exception("Failed to sweep Redis for pending drafts.")
            return []

def create_chat_draft(chat_id: int, media_type: str, media_url: str, text: str, has_caption: bool) -> bool:
    """
    Stores a pending draft (media awaiting an instruction) for a chat_id.

    Args:
        chat_id (int)

        media_type (str):
            "image" | "video" | "file".

        media_url (str)

        text (str):
            The caption, if any; otherwise "".

        has_caption (bool)

    Returns:
        bool:
            True if stored successfully; otherwise False.

    Notes:
        - Stored as draft:<chat_id> -> json {media_type, media_url, text, has_caption}.
        - Writes with nx=True; only one pending draft allowed per chat_id at a time.
        - TTL is a Redis-side backstop slightly beyond the draft timer's hard close (see utils_telegram/utilities/image_draft_handler.py), in case the in-memory timer is lost.
    """
    value = json.dumps({
        "media_type": media_type,
        "media_url": media_url,
        "text": text or "",
        "has_caption": has_caption
    })
    created = _redis_write(f"draft:{chat_id}", value, ttl_seconds=settings.DRAFT_MAPPING_TTL_SECONDS, nx=True)
    if created:
        logger.info(f"Created {media_type} draft for chat_id={chat_id}.")
    else:
        logger.warning(f"Did not create {media_type} draft for chat_id={chat_id} - a draft may already be pending, or the write failed.")

    return created

def create_poll_mapping(poll_id: str, chat_id: int, task_id: str, session_id: str, message_id: int) -> bool:
    """
    Stores the chat_id/task_id/message_id mapping for an open poll, ready to be resolved from a poll_answer update.

    Args:
        poll_id (str)

        chat_id (int)

        task_id (str)

        session_id (str):
            The session the poll was sent for - an answer is sent back to it.

        message_id (int):
            The poll message's message_id - required to close it later via stopPoll (which takes chat_id + message_id, not poll_id).

    Returns:
        bool:
            True if stored successfully; otherwise False.

    Notes:
        - Stored as poll:<poll_id> -> json {chat_id, task_id, session_id, message_id, user_id, option_ids}.
        - user_id/option_ids start empty - unknown until a poll_answer update arrives - see update_poll_answer().
        - Writes with nx=True.
          TTL is a Redis-side backstop beyond the poll's hard cap (see utils_telegram/utilities/poll_response_handler.py) in case the in-memory timer is lost.
        - Also indexes poll_id under session_polls:<chat_id> (a Redis SET) so reset_session() can find every open poll belonging to a chat without a full keyspace SCAN.
          Best-effort - a failure here is logged but does not fail poll creation.
        - Holds chat_id's lock (see _get_chat_lock()) across the write+index step, serialised against a concurrent reset_session() for the same chat_id.
    """
    value = json.dumps({
        "chat_id": chat_id,
        "task_id": task_id,
        "session_id": session_id,
        "message_id": message_id,
        "user_id": None,
        "option_ids": []
    })

    with _get_chat_lock(chat_id):
        created = _redis_write(f"poll:{poll_id}", value, ttl_seconds=settings.POLL_MAPPING_TTL_SECONDS, nx=True)
        if created:
            if not _redis_sadd(f"session_polls:{chat_id}", poll_id):
                logger.error(f"Failed to index poll_id={poll_id} under session_polls:{chat_id}. A future session reset may miss this poll.")

            logger.info(f"Created poll mapping poll_id={poll_id} for chat_id={chat_id} (task_id={task_id}).")
        else:
            logger.warning(f"Did not create poll mapping poll_id={poll_id} - it may already exist, or the write failed.")

    return created

def get_poll_mapping(poll_id: str) -> dict | None:
    """
    Retrieves the mapping stored for an open poll.

    Args:
        poll_id (str)

    Returns:
        dict | None:
            {"chat_id", "task_id", "session_id", "message_id", "user_id", "option_ids"} if found and valid; otherwise None.

    Notes:
        - A connection-level read failure is retried inside _redis_read() itself.
    """
    value = _redis_read(f"poll:{poll_id}")

    if value is None:
        return None
    else:
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            logger.error(f"Stored poll mapping for poll_id={poll_id} is not valid JSON: {value}")
            return None

def update_poll_answer(poll_id: str, user_id: int, option_ids: list) -> bool:
    """
    Updates the latest answer recorded against an open poll's mapping.

    Args:
        poll_id (str)

        user_id (int):
            The responder's id, per Telegram's poll_answer update.

        option_ids (list):
            The responder's currently selected option indices, per Telegram's poll_answer update.

    Returns:
        bool:
            True if updated successfully; otherwise False (including an unknown poll_id).

    Notes:
        - Overwrites user_id/option_ids with the latest state - see poll_response_handler.py for how repeated answers (debounced) are handled.
        - Refreshes the TTL back to settings.POLL_MAPPING_TTL_SECONDS on every call, since this record is the restart-recovery backstop for whatever the poll's actual latest answer is - see close_orphaned_polls().
    """
    mapping = get_poll_mapping(poll_id)
    if mapping is None:
        logger.warning(f"Could not update poll answer for poll_id={poll_id} - no mapping found.")
        return False
    else:
        mapping["user_id"] = user_id
        mapping["option_ids"] = option_ids
        return _redis_write(f"poll:{poll_id}", json.dumps(mapping), ttl_seconds=settings.POLL_MAPPING_TTL_SECONDS)

def delete_poll_mapping(poll_id: str, chat_id: int | None = None) -> bool:
    """
    Deletes the mapping stored for an open poll.

    Args:
        poll_id (str)

        chat_id (int | None, optional):
            Pass this when the caller already has it (avoids a redundant Redis read) - used to also remove poll_id from session_polls:<chat_id>.
            Resolved via a fresh read if omitted. Defaults to None.

    Returns:
        bool:
            True if the mapping was deleted; otherwise False.

    Notes:
        - Keeps session_polls:<chat_id> (see create_poll_mapping()) in sync - best-effort, logged on failure, does not affect the return value.
        - The primary poll:<poll_id> delete (_redis_delete()) already retries internally and always runs regardless; only the session_polls index step is guarded by _redis_ping() first, since SREM itself has no dedicated retrying primitive. A failed ping is treated exactly like any other failure here - logged, the index update skipped, falling straight through to the same return value.
    """
    if chat_id is None:
        mapping = get_poll_mapping(poll_id)
        chat_id = mapping.get("chat_id") if mapping else None

    deleted = _redis_delete(f"poll:{poll_id}")

    if chat_id is not None:
        if not _redis_ping():
            logger.error(f"Failed to remove poll_id={poll_id} from session_polls:{chat_id} - ping failed.")
        else:
            try:
                _get_redis_client().srem(f"session_polls:{chat_id}", poll_id)
            except Exception:
                logger.exception(f"Failed to remove poll_id={poll_id} from session_polls:{chat_id}.")

    return deleted

def get_session_poll_ids(chat_id: int) -> list[str]:
    """
    Retrieves every open poll_id currently indexed under a chat_id.

    Args:
        chat_id (int)

    Returns:
        list[str]:
            poll_ids indexed under session_polls:<chat_id>; empty list if none, or on failure.

    Notes:
        - An open poll always has an open task_id, so it's only ever encountered on the deferred path (never the immediate-apply path) - see utils_session/session_reset_handler.py.
          The deferred path itself never force-closes anything while genuinely waiting; only its PENDING_RESET_MAX_WAIT_SECONDS force-through backstop (§8, TODO.md) calls this defensively before applying, in case a misconfigured ceiling ever forces through while a poll is still technically alive - see poll_response_handler.py::stop_poll_for_reset().
        - Retried internally - see _redis_smembers().
    """
    return list(_redis_smembers(f"session_polls:{chat_id}"))

def get_all_poll_ids() -> list[str]:
    """
    Retrieves the poll_id of every currently open poll mapping in Redis.

    Args:
        None

    Returns:
        list[str]:
            poll_ids with a poll:<poll_id> key present; empty list on failure (including a failed ping - see Notes).

    Notes:
        - Used on startup to sweep up polls whose in-memory timer did not survive an application restart (see utils_telegram/utilities/poll_response_handler.py).
        - Confirms connectivity via _redis_ping() first (SCAN has no dedicated retrying primitive of its own). A failed ping is treated exactly like any other failure here - same empty-list fallback, just skipping the SCAN itself rather than attempting and failing it.
        - Uses SCAN (not KEYS) so it doesn't block Redis on a large keyspace.
    """
    if not _redis_ping():
        logger.error("Failed to sweep Redis for open polls - ping failed.")
        return []
    else:
        try:
            client = _get_redis_client()
            poll_ids = []
            for key in client.scan_iter(match="poll:*"):
                try:
                    poll_ids.append(key.split(":", 1)[1])
                except IndexError:
                    logger.error(f"Skipped malformed poll key while sweeping Redis: {key}")

            return poll_ids
        except Exception:
            logger.exception("Failed to sweep Redis for open polls.")
            return []

def get_tier2_alert_armed() -> bool:
    """
    Retrieves whether Tier 2's gateway_alert is currently armed (no incident outstanding), persisted across restarts.

    Args:
        None

    Returns:
        bool:
            True (armed - no incident outstanding) if the key is unset/missing or the read fails - matches the module-level default used before any incident has ever occurred.
            False if a prior gateway_alert has not yet been closed out by a gateway_recover.

    Notes:
        - Stored as tier2_alert_armed -> "1" | "0", with no TTL - must outlive an unbounded outage; only set_tier2_alert_armed() resolves it.
        - See utils_queue/error_handling.py::load_tier2_alert_state()/record_send_success()/record_send_failure() - added to close CCR-019 (CODE_NON_COMPLIANCE.md).
    """
    return _redis_read("tier2_alert_armed") != "0"

def set_tier2_alert_armed(armed: bool) -> bool:
    """
    Persists whether Tier 2's gateway_alert is currently armed, so an outstanding incident survives a restart.

    Args:
        armed (bool)

    Returns:
        bool:
            True if written successfully; otherwise False.

    Notes:
        - See get_tier2_alert_armed().
    """
    return _redis_write("tier2_alert_armed", "1" if armed else "0")

# =============================================================================
