# =============================================================================
# File        : database.py
# Description : File responsible for initialising, managing, and terminating the Redis connection.
# Author      : SorinoSSK
# Created On  : 2026-08-29
#
# Features    :
#   - Manages a shared Redis connection used for alert state storage.
#
# Notes       :
#   - Always use the helper functions in this file to read/write Redis state.
#
# =============================================================================
# I M P O R T   H E A D E R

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
        - Once connected, ongoing operations rely on their own bounded retry instead (REDIS_TASK_MAX_ATTEMPTS) - see _redis_read()/_redis_write() - this function is not on that path.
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
        - Retries only a raised exception - an nx=True no-op skip (key already exists) is a legitimate outcome returned by Redis itself, not a failure, and returns immediately without retrying.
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
        - Retries only a raised exception - a missing key is a legitimate outcome returned by Redis itself (None, no exception), not a failure, and returns immediately without retrying. Mirrors _redis_write()'s retry shape.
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
