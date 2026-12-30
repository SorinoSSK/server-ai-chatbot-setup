# =============================================================================
# File        : database.py
# Description : Manages PostgreSQL connectivity, connection pooling, and the queue for a full pool.
# Author      : SorinoSSK
# Created On  : 2026-12-28
#
# Features    :
#   - Connection pool lifecycle management, with an unlimited startup retry.
#   - Connections are checked before use, and broken ones are discarded.
#   - Requests wait in arrival order while every connection is in use.
#
# Notes       :
#   - Always use request_postgres_connection() to reach the database.
#   - A finished request hands its slot to the next one waiting, so the queue needs no thread of its own.
#   - Intended to be initialised once during startup and closed during shutdown.
#   - The database and login are shared by both applications and created by the postgres container.
#
# =============================================================================
# I M P O R T   H E A D E R

import logging
import threading
import time

from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager

from psycopg2 import OperationalError
from psycopg2.extensions import connection
from psycopg2.pool import ThreadedConnectionPool

from ...config import settings
from ..utilities import ShutdownSignal

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

_postgres_pool = None

# Guards every queue variable below.
_queue_condition = threading.Condition()
_waiting = deque()
_connections_in_use = 0
_queue_closing = False

# Records whether the current thread already holds a connection.
_thread_state = threading.local()

# =============================================================================

class _QueueTicket:
    """
    One request's place in the queue.
    """

    def __init__(self) -> None:
        self.event = threading.Event()
        # Tells a handed-over slot apart from a cleared queue, since both set the event.
        self.granted = False

def initialise_postgres_connection(shutdown_event: ShutdownSignal) -> bool:
    """
    Opens the PostgreSQL connection pool, reused across the application.

    Retries indefinitely, with a fixed delay between attempts, until PostgreSQL is reachable or shutdown is requested.

    Args:
        shutdown_event (ShutdownSignal):
            Signal set when a shutdown has been requested.

    Returns:
        bool:
            True once connected; False if shutdown was requested first.

    Notes:
        - Rejected credentials are also retried, with their own log message.
    """
    global _postgres_pool, _queue_closing
    if _postgres_pool is not None:
        logger.warning("Reinitialisation of PostgreSQL connection pool occurred. No new PostgreSQL initialisation is made.")
        return True
    else:
        while not shutdown_event.is_terminating():
            try:
                _postgres_pool = ThreadedConnectionPool(
                    minconn=settings.DB_POOL_MIN_CONN,
                    maxconn=settings.DB_POOL_MAX_CONN,
                    host=settings.DB_HOST,
                    port=settings.DB_PORT,
                    dbname=settings.DB_DATABASE,
                    user=settings.DB_USER,
                    password=settings.DB_PASSWORD,
                    connect_timeout=settings.DB_CONNECT_TIMEOUT_SECONDS
                )
                _queue_closing = False
                logger.info("PostgreSQL connection pool initialised")
                return True

            except OperationalError as e:
                if "authentication failed" in str(e).lower():
                    logger.warning(f"PostgreSQL rejected the configured credentials: {str(e).strip()}. Retrying in {settings.DB_CONNECT_RETRY_DELAY_SECONDS}s...")
                else:
                    logger.warning(f"PostgreSQL not reachable yet at startup: {str(e).strip()}. Retrying in {settings.DB_CONNECT_RETRY_DELAY_SECONDS}s...")
                shutdown_event.wait(timeout=settings.DB_CONNECT_RETRY_DELAY_SECONDS)

        logger.info("Shutdown requested while still connecting to PostgreSQL.")
        return False

def _is_connection_alive(conn: connection) -> bool:
    """
    Checks whether a pooled connection can still reach PostgreSQL.

    Args:
        conn (psycopg2.extensions.connection):
            Connection to check.

    Returns:
        bool:
            True if the connection is responsive; otherwise False.
    """
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        conn.rollback()
        return True
    except Exception:
        return False

def _get_postgres_connection() -> connection:
    """
    Acquires a responsive connection from the pool.

    The caller must hand it back with _release_postgres_connection().

    Args:
        None

    Returns:
        psycopg2.extensions.connection:
            An active PostgreSQL connection.

    Raises:
        OperationalError:
            If the pool is not initialised or no healthy connection can be acquired.
    """
    if _postgres_pool is None:
        raise OperationalError("The PostgreSQL connection pool is not initialised.")
    else:
        # One extra attempt, so a fresh connection is tried after the allowed number of stale ones.
        for attempt in range(1, settings.DB_POOL_MAX_RETRY + 2):
            conn = _postgres_pool.getconn()
            if _is_connection_alive(conn):
                return conn
            else:
                logger.warning(f"Pooled PostgreSQL connection is no longer responsive (attempt {attempt}); discarding it.")
                _postgres_pool.putconn(conn, close=True)

        raise OperationalError("No healthy PostgreSQL connection could be acquired from the pool.")

def _release_postgres_connection(conn: connection) -> None:
    """
    Returns a connection to the pool, rolling back anything uncommitted.

    Broken connections are discarded rather than reused.

    Args:
        conn (psycopg2.extensions.connection):
            Connection to be returned to the pool.

    Returns:
        None
    """
    if _postgres_pool is None:
        conn.close()
    else:
        broken = bool(conn.closed)
        if not broken:
            try:
                conn.rollback()
            except Exception as e:
                logger.warning(f"PostgreSQL rollback failed ({e}); discarding the connection.")
                broken = True
        _postgres_pool.putconn(conn, close=broken)

@contextmanager
def request_postgres_connection() -> Iterator[connection]:
    """
    Provides a connection for one transaction, waiting in a queue while every connection is in use.

    Commits when the with block completes, rolls back if it raises, and always returns the connection.

    Args:
        None

    Yields:
        psycopg2.extensions.connection:
            An active PostgreSQL connection.

    Raises:
        OperationalError:
            If PostgreSQL is unreachable, the wait exceeds DB_QUEUE_TIMEOUT_SECONDS, or the pool is closing.
        RuntimeError:
            If the calling thread already holds a connection.

    Example:
        with request_postgres_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    """
    if getattr(_thread_state, "holds_connection", False):
        raise RuntimeError("This thread already holds a PostgreSQL connection; use that one instead of requesting another.")
    else:
        _join_queue()
        try:
            _thread_state.holds_connection = True
            conn = _get_postgres_connection()
            try:
                yield conn
                conn.commit()
            finally:
                _release_postgres_connection(conn)
        finally:
            _thread_state.holds_connection = False
            _leave_queue()

def _join_queue() -> None:
    """
    Takes a free connection slot, or waits in arrival order until one is handed over.

    Args:
        None

    Returns:
        None

    Raises:
        OperationalError:
            If the pool is closing or no slot is handed over in time.
    """
    global _connections_in_use

    ticket = None
    with _queue_condition:
        if _queue_closing:
            raise OperationalError("The PostgreSQL connection pool is closing.")
        elif _connections_in_use < settings.DB_POOL_MAX_CONN:
            _connections_in_use += 1
        else:
            ticket = _QueueTicket()
            _waiting.append(ticket)
            logger.info(f"All {settings.DB_POOL_MAX_CONN} PostgreSQL connections are in use; request queued at position {len(_waiting)}.")

    if ticket is not None:
        _wait_for_turn(ticket)

def _wait_for_turn(ticket: _QueueTicket) -> None:
    """
    Waits until a queued request is given a connection slot.

    Args:
        ticket (_QueueTicket):
            The request's place in the queue.

    Returns:
        None

    Raises:
        OperationalError:
            If the wait exceeds DB_QUEUE_TIMEOUT_SECONDS or the queue is cleared.
    """
    started_at = time.monotonic()
    try:
        ticket.event.wait(timeout=settings.DB_QUEUE_TIMEOUT_SECONDS)
    except BaseException:
        # Gives up the place, so an interrupted request cannot hold a slot.
        with _queue_condition:
            if ticket.granted:
                _leave_queue()
            elif ticket in _waiting:
                _waiting.remove(ticket)
        raise

    with _queue_condition:
        if ticket in _waiting:
            _waiting.remove(ticket)

    if ticket.granted:
        logger.info(f"Queued PostgreSQL request started after {time.monotonic() - started_at:.1f}s.")
    elif ticket.event.is_set():
        raise OperationalError("The PostgreSQL request queue was cleared during shutdown.")
    else:
        raise OperationalError(f"No PostgreSQL connection became free within {settings.DB_QUEUE_TIMEOUT_SECONDS}s.")

def _leave_queue() -> None:
    """
    Hands a finished request's slot to the first request waiting, or frees it if none is.

    Args:
        None

    Returns:
        None
    """
    global _connections_in_use
    with _queue_condition:
        if _waiting:
            ticket = _waiting.popleft()
            ticket.granted = True
            ticket.event.set()
        else:
            _connections_in_use -= 1
        _queue_condition.notify_all()

def _clear_queue() -> bool:
    """
    Refuses new requests, lets current ones finish within DB_QUEUE_DRAIN_SECONDS, then clears those still waiting.

    Args:
        None

    Returns:
        bool:
            True if every connection has been returned; False if one is still in use.
    """
    global _queue_closing
    with _queue_condition:
        _queue_closing = True
        _queue_condition.wait_for(lambda: not _waiting and _connections_in_use == 0, timeout=settings.DB_QUEUE_DRAIN_SECONDS)

        if _waiting:
            logger.warning(f"Clearing {len(_waiting)} PostgreSQL request(s) still waiting at shutdown.")
        while _waiting:
            _waiting.popleft().event.set()

        return _connections_in_use == 0

def close_postgres_connection() -> None:
    """
    Finishes or clears the queue, then closes every connection in the pool if it exists.

    Args:
        None

    Returns:
        None

    Notes:
        - A connection still in use after the wait is left to end with the process, since closing it would block until its query finishes.
    """
    global _postgres_pool
    if _postgres_pool is not None:
        if _clear_queue():
            _postgres_pool.closeall()
            logger.info("PostgreSQL connection pool has been closed.")
        else:
            logger.warning(f"{_connections_in_use} PostgreSQL connection(s) still in use at shutdown; leaving them to end with the process.")
        _postgres_pool = None
