# =============================================================================
# File        : queue.py
# Description : File responsible for initialising, managing, and terminating RabbitMQ connections.
# Author      : SorinoSSK
# Created On  : 2026-08-29
#
# Features    :
#   - Manages task exchange through RabbitMQ queues to enable communication between backend systems.
#
# Notes       :
#   - Always use the helper functions in this file to enqueue and dequeue tasks.
#
# =============================================================================
# I M P O R T   H E A D E R

import pika
import json
import time
import logging
import threading
from psycopg2 import OperationalError

from ...config import settings
from ..utilities import ShutdownSignal
from .message_handler import process_message

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# Publish and consume each use their own dedicated connection, since a pika BlockingConnection must not be shared or used concurrently across threads.
# _lock_publish guards _connection_publish/_channel_publish end to end - both their lifecycle (open in _initialise_rabbitmq_publish_connection(), close in close_rabbitmq_connection()) and their actual use (queue_declare()/basic_publish() in queue_push_task()) - deliberately the same lock for both, since a publish call and a concurrent reconnect/close are contending for the same shared object and must exclude each other too, not just exclude within their own kind. Unlike consume below, publish is called from many independent threads (every send_*()/stop_poll() in gateway_outbound.py, across every concurrent thread class), so it cannot rely on single-thread confinement the way consume does - see CCR-021 (CODE_NON_COMPLIANCE.md).
# _lock_consume only ever needs to guard _connection_consume/_channel_consume's lifecycle and _consumer_running - actual use (basic_consume()/start_consuming()) is confined to the single _consumer_thread by construction (only ever started once, guarded by _consumer_running), so no second thread ever calls those directly. The one legitimate cross-thread interaction, stop_queue_consumer(), uses pika's own add_callback_threadsafe() to hand the call back to the connection's own thread rather than invoking a channel method directly from outside it - so consume was never exposed to the same hazard publish had, and needs no equivalent widening.
_lock_publish = threading.RLock()
_lock_consume = threading.RLock()

_connection_publish = None
_channel_publish = None

_connection_consume = None
_channel_consume = None

_consumer_thread = None
_consumer_running = False

# Tracks failed attempts per message body, so a deterministically-failing message is eventually dropped instead of being requeued forever.
# In-memory only - only ever touched from the single consumer thread (pika callbacks run sequentially), no lock needed.
_message_attempts: dict[bytes, int] = {}

# =============================================================================

def _build_rabbitmq_parameters() -> pika.ConnectionParameters:
    """
    Builds the connection parameters shared by both the publish and consume RabbitMQ connections.

    Args:
        None

    Returns:
        pika.ConnectionParameters:
            Parameters built from the application's RabbitMQ configuration.
    """
    credentials = pika.PlainCredentials(settings.Q_USER, settings.Q_PASSWORD)
    return pika.ConnectionParameters(
        host=settings.Q_HOST,
        port=settings.Q_PORT,
        virtual_host=settings.Q_VHOST,
        credentials=credentials,
        heartbeat=settings.Q_HEARTBEAT,
        blocked_connection_timeout=settings.Q_BLOCKED_CONNECTION_TIMEOUT
    )

def _initialise_rabbitmq_publish_connection() -> None:
    """
    Opens the RabbitMQ connection used for publishing, reused across requests.

    Args:
        None

    Returns:
        None

    Raises:
        pika.exceptions.AMQPConnectionError:
            If the connection cannot be established.
    """
    global _connection_publish, _channel_publish
    with _lock_publish:
        if _connection_publish is None or _connection_publish.is_closed:
            try:
                _connection_publish = pika.BlockingConnection(_build_rabbitmq_parameters())
                _channel_publish = _connection_publish.channel()
                logger.info("RabbitMQ publish connection initialised")

            except pika.exceptions.AMQPConnectionError as e:
                logger.critical(f"Failed to connect to RabbitMQ (publish): {e}")
                raise
        else:
            logger.warning("Reinitialisation of RabbitMQ publish connection occured. No new RabbitMQ initialisation is made.")

def _initialise_rabbitmq_consume_connection() -> None:
    """
    Opens the RabbitMQ connection used by the background consumer thread.

    Args:
        None

    Returns:
        None

    Raises:
        pika.exceptions.AMQPConnectionError:
            If the connection cannot be established.
    """
    global _connection_consume, _channel_consume
    with _lock_consume:
        if _connection_consume is None or _connection_consume.is_closed:
            try:
                _connection_consume = pika.BlockingConnection(_build_rabbitmq_parameters())
                _channel_consume = _connection_consume.channel()
                logger.info("RabbitMQ consume connection initialised")

            except pika.exceptions.AMQPConnectionError as e:
                logger.critical(f"Failed to connect to RabbitMQ (consume): {e}")
                raise
        else:
            logger.warning("Reinitialisation of RabbitMQ consume connection occured. No new RabbitMQ initialisation is made.")

def initialise_rabbitmq_connection(shutdown_event: ShutdownSignal) -> bool:
    """
    Initialises both the publish and consume RabbitMQ connections.

    Retries indefinitely, with a fixed delay between attempts, whenever RabbitMQ is not yet reachable - blocks the caller until both connections succeed or shutdown is requested rather than giving up after a bounded number of attempts.

    Args:
        shutdown_event (ShutdownSignal):
            Signal set when a shutdown has been requested.

    Returns:
        bool:
            True once connected; False if shutdown was requested first.

    Notes:
        - Startup-only behaviour: intended for initialise.py::initialise_application(), so a transient RabbitMQ-not-up-yet race at container start does not crash-exit the whole application.
        - Runtime reconnection (once the application is already up) goes through queue_push_task()'s own bounded retry or queue_consume_task()'s own reconnect loop instead - see their docstrings. Neither of those is affected by this function.
        - Any exception other than pika.exceptions.AMQPConnectionError or OSError (e.g. a credential/vhost misconfiguration surfaced as a different pika exception type) still propagates immediately and is not retried.
    """
    while not shutdown_event.is_terminating():
        try:
            _initialise_rabbitmq_publish_connection()
            _initialise_rabbitmq_consume_connection()
            return True
        # pika raises some failures, such as an unresolvable host name, as a plain OSError.
        except (pika.exceptions.AMQPConnectionError, OSError) as e:
            logger.warning(f"RabbitMQ not reachable yet at startup: {e}. Retrying in {settings.Q_CONNECT_RETRY_DELAY_SECONDS}s...")
            shutdown_event.wait(timeout=settings.Q_CONNECT_RETRY_DELAY_SECONDS)

    logger.info("Shutdown requested while still connecting to RabbitMQ.")
    return False

def close_rabbitmq_connection() -> None:
    """
    Closes both the publish and consume RabbitMQ connections and channels if they exist.

    Args:
        None

    Returns:
        None
    """
    global _connection_publish, _channel_publish, _connection_consume, _channel_consume

    with _lock_publish:
        if _channel_publish and _channel_publish.is_open:
            try:
                _channel_publish.close()
                logger.info("RabbitMQ publish channel has been closed.")
            except Exception as e:
                logger.warning(f"RabbitMQ publish channel could not be closed cleanly: {e}")

        if _connection_publish and _connection_publish.is_open:
            try:
                _connection_publish.close()
                logger.info("RabbitMQ publish connection has been closed.")
            except Exception as e:
                logger.warning(f"RabbitMQ publish connection could not be closed cleanly: {e}")

    with _lock_consume:
        if _channel_consume and _channel_consume.is_open:
            try:
                _channel_consume.close()
                logger.info("RabbitMQ consume channel has been closed.")
            except Exception as e:
                logger.warning(f"RabbitMQ consume channel could not be closed cleanly: {e}")

        if _connection_consume and _connection_consume.is_open:
            try:
                _connection_consume.close()
                logger.info("RabbitMQ consume connection has been closed.")
            except Exception as e:
                logger.warning(f"RabbitMQ consume connection could not be closed cleanly: {e}")

def _get_rabbitmq_publish_channel() -> pika.adapters.blocking_connection.BlockingChannel:
    """
    Retrieves an opened channel for publishing messages to RabbitMQ, initialising it if needed.

    Args:
        None

    Returns:
        pika.adapters.blocking_connection.BlockingChannel

    Raises:
        pika.exceptions.AMQPConnectionError:
            If the connection needs to be (re)initialised and cannot be established.
    """
    global _connection_publish, _channel_publish

    with _lock_publish:
        if _connection_publish is None or _connection_publish.is_closed:
            _initialise_rabbitmq_publish_connection()

        return _channel_publish

def _get_rabbitmq_consume_channel() -> pika.adapters.blocking_connection.BlockingChannel:
    """
    Retrieves an opened channel for consuming messages from RabbitMQ, initialising it if needed.

    Args:
        None

    Returns:
        pika.adapters.blocking_connection.BlockingChannel

    Raises:
        pika.exceptions.AMQPConnectionError:
            If the connection needs to be (re)initialised and cannot be established.
    """
    global _connection_consume, _channel_consume

    with _lock_consume:
        if _connection_consume is None or _connection_consume.is_closed:
            _initialise_rabbitmq_consume_connection()
        elif _channel_consume.is_closed:
            _channel_consume = _connection_consume.channel()
            logger.info("RabbitMQ consume channel reopened")

        return _channel_consume

def queue_push_task(payload: dict) -> bool:
    """
    Push a task into a RabbitMQ queue, retrying on connection failure up to Q_PUSH_MAX_ATTEMPTS times.

    Args:
        payload (dict)

    Returns:
        bool:
            True if published successfully; otherwise False once attempts are exhausted.

    Notes:
        - UnroutableError is not retried (misconfigured queue/binding). Connection-level failures are.
        - The entire retry loop runs under _lock_publish - only one thread at a time ever calls queue_declare()/basic_publish() on the shared _channel_publish, consistent with pika's requirement that a BlockingChannel not be used concurrently across threads. Closes CCR-021 (CODE_NON_COMPLIANCE.md).
          Accepted cost: concurrent callers now fully serialise - a caller can wait up to another in-flight call's full Q_PUSH_MAX_ATTEMPTS x Q_PUSH_RETRY_DELAY (~30s) budget before its own first attempt even starts, if RabbitMQ is unreachable. Not a new cost this introduces so much as a redistribution of an existing one: any individual call already took up to that long in that scenario - the lock only decides whether concurrent callers wait for each other safely in turn, or overlap unsafely (the prior bug).
    """
    with _lock_publish:
        for attempt in range(1, settings.Q_PUSH_MAX_ATTEMPTS + 1):
            try:
                channel = _get_rabbitmq_publish_channel()
                channel.queue_declare(queue=settings.Q_CHANNEL_OUT, durable=True)
                channel.basic_publish(
                    exchange="",
                    routing_key=settings.Q_CHANNEL_OUT,
                    body=json.dumps(payload),
                    properties=pika.BasicProperties(
                        delivery_mode=pika.DeliveryMode.Persistent
                    )
                )
                logger.info(f"Pushed task to RabbitMQ queue={settings.Q_CHANNEL_OUT} (task_id={payload.get('task_id')}).")
                return True
            except pika.exceptions.UnroutableError:
                logger.error("RabbitMQ rejected task as unroutable. Not retrying.")
                return False
            except (
                pika.exceptions.AMQPConnectionError,
                pika.exceptions.StreamLostError,
                pika.exceptions.ChannelWrongStateError,
                pika.exceptions.ChannelClosed,
            ):
                logger.warning(f"RabbitMQ push attempt {attempt}/{settings.Q_PUSH_MAX_ATTEMPTS} failed.")
                if attempt < settings.Q_PUSH_MAX_ATTEMPTS:
                    time.sleep(settings.Q_PUSH_RETRY_DELAY)

        logger.error(f"Failed to push task to RabbitMQ after {settings.Q_PUSH_MAX_ATTEMPTS} attempts.")
        return False

def _process_when_connected(ch: pika.adapters.blocking_connection.BlockingChannel, payload: str) -> bool:
    """
    Processes a message, waiting for as long as PostgreSQL cannot be reached.

    Args:
        ch (pika.adapters.blocking_connection.BlockingChannel):
            Channel the message was delivered on.

        payload (str):
            Raw JSON-encoded message body.

    Returns:
        bool:
            True once processed; False if the consumer is stopping or the channel has closed first.

    Notes:
        - Later messages wait behind this one, so they are still processed in order.
        - A message that returns False must not be acked or nacked, so that RabbitMQ delivers it again.
        - Any other exception propagates to the caller.
    """
    while _consumer_running and ch.is_open:
        try:
            process_message(payload)
            return True
        except OperationalError as e:
            logger.warning(f"PostgreSQL not reachable while processing a RabbitMQ message: {str(e).strip()}. Keeping the message and retrying in {settings.DB_CONNECT_RETRY_DELAY_SECONDS}s...")
            # Unlike time.sleep(), this keeps the RabbitMQ connection alive.
            ch.connection.sleep(settings.DB_CONNECT_RETRY_DELAY_SECONDS)
    return False

def queue_consume_task():
    """
    Consumes messages from RabbitMQ in a loop, reconnecting automatically on connection failures.

    Runs until _consumer_running is cleared (see stop_queue_consumer()).

    Args:
        None

    Returns:
        None

    Notes:
        - An undecodable message body is dropped (not requeued) - retrying cannot fix it.
        - A message is kept while PostgreSQL cannot be reached, without counting as a failed attempt - see _process_when_connected().
        - Other processing failures are requeued and retried up to Q_CONSUME_MAX_ATTEMPTS times (tracked per body in _message_attempts), then dropped.
    """
    global _consumer_running
    while True:
        with _lock_consume:
            running = _consumer_running
        if not running:
            break
        else:
            try:
                channel = _get_rabbitmq_consume_channel()
                channel.queue_declare(queue=settings.Q_CHANNEL_IN, durable=True)

                def callback(ch, method, properties, body):
                    try:
                        payload = body.decode()
                    except UnicodeDecodeError:
                        logger.error("Received RabbitMQ message with an undecodable body. Dropping (not requeued).")
                        ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
                        return

                    try:
                        if _process_when_connected(ch, payload):
                            ch.basic_ack(delivery_tag=method.delivery_tag)
                            _message_attempts.pop(body, None)
                        else:
                            logger.info("RabbitMQ message left unacknowledged. It will be delivered again.")
                    except Exception:
                        attempts = _message_attempts.get(body, 0) + 1
                        _message_attempts[body] = attempts

                        if attempts >= settings.Q_CONSUME_MAX_ATTEMPTS:
                            logger.exception(f"Giving up on message after {attempts} attempts. Dropping (not requeued).")
                            _message_attempts.pop(body, None)
                            ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
                        else:
                            logger.exception(f"Failed to process incoming RabbitMQ message (attempt {attempts}/{settings.Q_CONSUME_MAX_ATTEMPTS}). Requeuing...")
                            ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)

                channel.basic_consume(
                    queue=settings.Q_CHANNEL_IN,
                    on_message_callback=callback,
                    auto_ack=False
                )
                logger.info("RabbitMQ consumer started")
                channel.start_consuming()
            except (
                pika.exceptions.AMQPConnectionError,
                pika.exceptions.StreamLostError,
                pika.exceptions.ChannelWrongStateError,
            ):
                logger.warning("RabbitMQ consumer disconnected. Reconnecting...")
                time.sleep(settings.Q_CONSUME_RETRY_DELAY)
            except Exception:
                logger.exception("Unexpected RabbitMQ consumer error detected.")
                time.sleep(settings.Q_CONSUME_RETRY_DELAY)

def start_queue_consumer():
    """
    Start the background queue consumer thread if it is not already running.

    Args:
        None

    Returns:
        None
    """

    global _consumer_thread
    global _consumer_running
    with _lock_consume:
        if _consumer_running:
            return
        else:
            _consumer_running = True
            _consumer_thread = threading.Thread(
                target=queue_consume_task,
                daemon=True
            )
            _consumer_thread.start()

def is_consumer_alive() -> bool:
    """
    Checks whether the background queue consumer thread is running.

    Args:
        None

    Returns:
        bool:
            True if the consumer thread is alive; otherwise False.
    """
    return _consumer_thread is not None and _consumer_thread.is_alive()

def stop_queue_consumer() -> bool:
    """
    Stops the background queue consumer and waits for it to finish its current message.

    Args:
        None

    Returns:
        bool:
            True if the consumer has stopped; False if it is still running after Q_CONSUMER_STOP_TIMEOUT.

    Notes:
        - Connections should only be closed after this returns, since the consumer may still be using them.
    """
    global _consumer_running
    with _lock_consume:
        _consumer_running = False
        if _connection_consume and _connection_consume.is_open and _channel_consume:
            try:
                _connection_consume.add_callback_threadsafe(_channel_consume.stop_consuming)
            except Exception:
                logger.exception("Failed to schedule RabbitMQ consumer stop.")

    # Waits outside the lock, because the consumer may need it to finish.
    if _consumer_thread is not None:
        _consumer_thread.join(timeout=settings.Q_CONSUMER_STOP_TIMEOUT)

    if is_consumer_alive():
        logger.warning(f"RabbitMQ consumer thread did not stop within {settings.Q_CONSUMER_STOP_TIMEOUT}s.")
        return False
    else:
        logger.info("RabbitMQ consumer thread stopped cleanly.")
        return True

# =============================================================================
