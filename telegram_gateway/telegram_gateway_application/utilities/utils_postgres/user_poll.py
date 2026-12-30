# =============================================================================
# File        : user_poll.py
# Description : Stores every open poll and its latest answer in PostgreSQL.
# Author      : SorinoSSK
# Created On  : 2026-12-30
#
# Features    :
#   - Inserts a poll, finds it, saves its latest answer and deletes it.
#   - Finds every poll that has not expired, for one session or for all of them.
#   - Clears every expired poll.
#
# Notes       :
#   - The gateway_sessions and gateway_polls tables are created by database.py::initialise_database().
#   - A session can have several polls, which are deleted together with it.
#   - Connection failures are retried, then raised to the caller as OperationalError.
#
# =============================================================================
# I M P O R T   H E A D E R

from ...config import Poll, settings
from .database import request_postgres_connection, retry_on_connection_error

# =============================================================================

@retry_on_connection_error
def insert_poll(poll_id: str, session_id: str, task_id: str, message_id: int) -> str:
    """
    Inserts an open poll for a session, without an answer.

    Args:
        poll_id (str):
            Telegram's ID of the poll.

        session_id (str):
            Session the poll was sent for.

        task_id (str):
            Task the poll was sent for.

        message_id (int):
            Telegram message holding the poll, needed to close it.

    Returns:
        str:
            The poll_id.

    Raises:
        ForeignKeyViolation:
            If the session does not exist.

        OperationalError:
            If PostgreSQL cannot be reached.

    Notes:
        - Inserting the same poll again only renews its expiry, so a retry succeeds.
        - The poll expires after settings.POLL_MAPPING_TTL_SECONDS.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO gateway_polls (poll_id, session_id, task_id, message_id, expires_at)
                VALUES (%s, %s, %s, %s, NOW() + %s * INTERVAL '1 second')
                ON CONFLICT (poll_id) DO UPDATE
                SET expires_at = EXCLUDED.expires_at
                RETURNING poll_id
            """, (poll_id, session_id, task_id, message_id, settings.POLL_MAPPING_TTL_SECONDS))
            (db_poll_id,) = cur.fetchone()
            return db_poll_id

@retry_on_connection_error
def get_poll(poll_id: str) -> Poll | None:
    """
    Retrieves an open poll and its latest answer.

    Args:
        poll_id (str)

    Returns:
        Poll | None:
            The poll; None if there is none or it has expired.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT gateway_polls.session_id, gateway_sessions.chat_id, gateway_polls.task_id, gateway_polls.message_id, gateway_polls.option_ids
                FROM gateway_polls
                JOIN gateway_sessions ON gateway_sessions.session_id = gateway_polls.session_id
                WHERE gateway_polls.poll_id = %s AND gateway_polls.expires_at > NOW()
            """, (poll_id,))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                db_session_id, db_chat_id, db_task_id, db_message_id, db_option_ids = row
                return Poll(poll_id=poll_id, session_id=db_session_id, chat_id=db_chat_id, task_id=db_task_id, message_id=db_message_id, option_ids=db_option_ids)

@retry_on_connection_error
def get_session_polls(session_id: str) -> list[Poll]:
    """
    Retrieves every poll of a session that has not expired.

    Args:
        session_id (str):
            Session the polls were sent for.

    Returns:
        list[Poll]:
            The session's open polls; empty if there is none.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT gateway_polls.poll_id, gateway_sessions.chat_id, gateway_polls.task_id, gateway_polls.message_id, gateway_polls.option_ids
                FROM gateway_polls
                JOIN gateway_sessions ON gateway_sessions.session_id = gateway_polls.session_id
                WHERE gateway_polls.session_id = %s AND gateway_polls.expires_at > NOW()
            """, (session_id,))
            return [
                Poll(poll_id=db_poll_id, session_id=session_id, chat_id=db_chat_id, task_id=db_task_id, message_id=db_message_id, option_ids=db_option_ids)
                for db_poll_id, db_chat_id, db_task_id, db_message_id, db_option_ids in cur.fetchall()
            ]

@retry_on_connection_error
def get_all_polls() -> list[Poll]:
    """
    Retrieves every poll that has not expired, whichever session it belongs to.

    Args:
        None

    Returns:
        list[Poll]:
            Every open poll; empty if there is none.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT gateway_polls.poll_id, gateway_polls.session_id, gateway_sessions.chat_id, gateway_polls.task_id, gateway_polls.message_id, gateway_polls.option_ids
                FROM gateway_polls
                JOIN gateway_sessions ON gateway_sessions.session_id = gateway_polls.session_id
                WHERE gateway_polls.expires_at > NOW()
            """)
            return [
                Poll(poll_id=db_poll_id, session_id=db_session_id, chat_id=db_chat_id, task_id=db_task_id, message_id=db_message_id, option_ids=db_option_ids)
                for db_poll_id, db_session_id, db_chat_id, db_task_id, db_message_id, db_option_ids in cur.fetchall()
            ]

@retry_on_connection_error
def update_poll_answer(poll_id: str, option_ids: list[int]) -> str | None:
    """
    Replaces the latest answer of an open poll and renews its expiry.

    Args:
        poll_id (str)

        option_ids (list[int]):
            Options currently selected; empty if the answer was withdrawn.

    Returns:
        str | None:
            The poll_id; None if there is no such poll or it has expired.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.

    Notes:
        - The poll expires settings.POLL_MAPPING_TTL_SECONDS after its latest answer.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE gateway_polls
                SET option_ids = %s, expires_at = NOW() + %s * INTERVAL '1 second'
                WHERE poll_id = %s AND expires_at > NOW()
                RETURNING poll_id
            """, (option_ids, settings.POLL_MAPPING_TTL_SECONDS, poll_id))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                (db_poll_id,) = row
                return db_poll_id

@retry_on_connection_error
def delete_poll(poll_id: str) -> str | None:
    """
    Deletes a poll.

    Args:
        poll_id (str)

    Returns:
        str | None:
            The poll_id of the deleted poll; None if there was no poll.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gateway_polls WHERE poll_id = %s RETURNING poll_id", (poll_id,))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                (db_poll_id,) = row
                return db_poll_id

@retry_on_connection_error
def clear_expired_poll() -> int:
    """
    Deletes every expired poll, whichever session it belongs to.

    Args:
        None

    Returns:
        int:
            The number of polls deleted.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gateway_polls WHERE expires_at <= NOW()")
            return cur.rowcount

# =============================================================================
