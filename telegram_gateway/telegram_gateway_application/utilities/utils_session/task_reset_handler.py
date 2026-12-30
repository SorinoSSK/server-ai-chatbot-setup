# =============================================================================
# File        : task_reset_handler.py
# Description : Clears expired tasks, drafts and polls from PostgreSQL on a schedule.
# Author      : SorinoSSK
# Created On  : 2026-12-30
#
# Features    :
#   - Background loop clearing every expired task, draft and poll, once per TASK_RESET_INTERVAL_SECONDS.
#
# Notes       :
#   - Only expired tasks, drafts and polls are cleared, open ones and sessions are left untouched.
#   - Expired tasks, drafts and polls are already ignored by every lookup, so this only keeps the tables small.
#
# =============================================================================
# I M P O R T   H E A D E R

import logging
import threading

from ...config import settings
from ..utils_postgres.user_task import clear_expired_task
from ..utils_postgres.user_draft import clear_expired_draft
from ..utils_postgres.user_poll import clear_expired_poll

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Signals the background loop started by start_task_reset() to stop.
_task_reset_stop_event = threading.Event()
_task_reset_thread: threading.Thread | None = None

# =============================================================================

def _task_reset_loop() -> None:
    """
    Background loop clearing expired tasks, drafts and polls every TASK_RESET_INTERVAL_SECONDS, until stop_task_reset() is called.

    Args:
        None

    Returns:
        None

    Notes:
        - A failed run is logged and tried again at the next interval.
        - Tasks, drafts and polls are cleared separately, so a failure in one does not skip the others.
    """
    while not _task_reset_stop_event.wait(settings.TASK_RESET_INTERVAL_SECONDS):
        try:
            cleared = clear_expired_task()
            logger.info(f"Cleared {cleared} expired task(s).")
        except Exception:
            logger.exception(f"Failed to clear expired tasks. Trying again in {settings.TASK_RESET_INTERVAL_SECONDS}s.")

        try:
            cleared = clear_expired_draft()
            logger.info(f"Cleared {cleared} expired draft(s).")
        except Exception:
            logger.exception(f"Failed to clear expired drafts. Trying again in {settings.TASK_RESET_INTERVAL_SECONDS}s.")

        try:
            cleared = clear_expired_poll()
            logger.info(f"Cleared {cleared} expired poll(s).")
        except Exception:
            logger.exception(f"Failed to clear expired polls. Trying again in {settings.TASK_RESET_INTERVAL_SECONDS}s.")

def start_task_reset() -> None:
    """
    Starts the background loop clearing expired tasks, drafts and polls, if one is not already running.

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
        logger.info(f"Started clearing expired tasks, drafts and polls (every {settings.TASK_RESET_INTERVAL_SECONDS}s).")

def stop_task_reset() -> None:
    """
    Stops the background loop clearing expired tasks, drafts and polls.

    Args:
        None

    Returns:
        None

    Notes:
        - Does not wait for a run already in progress.
    """
    _task_reset_stop_event.set()

# =============================================================================
