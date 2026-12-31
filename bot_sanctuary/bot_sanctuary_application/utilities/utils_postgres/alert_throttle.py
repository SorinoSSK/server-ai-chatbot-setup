# =============================================================================
# File        : alert_throttle.py
# Description : Stores the gateway_alert count and the time of its last notification email in PostgreSQL.
# Author      : SorinoSSK
# Created On  : 2026-12-31
#
# Features    :
#   - Counts each gateway_alert within a cooldown window.
#   - Checks whether a notification email may be sent, and records when one was.
#   - Clears the count and the email time together.
#
# Notes       :
#   - The sanctuary_alert_throttle table and its row are created by database.py::initialise_database().
#   - There should only be one row in the table at any point in time, so the row is updated and never inserted or deleted here.
#   - Connection failures are retried, then logged and never raised to the caller.
#
# =============================================================================
# I M P O R T   H E A D E R

from ...config import settings
from .database import request_postgres_connection, retry_on_connection_error, return_on_failure

# =============================================================================

@return_on_failure(None)
@retry_on_connection_error
def record_gateway_alert_occurrence() -> int | None:
    """
    Adds one to the gateway_alert count.

    Args:
        None

    Returns:
        int | None:
            The new count; None if it could not be saved.

    Notes:
        - The window starts at the first alert and lasts settings.GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS, then the count starts again at 1.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE sanctuary_alert_throttle
                SET occurrence_count = CASE WHEN count_expires_at > NOW() THEN occurrence_count + 1 ELSE 1 END,
                    count_expires_at = CASE WHEN count_expires_at > NOW() THEN count_expires_at ELSE NOW() + %s * INTERVAL '1 second' END
                RETURNING occurrence_count
            """, (settings.GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS,))
            (db_occurrence_count,) = cur.fetchone()
            return db_occurrence_count

@return_on_failure(True)
@retry_on_connection_error
def should_notify_gateway_alert() -> bool:
    """
    Checks whether a gateway_alert notification email should be sent now.

    Args:
        None

    Returns:
        bool:
            True if no email was sent within settings.GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS, or the check fails; otherwise False.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT last_notified_at IS NULL OR last_notified_at <= NOW() - %s * INTERVAL '1 second'
                FROM sanctuary_alert_throttle
            """, (settings.GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS,))
            (db_should_notify,) = cur.fetchone()
            return db_should_notify

@return_on_failure(None)
@retry_on_connection_error
def mark_gateway_alert_notified() -> None:
    """
    Records the current time as when the last notification email was sent.

    Args:
        None

    Returns:
        None

    Notes:
        - Should only be called after the email has been sent successfully.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE sanctuary_alert_throttle SET last_notified_at = NOW()")

@return_on_failure(None)
@retry_on_connection_error
def reset_gateway_alert_throttle() -> None:
    """
    Clears the gateway_alert count and the last email time, treating the incident as over.

    Args:
        None

    Returns:
        None
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE sanctuary_alert_throttle
                SET occurrence_count = 0, count_expires_at = NULL, last_notified_at = NULL
            """)

# =============================================================================
