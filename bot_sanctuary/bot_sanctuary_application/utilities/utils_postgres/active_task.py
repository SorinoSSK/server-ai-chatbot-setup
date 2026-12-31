# =============================================================================
# File        : active_task.py
# Description : Stores the tasks accepted but not yet finished in PostgreSQL.
# Author      : SorinoSSK
# Created On  : 2026-12-31
#
# Features    :
#   - Records a task when it is accepted and removes it when it is finished.
#   - Lists every task a prior run left unfinished.
#
# Notes       :
#   - The sanctuary_active_tasks table is created by database.py::initialise_database().
#   - Connection failures are retried, then logged and never raised to the caller.
#
# =============================================================================
# I M P O R T   H E A D E R

from .database import request_postgres_connection, retry_on_connection_error, return_on_failure

# =============================================================================

@return_on_failure(None)
@retry_on_connection_error
def mark_task_active(task_id: str, session_id: str) -> None:
    """
    Records that a task has been accepted but not yet finished.

    Args:
        task_id (str):
            Identifier of the accepted task.

        session_id (str):
            Session the task belongs to.

    Returns:
        None

    Notes:
        - A task that is already recorded has its session updated.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO sanctuary_active_tasks (task_id, session_id)
                VALUES (%s, %s)
                ON CONFLICT (task_id) DO UPDATE SET session_id = EXCLUDED.session_id
            """, (task_id, session_id))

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

@return_on_failure({})
@retry_on_connection_error
def sweep_orphaned_sessions() -> dict[str, str]:
    """
    Retrieves every recorded task and the session it belongs to.

    Args:
        None

    Returns:
        dict[str, str]:
            {task_id: session_id} for every recorded task; empty if there are none or the query fails.

    Notes:
        - Intended to be called once at startup, before any new task is accepted.
    """
    with request_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT task_id, session_id FROM sanctuary_active_tasks")
            return dict(cur.fetchall())

# =============================================================================
