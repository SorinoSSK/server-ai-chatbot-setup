# =============================================================================
# File        : utilities.py
# Description : Provides reusable utility functions/classes shared across the application.
# Author      : SorinoSSK
# Created On  : 2026-09-06
#
# Notes       :
#   - Contains common helper and utility functions.
#   - Intended for functions that are reused by multiple modules.
#   - Avoid placing application-specific business logic in this file.
#   - Avoid implementing functions that have dependencies on external files.
#
# =============================================================================
# I M P O R T   H E A D E R

import signal
import threading

from collections.abc import Callable
from datetime import datetime

from ..config import settings

# =============================================================================

def application_time() -> datetime:
    """
    Returns the application's current time, as a timezone-aware datetime anchored to settings.TZ.

    Args:
        None

    Returns:
        datetime:
            The current time in settings.TZ.

    Notes:
        - The single source of truth for "what time is it right now" throughout the application - every module needing the current time should call this rather than datetime.now()/time.time() directly, so every timing decision and every stored timestamp agrees on the same clock.
        - Anchored to settings.TZ, not the container's OS-level local time directly - same reasoning as logging_setup.py's log timestamps.
    """
    return datetime.now(settings.TZ)

def application_time_diff(reference: float) -> float:
    """
    Computes the number of seconds elapsed since a previously captured epoch timestamp, measured against application_time().

    Args:
        reference (float):
            An earlier point in time as a POSIX timestamp - normally application_time().timestamp(), as stored by whatever originally recorded it.

    Returns:
        float:
            Elapsed seconds since reference, measured against application_time().

    Notes:
        - Exists alongside application_time() for callers that persist a bare epoch float rather than a datetime, and only ever need the elapsed duration back, not the wall-clock time itself.
    """
    return application_time().timestamp() - reference

class ShutdownRequested(BaseException):
    """
    Raised on the main thread when a shutdown signal is received.

    Derives from BaseException, so `except Exception` blocks do not catch it.
    """

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum

class ShutdownSignal(threading.Event):
    """
    Wraps threading.Event to add is_terminating(), trig_terminating_signal() and a signal handler, handle_signal().

    Example:
        shutdown_event = ShutdownSignal()
        setShutdownCallback(shutdown_event.handle_signal)
        try:
            shutdown_event.wait()
        except ShutdownRequested:
            shutdown_event.trig_terminating_signal()
    """

    def __init__(self) -> None:
        super().__init__()
        # Set by the first shutdown signal, so later signals do not raise again.
        self._shutdown_requested = False

    def is_terminating(self) -> bool:
        """
        Check whether shutdown has been signalled.

        Args:
            None

        Returns:
            bool:
                True if signalled; otherwise False.
        """
        return self.is_set()

    def trig_terminating_signal(self) -> None:
        """
        Signals shutdown to every thread by setting the event.

        Args:
            None

        Returns:
            None
        """
        self.set()

    def handle_signal(self, signum, frame) -> None:
        """
        Signal handler compatible with signal.signal() - interrupts the main thread with ShutdownRequested when invoked.

        Args:
            signum (int):
                Signal number received.

            frame:
                Unused, passed by the signal module.

        Returns:
            None

        Raises:
            ShutdownRequested:
                On the first signal, carrying the signal number.

        Notes:
            - Takes no lock and logs nothing, since the main thread may already hold the lock it would wait for.
            - Only the first signal raises; later ones return without effect.
        """
        if self._shutdown_requested:
            return
        else:
            self._shutdown_requested = True
            raise ShutdownRequested(signum)

def setShutdownCallback(callback: Callable | signal.Handlers) -> None:
    """
    Sets the handler run for SIGINT and SIGTERM.

    Args:
        callback (Callable | signal.Handlers):
            Signal handler taking the signal number and frame, or signal.SIG_IGN or signal.SIG_DFL.

    Returns:
        None

    Notes:
        - Must be called on the main thread, as required by the signal module.
    """
    signal.signal(signal.SIGINT, callback)
    signal.signal(signal.SIGTERM, callback)

# =============================================================================
