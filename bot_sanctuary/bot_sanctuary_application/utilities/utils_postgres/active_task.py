# =============================================================================
# File        : active_task.py
# Description : Stores the tasks accepted but not yet finished in PostgreSQL.
# Author      : SorinoSSK
# Created On  : 2026-12-31
#
# Features    :
#   - Records a task and its message when it is accepted, and removes it when it is finished.
#   - Lists every task a prior run left unfinished, and counts how often each is re-run.
#
# Notes       :
#   - The sanctuary_active_tasks table is created by database.py::initialise_database().
#   - Connection failures are retried, then logged and never raised to the caller, except by get_unfinished_tasks().
#
# =============================================================================
# I M P O R T   H E A D E R

from dataclasses import dataclass

from psycopg2.extras import Json

from ...config import settings
from .database import request_postgres_connection, retry_on_connection_error, return_on_failure

# =============================================================================

@dataclass(frozen=True)
class UnfinishedTask:
    """
    One task a prior run accepted but did not finish.

    Attributes:
        task_id (str)

        session_id (str)

        messages (list[dict]):
            The messages saved with the task, oldest first; empty if none were saved.

        attempts (int):
            How many times the task has already been re-run.

        expired (bool):
            True if the task is older than TASK_RERUN_MAX_AGE_SECONDS.
    """
    task_id: str
    session_id: str
    messages: list[dict]
    attempts: int
    expired: bool

@return_on_failure(None)
@retry_on_connection_error
def mark_task_active(task_id: str, session_id: str, *, message: dict) -> None:
    """
    Records that a task has been accepted but not yet finished, with the message it arrived with.

    Args:
        task_id (str):
            Identifier of the accepted task.

        session_id (str):
            Session the task belongs to.

        message (dict):
            The accepted message, without any media URL.

    Returns:
        None

    Notes:
        - A task that is already recorded has its session updated and the message added to its list, unless the list already holds it.
        - message is keyword-only, since return_on_failure() logs positional arguments.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO sanctuary_active_tasks AS task (task_id, session_id, payload)
                VALUES (%s, %s, %s)
                ON CONFLICT (task_id) DO UPDATE SET
                    session_id = EXCLUDED.session_id,
                    payload = CASE
                        WHEN task.payload @> EXCLUDED.payload THEN task.payload
                        ELSE COALESCE(task.payload, '[]'::jsonb) || EXCLUDED.payload
                    END
            """, (task_id, session_id, Json([message])))

@return_on_failure(None)
@retry_on_connection_error
def mark_task_complete(task_id: str) -> None:
    """
    Removes the record of a finished task.

    Args:
        task_id (str):
            Identifier of the task to remove.

    Returns:
        None

    Notes:
        - Must be called on every path a task can finish through, so it is not mistaken for an unfinished task at the next startup.
        - Does nothing if the task is not recorded.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sanctuary_active_tasks WHERE task_id = %s", (task_id,))

@return_on_failure(None)
@retry_on_connection_error
def mark_task_rerun(task_id: str) -> None:
    """
    Counts one more re-run of an unfinished task.

    Args:
        task_id (str):
            Identifier of the task about to be re-run.

    Returns:
        None
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE sanctuary_active_tasks SET attempts = attempts + 1 WHERE task_id = %s", (task_id,))

@retry_on_connection_error
def get_unfinished_tasks() -> list[UnfinishedTask]:
    """
    Retrieves every recorded task, oldest first.

    Args:
        None

    Returns:
        list[UnfinishedTask]:
            Every recorded task; empty if there are none.

    Raises:
        OperationalError:
            If PostgreSQL cannot be reached.

    Notes:
        - Intended to be called once at startup, before any new task is accepted.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT task_id, session_id, COALESCE(payload, '[]'::jsonb), attempts,
                       created_at < NOW() - %s * INTERVAL '1 second'
                FROM sanctuary_active_tasks
                ORDER BY created_at
            """, (settings.TASK_RERUN_MAX_AGE_SECONDS,))
            return [UnfinishedTask(*row) for row in cur.fetchall()]

# =============================================================================
