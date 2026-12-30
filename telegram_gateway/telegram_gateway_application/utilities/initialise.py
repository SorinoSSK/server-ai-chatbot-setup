# =============================================================================
# File        : initialise.py
# Description : Provides centralised application initialisation for the Telegram Gateway application.
# Author      : SorinoSSK
# Created On  : 2026-08-29
#
# Features    :
#   - PostgreSQL connection pool initialisation.
#   - RabbitMQ queue initialisation.
#   - Redis connection initialisation.
#   - Loads Tier 2's armed/disarmed alert state from Redis, so a gateway_alert left outstanding by a prior run still receives its paired gateway_recover (see CCR-019, CODE_NON_COMPLIANCE.md).
#   - Closes out drafts and polls orphaned by a previous run before polling resumes.
#   - Resyncs any deferred session_reset that became resolvable while the gateway was down, and starts the periodic backstop that force-applies one that's been pending too long regardless.
#   - Starts the periodic clean-up of expired tasks, drafts and polls.
#
# Notes       :
#   - Intended to be executed once during application startup.
#   - Initialisation order should follow application dependency requirements.
#
# =============================================================================
# I M P O R T   H E A D E R

import socket
import logging
import threading

from collections.abc import Callable

import pika

from psycopg2 import OperationalError

from ..config import settings
from .utilities import ShutdownSignal
from .utils_postgres.database import initialise_postgres_connection, initialise_database, close_postgres_connection
from .utils_queue.queue import (
    initialise_rabbitmq_connection,
    start_queue_consumer,
    stop_queue_consumer,
    close_rabbitmq_connection
)
from .utils_redis.database import initialise_redis_connection, close_redis_connection
from .utils_queue.error_handling import load_tier2_alert_state
from .utils_telegram.gateway_inbound import poll_updates, stop_polling
from .utils_telegram.utilities.image_draft_handler import close_orphaned_drafts
from .utils_telegram.utilities.poll_response_handler import close_orphaned_polls
from .utils_session.session_reset_handler import (
    resync_pending_resets, 
    start_pending_reset_ceiling_sweep, 
    stop_pending_reset_ceiling_sweep
)
from .utils_session.task_reset_handler import start_task_reset, stop_task_reset

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Raised when PostgreSQL or RabbitMQ cannot be reached.
_CONNECTION_ERRORS = (OperationalError, pika.exceptions.AMQPConnectionError, ConnectionError, TimeoutError, socket.gaierror)

# =============================================================================

def _run_startup_steps(steps: list[Callable], shutdown_event: ShutdownSignal) -> bool:
    """
    Runs each startup step in order, repeating a step whenever PostgreSQL or RabbitMQ is lost during it.

    Args:
        steps (list[Callable]):
            Startup functions to run, each taking no arguments.

        shutdown_event (ShutdownSignal):
            Signal set when a shutdown has been requested.

    Returns:
        bool:
            True once every step has completed; False if shutdown was requested first.

    Notes:
        - Only the failed step is repeated, so completed steps never run twice.
        - Any other exception propagates immediately and is not retried.
    """
    for step in steps:
        while True:
            try:
                step()
                break
            except _CONNECTION_ERRORS as e:
                delay = settings.DB_CONNECT_RETRY_DELAY_SECONDS if isinstance(e, OperationalError) else settings.Q_CONNECT_RETRY_DELAY_SECONDS
                logger.warning(f"Connection lost during startup step {step.__name__}: {type(e).__name__}: {e}. Retrying in {delay}s...")
                if shutdown_event.wait(timeout=delay):
                    logger.info("Shutdown requested while retrying startup.")
                    return False
    return True

def initialise_application(shutdown_event: ShutdownSignal) -> bool:
    """
    Initialises PostgreSQL and RabbitMQ, then starts the RabbitMQ consumer and Telegram polling threads.

    Args:
        shutdown_event (ShutdownSignal):
            Signal set when a shutdown has been requested or startup has failed.

    Returns:
        bool:
            True once fully initialised; False if shutdown was requested first or startup failed.

    Notes:
        - A connection lost after the first successful connection is retried from the step that failed - see _run_startup_steps().
        - An unexpected error is logged as critical and triggers a graceful shutdown.
        - initialise_postgres_connection() and initialise_rabbitmq_connection() each block, retrying indefinitely, until connected or shutdown is requested. initialise_redis_connection() does so only while REDIS_FORCE_INFINITE_RETRY is enabled. See their own docstrings.
    """

    try:
        if not initialise_postgres_connection(shutdown_event):
            return False
        elif not initialise_rabbitmq_connection(shutdown_event):
            return False
        elif not _run_startup_steps([
            initialise_database,
            start_queue_consumer,
            initialise_redis_connection,
            load_tier2_alert_state,
            close_orphaned_drafts,
            close_orphaned_polls,
            resync_pending_resets,
            start_pending_reset_ceiling_sweep,
            start_task_reset
        ], shutdown_event):
            return False
        else:
            # Starts the Telegram long polling loop on its own thread.
            threading.Thread(target=poll_updates, daemon=True).start()

            logger.info("Telegram Gateway application initialised.")
            return True
    except Exception:
        logger.critical("Unexpected error during application startup; terminating.", exc_info=True)
        shutdown_event.trig_terminating_signal()
        return False

def terminate_application() -> None:
    """
    Stops Telegram polling, the pending-reset ceiling sweep, the expired task, draft and poll clean-up, and the RabbitMQ consumer, then closes the RabbitMQ/Redis/PostgreSQL connections.

    Args:
        None

    Returns:
        None
    """
    stop_polling()
    stop_pending_reset_ceiling_sweep()
    stop_task_reset()
    stop_queue_consumer()
    close_rabbitmq_connection()
    close_redis_connection()
    close_postgres_connection()
    logger.info("Telegram Gateway application terminated.")

# =============================================================================
