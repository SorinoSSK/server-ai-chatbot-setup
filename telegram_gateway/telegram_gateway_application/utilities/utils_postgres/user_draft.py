# =============================================================================
# File        : user_draft.py
# Description : Stores the draft of each session in PostgreSQL, media waiting for an instruction.
# Author      : SorinoSSK
# Created On  : 2026-12-30
#
# Features    :
#   - Inserts a draft, finds it and deletes it.
#   - Finds every draft that has not expired.
#   - Clears every expired draft.
#
# Notes       :
#   - The gateway_sessions and gateway_drafts tables are created by database.py::initialise_database().
#   - A session has one draft at most, which is deleted together with it.
#   - Connection failures are retried, then raised to the caller as OperationalError.
#
# =============================================================================
# I M P O R T   H E A D E R

from ...config import Draft, settings
from .database import request_postgres_connection, retry_on_connection_error

# =============================================================================

@retry_on_connection_error
def insert_draft(session_id: str, media_type: str, media_url: str) -> str | None:
    """
    Inserts a draft for a session, replacing one that has expired.

    Args:
        session_id (str):
            Session the draft belongs to.

        media_type (str):
            "image" | "video" | "file".

        media_url (str):
            Link to the media.

    Returns:
        str | None:
            The session_id; None if the session already has another draft that has not expired.

    Raises:
        ForeignKeyViolation:
            If the session does not exist.

        CheckViolation:
            If media_type is not one of the three above.

        OperationalError:
            If PostgreSQL cannot be reached.

    Notes:
        - Inserting the same media again renews the draft, so a retry succeeds.
        - The draft expires after settings.DRAFT_MAPPING_TTL_SECONDS.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO gateway_drafts (session_id, media_type, media_url, expires_at)
                VALUES (%s, %s, %s, NOW() + %s * INTERVAL '1 second')
                ON CONFLICT (session_id) DO UPDATE
                SET media_type = EXCLUDED.media_type,
                    media_url = EXCLUDED.media_url,
                    created_at = EXCLUDED.created_at,
                    expires_at = EXCLUDED.expires_at
                WHERE gateway_drafts.expires_at <= NOW() OR gateway_drafts.media_url = EXCLUDED.media_url
                RETURNING session_id
            """, (session_id, media_type, media_url, settings.DRAFT_MAPPING_TTL_SECONDS))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                (db_session_id,) = row
                return db_session_id

@retry_on_connection_error
def get_draft(session_id: str) -> Draft | None:
    """
    Retrieves the draft of a session.

    Args:
        session_id (str):
            Session the draft belongs to.

    Returns:
        Draft | None:
            The session's draft; None if there is none or it has expired.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT gateway_sessions.chat_id, gateway_drafts.media_type, gateway_drafts.media_url
                FROM gateway_drafts
                JOIN gateway_sessions ON gateway_sessions.session_id = gateway_drafts.session_id
                WHERE gateway_drafts.session_id = %s AND gateway_drafts.expires_at > NOW()
            """, (session_id,))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                db_chat_id, db_media_type, db_media_url = row
                return Draft(session_id=session_id, chat_id=db_chat_id, media_type=db_media_type, media_url=db_media_url)

@retry_on_connection_error
def get_all_drafts() -> list[Draft]:
    """
    Retrieves every draft that has not expired.

    Args:
        None

    Returns:
        list[Draft]:
            The draft of each session; empty if there is none.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT gateway_drafts.session_id, gateway_sessions.chat_id, gateway_drafts.media_type, gateway_drafts.media_url
                FROM gateway_drafts
                JOIN gateway_sessions ON gateway_sessions.session_id = gateway_drafts.session_id
                WHERE gateway_drafts.expires_at > NOW()
            """)
            return [
                Draft(session_id=db_session_id, chat_id=db_chat_id, media_type=db_media_type, media_url=db_media_url)
                for db_session_id, db_chat_id, db_media_type, db_media_url in cur.fetchall()
            ]

@retry_on_connection_error
def delete_draft(session_id: str) -> str | None:
    """
    Deletes the draft of a session.

    Args:
        session_id (str):
            Session the draft belongs to.

    Returns:
        str | None:
            The session_id of the deleted draft; None if there was no draft.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gateway_drafts WHERE session_id = %s RETURNING session_id", (session_id,))
            row = cur.fetchone()
            if row is None:
                return None
            else:
                (db_session_id,) = row
                return db_session_id

@retry_on_connection_error
def clear_expired_draft() -> int:
    """
    Deletes every expired draft, whichever session it belongs to.

    Args:
        None

    Returns:
        int:
            The number of drafts deleted.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gateway_drafts WHERE expires_at <= NOW()")
            return cur.rowcount

# =============================================================================
