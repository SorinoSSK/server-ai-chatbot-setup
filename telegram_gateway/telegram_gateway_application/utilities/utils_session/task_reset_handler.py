# =============================================================================
# File        : task_reset_handler.py
# Description : Clears expired tasks from PostgreSQL on a schedule.
# Author      : SorinoSSK
# Created On  : 2026-12-30
#
# Features    :
#   - Background loop clearing every expired task, once per TASK_RESET_INTERVAL_SECONDS.
#
# Notes       :
#   - Only expired tasks are cleared, open tasks and sessions are left untouched.
#   - Expired tasks are already ignored by every lookup, so this only keeps the table small.
#
# =============================================================================
# I M P O R T   H E A D E R

import logging
import threading

from ...config import settings
from ..utils_postgres.user_task import clear_expired_task

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Signals the background loop started by start_task_reset() to stop.
_task_reset_stop_event = threading.Event()
_task_reset_thread: threading.Thread | None = None

# =============================================================================

def _task_reset_loop() -> None:
    """
    Background loop clearing expired tasks every TASK_RESET_INTERVAL_SECONDS, until stop_task_reset() is called.

    Args:
        None

    Returns:
        None

    Notes:
        - A failed run is logged and tried again at the next interval.
    """
    while not _task_reset_stop_event.wait(settings.TASK_RESET_INTERVAL_SECONDS):
        try:
            cleared = clear_expired_task()
            logger.info(f"Cleared {cleared} expired task(s).")
        except Exception:
            logger.exception(f"Failed to clear expired tasks. Trying again in {settings.TASK_RESET_INTERVAL_SECONDS}s.")

def start_task_reset() -> None:
    """
    Starts the background loop clearing expired tasks, if one is not already running.

    Args:
        None

    Returns:
        None

    Notes:
        - Runs until stop_task_reset() is called.
    """
    global _task_reset_thread

    if _task_reset_thread is not None and _task_reset_thread.is_alive():
        return
    else:
        _task_reset_stop_event.clear()
        _task_reset_thread = threading.Thread(target=_task_reset_loop, daemon=True)
        _task_reset_thread.start()
        logger.info(f"Started clearing expired tasks (every {settings.TASK_RESET_INTERVAL_SECONDS}s).")

def stop_task_reset() -> None:
    """
    Stops the background loop clearing expired tasks.

    Args:
        None

    Returns:
        None

    Notes:
        - Does not wait for a run already in progress.
    """
    _task_reset_stop_event.set()

# =============================================================================
