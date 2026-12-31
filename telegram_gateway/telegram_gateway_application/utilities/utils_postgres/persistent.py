# =============================================================================
# File        : persistent.py
# Description : Stores application-wide values in PostgreSQL that must survive a restart.
# Author      : SorinoSSK
# Created On  : 2026-12-30
#
# Features    :
#   - Records when a session reset was triggered, retrieves it, and clears it.
#   - Stores and retrieves whether Tier 2's gateway_alert is armed.
#
# Notes       :
#   - The gateway_persistent table and its row are created by database.py::initialise_database().
#   - There should only be one row in the table at any point in time, so rows are updated and never inserted or deleted here.
#   - Connection failures are retried, then raised to the caller as OperationalError.
#
# =============================================================================
# I M P O R T   H E A D E R

from datetime import datetime

from .database import request_postgres_connection, retry_on_connection_error

# =============================================================================

@retry_on_connection_error
def update_session_reset_trigger() -> None:
    """
    Records the current time as when a session reset was triggered, replacing any earlier time.

    Args:
        None

    Returns:
        None

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE gateway_persistent SET session_reset_trigger = NOW()")

@retry_on_connection_error
def get_session_reset_trigger() -> datetime | None:
    """
    Retrieves when the outstanding session reset was triggered.

    Args:
        None

    Returns:
        datetime | None:
            The time the reset was triggered; None if no reset is outstanding.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT session_reset_trigger FROM gateway_persistent")
            (db_session_reset_trigger,) = cur.fetchone()
            return db_session_reset_trigger

@retry_on_connection_error
def clear_session_reset_trigger() -> None:
    """
    Sets the session reset trigger to null, meaning no reset is outstanding.

    Args:
        None

    Returns:
        None

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE gateway_persistent SET session_reset_trigger = NULL")

@retry_on_connection_error
def get_tier2_alert_armed() -> bool:
    """
    Retrieves whether Tier 2's gateway_alert is armed.

    Args:
        None

    Returns:
        bool:
            True if no alert is outstanding; False if a gateway_alert has not yet been followed by its gateway_recover.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT tier2_alert_armed FROM gateway_persistent")
            (db_tier2_alert_armed,) = cur.fetchone()
            return db_tier2_alert_armed

@retry_on_connection_error
def set_tier2_alert_armed(armed: bool) -> None:
    """
    Stores whether Tier 2's gateway_alert is armed.

    Args:
        armed (bool):
            True if no alert is outstanding; False once a gateway_alert has been raised.

    Returns:
        None

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE gateway_persistent SET tier2_alert_armed = %s", (armed,))

# =============================================================================
