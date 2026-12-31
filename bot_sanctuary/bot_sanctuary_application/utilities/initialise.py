# =============================================================================
# File        : initialise.py
# Description : Provides centralised application initialisation for the Bot Sanctuary application.
# Author      : SorinoSSK
# Created On  : 2026-09-06
#
# Features    :
#   - Startup sweep clearing every leftover on-disk session directory, ahead of everything else.
#   - Starts/stops every LLM provider's own always-on service, ahead of the LLM credential smoke test.
#   - One-off LLM credential smoke test performed during startup.
#   - One-off git host sync (generating any newly-needed deploy keypair/ssh_config Host block) then resolution/diagnostic performed during startup (settings.GIT_HOSTS against GIT_SSH_DIR's own ssh_config).
#   - PostgreSQL connection pool initialisation and table creation.
#   - RabbitMQ consume connection and background consumer lifecycle management.
#   - Unconditional bot_started broadcast on every startup, ahead of crash recovery.
#   - Crash-recovery sweep for sessions left dangling by a prior run.
#   - Starts the optional daily timed global session reset, if configured.
#   - Graceful shutdown of active session workers ahead of connection teardown, then the LLM services above.
#
# Notes       :
#   - Intended to be invoked once during application startup and once during shutdown.
#   - LLM services are started before the credential smoke test, since a provider's credential may need resolving first.
#   - LLM services are stopped after every session worker has finished, since a worker's last turn may still be mid-call against one.
#   - See README.md for the full startup/shutdown sequence and design rationale.
#
# =============================================================================
# I M P O R T   H E A D E R

import socket
import logging

from collections.abc import Callable

import pika

from psycopg2 import OperationalError

from ..config import settings
from .utilities import ShutdownSignal
from .utils_agents.agent_interface import initialise_llm_services, terminate_llm_services, test_llm_tokens
from .utils_queue.queue import (
    initialise_rabbitmq_connection,
    start_queue_consumer,
    stop_queue_consumer,
    close_rabbitmq_connection,
    RabbitMQPublisher
)
from .utils_postgres.database import initialise_postgres_connection, initialise_database, close_postgres_connection
from .utils_workspace.git_hosts import sync_git_hosts, resolve_git_hosts
from .utils_session.session_worker import (
    clear_all_session_directories,
    resync_orphaned_sessions,
    shutdown_all_session_workers,
    start_session_reset_schedule,
    stop_session_reset_schedule
)

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Raised when PostgreSQL or RabbitMQ cannot be reached.
_CONNECTION_ERRORS = (OperationalError, pika.exceptions.AMQPConnectionError, ConnectionError, TimeoutError, socket.gaierror)

# =============================================================================

def _push_bot_started() -> None:
    """
    Publishes an unconditional bot_started event to telegram_gateway on every application startup.

    Fired regardless of cause - a genuine crash-recovery restart or a routine redeploy alike - since either way this application has no memory of what it was doing before.

    Args:
        None

    Returns:
        None

    Notes:
        - Fired once RabbitMQ connectivity is already confirmed, ahead of the crash-recovery sweep.
        - Best-effort and non-fatal - a failed publish is logged and startup proceeds regardless.
    """
    publisher = RabbitMQPublisher()
    try:
        if publisher.publish({"type": "bot_started"}):
            logger.info("Published bot_started - this application has just started (crash-recovery restart or a routine redeploy).")
        else:
            logger.error("Failed to publish bot_started - telegram_gateway's own PENDING_RESET_MAX_WAIT_SECONDS ceiling sweep remains the fallback for whatever this was meant to reconcile.")
    finally:
        publisher.close()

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
    Runs application startup steps.

    Starts every LLM provider's own always-on service, performs the LLM credential smoke test, syncs then resolves settings.GIT_HOSTS against GIT_SSH_DIR's own ssh_config, opens the PostgreSQL connection pool, establishes the RabbitMQ consume connection, creates the PostgreSQL tables, broadcasts bot_started, recovers any sessions left dangling by a prior run, starts the optional timed session reset schedule, and starts the background message consumer.

    Args:
        shutdown_event (ShutdownSignal):
            Signal set when a shutdown has been requested or startup has failed.

    Returns:
        bool:
            True once fully initialised; False if shutdown was requested first or startup failed.

    Notes:
        - A connection lost after the first successful connection is retried from the step that failed - see _run_startup_steps().
        - An unexpected error is logged as critical and triggers a graceful shutdown.
        - See README.md for the full startup sequence and its design rationale.
    """
    try:
        clear_all_session_directories()

        initialise_llm_services()
        test_llm_tokens()

        sync_git_hosts()
        resolve_git_hosts()

        if not initialise_postgres_connection(shutdown_event):
            return False
        elif not initialise_rabbitmq_connection(shutdown_event):
            return False
        elif not _run_startup_steps([
            initialise_database,
            _push_bot_started,
            resync_orphaned_sessions,
            start_session_reset_schedule,
            start_queue_consumer
        ], shutdown_event):
            return False
        else:
            logger.info("Bot Sanctuary application initialised.")
            return True
    except Exception:
        logger.critical("Unexpected error during application startup; terminating.", exc_info=True)
        shutdown_event.trig_terminating_signal()
        return False

def terminate_application() -> None:
    """
    Runs application shutdown steps.

    Stops the timed session reset schedule and accepting new messages, allows active session workers to finish their current work, stops every LLM provider's own always-on service, then closes the RabbitMQ and PostgreSQL connections.

    Args:
        None

    Returns:
        None

    Notes:
        - See README.md for the full shutdown sequence and its design rationale.
    """
    stop_session_reset_schedule()
    stop_queue_consumer()
    shutdown_all_session_workers()
    terminate_llm_services()
    close_rabbitmq_connection()
    close_postgres_connection()
    logger.info("Bot Sanctuary application terminated.")

# =============================================================================
