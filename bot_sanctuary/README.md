# Bot Sanctuary

Bot Sanctuary is the successor to `bot_orchestrator`'s routing role, merged with the AI agent pipeline itself - one consolidated Python application rather than a separate orchestrator container plus per-agent containers. It owns RabbitMQ consumption from `telegram_gateway`, per-session threading, the multi-agent "Call" pipeline, tool access, and error/alert routing. All application code runs inside a Docker container - there is no standalone execution path.

**Status:** RabbitMQ connectivity, SMTP alerting, and per-session message routing/coalescing are implemented. A minimal agent Call pipeline is now wired end-to-end (each `SessionWorker`'s coalesced turn is handed to the Chat Call, and its reply/error published back to `telegram_gateway` via `utils_agents/agent_tools.py`) - but it is Chat-only, with no handoff between Calls and no LLM-decided tool-calling yet. See `CODE_TODO.md` for current status and design.

## Infrastructure

Python application root is located at `bot_sanctuary/bot_sanctuary_application`.

- Python 3.12 (`python:3.12.4-slim` base image), run as a Docker container on the project's isolated bridge network.
- Depends on RabbitMQ for internal messaging.
- Four LLM providers are wired, each with its own credential pair: `claude` (Claude Agent SDK), `codex`/`deepseek`/`qwen` (direct REST call to each provider's own OpenAI-compatible endpoint). More than one can be configured at once. `claude` supports OAuth login via its own CLI, installed natively in the image; `codex`/`deepseek`/`qwen` are API-key-only - Codex's own OAuth path is not developed, see `CODE_TODO.md`.
- Optionally depends on an SMTP relay for `gateway_alert` alerting - inert until configured.
- Depends on PostgreSQL for a durable, once-per-day throttle on `gateway_alert` notifications, and for tracking unfinished tasks. It must be reachable at startup, but an outage while running does not stop replies.

### Project Structure

- `main.py` - application entry point; configures logging, registers shutdown signal handlers, and drives startup/shutdown.
- `config.py` - centralised, environment-driven application configuration.
- `utilities/initialise.py` - startup/shutdown orchestration.
- `utilities/logging_setup.py` - console and rotating file logging configuration.
- `utilities/utilities.py` - shared, dependency-free helpers.
- `utilities/utils_agents/` - `agent_interface.py::query_llm(llm_type, prompt)` dispatches to an explicitly-named provider, plus one `<provider>_interface.py` per provider.
- `utilities/utils_calls/` - the multi-agent "Call" model (Chat/Architect/Coder/Review/Documentation) and its handoff router.
- `utilities/utils_queue/` - RabbitMQ connection lifecycle and inbound message dispatch.
- `utilities/utils_smtp/` - SMTP send/test capability for alerting.
- `utilities/utils_postgres/` - PostgreSQL connection pool lifecycle, table creation, and the queue for a full pool. `active_task.py` holds the unfinished task records and `alert_throttle.py` the `gateway_alert` notification throttle. Always use `request_postgres_connection()` in a `with` block.
- `utilities/utils_session/` - the per-session worker registry (`SessionWorker`).
- `libraries/` - per-provider, per-Call persona files.
- `data/logs/` - runtime log output.

### Application Lifecycle

#### Startup

1. Ensure `DATA_DIR`/`SESSION_DIR` exist and configure logging.
2. Register `SIGINT`/`SIGTERM` handlers.
3. `initialise_application()` starts every LLM provider's own always-on service, if it has one (today, only Claude's `claude_session_service.py`, and only if Claude is configured for OAuth access - see `utils_agents/agent_interface.py::initialise_llm_services()`), runs a startup LLM credential smoke test, opens the PostgreSQL connection pool and then the RabbitMQ consume connection (each retrying indefinitely until reachable), creates any missing PostgreSQL table, publishes an unconditional `bot_started` event (`{"type": "bot_started"}`, no other fields - fired on every startup regardless of cause, crash or routine redeploy alike, so `telegram_gateway` can resolve any session_reset it's still holding for this application), re-runs the tasks a prior run left unfinished (see "Task tracking" below), starts the optional daily timed session reset schedule (`SESSION_RESET_TIME`, if configured - see "Session Reset" under Environment Variables below) and the optional daily session summary schedule (`SESSION_SUMMARY_TIME`), then starts the background consumer thread.
4. The main thread blocks until a shutdown signal is received.

If PostgreSQL or RabbitMQ is lost after the first connection but before startup finishes, the step that failed is retried without a limit, and completed steps are not repeated.

An unexpected error during startup is logged as critical with its traceback, then the application shuts down cleanly instead of crashing. It exits with code 0, and Docker Compose restarts it (`unless-stopped`).

#### Runtime

The RabbitMQ consumer loop consumes from `Q_CHANNEL_IN` and routes each message by its effective type:

- `gateway_alert` - logged critically, counted in PostgreSQL, and notified by email (throttled).
- `gateway_recover` - logged, clears the `gateway_alert` throttle.
- `session_cleared` - signals the corresponding `SessionWorker` to finish any in-flight turn and retire (removing itself from the registry, clearing its on-disk directory, and terminating any live LLM session anchored to it), or clears directly if no worker is currently active.
- `session_clear_request` - the admin-triggered request for a global session reset, accepted or rejected depending on whether a reset sweep is already in progress - see "Global Session Reset" below.
- Everything else (a task, `poll_timed_out`, `delivery_failed`) - routed to `get_or_create_session_worker(session_id)`.

A message is acked once successfully registered with its `SessionWorker`, not once actually processed. A failed registration (full inbox) is nacked and requeued.

Each `SessionWorker` is a long-lived, per-`session_id` thread with its own inbox and its own RabbitMQ publish connection. It coalesces whatever is already queued into one combined turn rather than firing one turn per message, closing out every task_id in a batch except the last immediately. The last task_id's combined text is then run through `utils_calls/turn_handler.py::run_turn()` (Chat Call only, no handoff yet) and the outcome published via `utils_agents/agent_tools.py::execute_tool()` - a reply as `text` followed by `completed`, a pipeline failure as `error`, and a reply that itself fails validation/publish falling back to `error` too, so a task_id is never left silently open.

Task tracking: every accepted `task_id` is durably recorded in PostgreSQL with its message before it enters the worker's inbox (media URLs are left out, since they embed the bot token), and cleared as soon as its reply or error is published. A poll or a reply with buttons is cleared too, although its task stays open on `telegram_gateway`'s side - the user's answer records it again. At startup, before the consumer starts, every task still recorded is re-run once, with a session's tasks combined into one turn. A task that was already re-run, is older than `TASK_RERUN_MAX_AGE_SECONDS`, or has no saved message is closed with an `error` asking the user to send it again. A message RabbitMQ redelivers because it was recorded but never acknowledged is skipped.

#### Global Session Reset

Every session this application holds can be cleared in one of two ways: a whitelisted admin's `"${BOT_NAME} refresh yourself"` command in Telegram, relayed here as `session_clear_request`, or this application's own optional daily schedule (`SESSION_RESET_TIME`). Both share the same sweep, decided purely by whether an earlier sweep is still in progress - a `session_clear_request` arriving while one is running is rejected with an `error` reply so the requesting admin knows why nothing happened, while a conflicting scheduled trigger has no requester to notify and is simply skipped until its next daily occurrence.

On acceptance, `session_reset` is published to `telegram_gateway` immediately - before any session is actually cleared - so the reset takes effect on that side without waiting for every session here to finish its own graceful shutdown first. Every currently active `SessionWorker` is then signalled to retire: finish whatever is already queued, then permanently remove itself from the session registry and clear its on-disk directory. A further reset request is only accepted again once every signalled session has finished retiring.

Crash recovery for this feature relies on the unconditional `bot_started` broadcast rather than resuming an interrupted sweep - an in-progress sweep is purely in-memory state and is simply lost if the process restarts mid-sweep, with `telegram_gateway`'s own pending-reset ceiling acting as the eventual fallback.

#### Daily Session Summary

At `SESSION_SUMMARY_TIME` each day, a summary is queued in every active `SessionWorker`'s own inbox. It runs in order: messages already waiting are answered first, and messages that arrive while it runs are answered afterwards, from the summarised chat. `telegram_gateway` and the user are not told, and no session is cleared.

A session is skipped if no turn has run since its last summary, if its size is below `SESSION_SUMMARY_MIN_TOKENS` or unavailable, or if it is shutting down or being reset. Only Claude is supported - any other provider is skipped without being called. A summary interrupted by a crash or missed while the application was down is not run again until the next day.

#### Shutdown

On the first `SIGINT`/`SIGTERM`, the signal handler raises `ShutdownRequested` on the main thread, during startup or while it is blocked. The handler takes no lock and logs nothing, so it cannot deadlock. `main()` catches the exception, ignores later signals, logs the one received, then calls `terminate_application()`:

1. Stop the timed session reset and summary schedules, if they were ever started (harmless no-op otherwise).
2. Stop the RabbitMQ consumer, and wait up to `Q_CONSUMER_STOP_TIMEOUT` for it to finish its current message.
3. Signal every active `SessionWorker` to finish its queued work, and wait for each (bounded by `SESSION_SHUTDOWN_TIMEOUT_SECONDS`).
4. Stop every LLM provider's own always-on service, if it was started - deliberately after every `SessionWorker` has finished, since a worker's last turn may still be mid-call against it.
5. Close the RabbitMQ connection.
6. Give current PostgreSQL requests up to `DB_QUEUE_DRAIN_SECONDS` to finish, clears the queue, then closes the connection pool.

## Getting Started

The Bot Sanctuary container is intended to be managed by the project's root `./setup.sh` script, run from the `server-ai-chatbot-setup` root directory, and is not typically invoked directly. A helper script, `setup.sh`, is also available for standalone `bot_sanctuary` development.

### First-Time Setup

Run the helper script and select option 1 to build and run the project:

```bash
./setup.sh
```

### Running the Project

Once built, use the same helper script for day-to-day container management:

```bash
./setup.sh
```

#### LLM Provider CLI Login

`claude` persists its login session to `bot_directory/claude` (bind-mounted, so a login survives a container recreation). `codex`/`deepseek`/`qwen` are API-key-only and need no login.

```bash
docker exec -it <container_name> claude setup-token
```

Copy the resulting Claude token into `config.ini`'s `CHATBOT_LLM_CLAUDE_TOKEN` and restart the container.

#### Testing SMTP Configuration

Once `SMTP_ENABLE_MAILER=true` and the other `SMTP_*` settings are configured, verify the configuration end-to-end:

```bash
docker exec <container_name> python -m bot_sanctuary_application.utilities.utils_smtp.smtp_handler
docker exec <container_name> python -m bot_sanctuary_application.utilities.utils_smtp.smtp_handler someone@example.com
```

Exits `0` on success, `1` on failure - check the container logs either way for details.

## Documentation

### Logging

- Logged to both the console and a rotating file at `bot_sanctuary_application/data/logs/bot_sanctuary.log`, rotated daily (or on reaching `LOG_MAX_SIZE_MB`), retained for `LOG_RETENTION_DAYS` days.
- Format: `%(asctime)s | %(levelname)s | %(name)s | %(message)s`.
- Verbosity is controlled by `LOG_LEVEL`.

| Level | Purpose |
|---------|---------|
| DEBUG | Detailed diagnostic information. |
| INFO | Normal application events. |
| WARNING | A recoverable issue, e.g. RabbitMQ not yet reachable at startup. |
| ERROR | A single operation failed and was dropped. |
| CRITICAL | A systemic failure requiring attention, e.g. a `gateway_alert` received. |

### Design Decisions

- Startup PostgreSQL and RabbitMQ connections retry indefinitely rather than crash-exiting, since the container may start before either is ready. A shutdown request ends the wait.
- Each `SessionWorker` owns its own RabbitMQ publish connection rather than sharing one, since a pika connection/channel is not thread-safe.
- SMTP credentials are never logged in full, only whether a value is set.
- PostgreSQL's database and login are shared with `telegram_gateway`, but each application creates and uses only its own tables (`sanctuary_*` here).
- The `gateway_alert` throttle fails open on a PostgreSQL outage, favouring alert availability over perfect throttling.
- A failed PostgreSQL call is retried, then logged and never raised, so an outage does not interrupt a reply.
- `SessionWorker` has three stop paths: `stop()` abandons queued work immediately (currently unused, kept as a documented primitive), `shutdown()` drains it fully with no further action (used at application shutdown), and `retire()` drains it fully - including anything already in progress - and then permanently removes the session, clears its on-disk directory, and terminates any live LLM session anchored to it (used both by a global session reset and by a per-chat `session_cleared` confirmation).
- On-disk session directories are kept across a `bot_sanctuary` restart, so each chat continues where it stopped. They are cleared only by a session reset.
- A session's on-disk directory is laid out `SESSION_DIR/<session_id>/<call_type>/<llm_type>` (e.g. `.../chat/claude`) - a stable root per `session_id`, with one leaf subdirectory per Call/LLM-provider combination actually used for it, rather than a single directory per session. This is what lets two different Calls (or the same LLM reused by two different Calls) each keep their own isolated Claude working-directory/session anchor for the same `session_id`, once handoff between Calls is wired (see `CODE_TODO.md`).
- A global session reset's accept/reject decision is a single in-memory flag - whether an earlier sweep is still draining - not a comparison against the requesting admin or request identity; any request arriving while one is in progress is rejected the same way regardless of who or what triggered it.
- All wall-clock timing - log timestamps, `SESSION_RESET_TIME` scheduling, throttle timestamps - is anchored to one configurable timezone (`TZ`) via a single shared time-retrieval helper, rather than each module reading the container's own local time independently.
- Claude's own credential (OAuth token or API key) is bridged into the SDK's expected environment variable exactly once, at startup, rather than resolved on every call.
- Claude's own session continuity uses an explicit `resume=<session_id>` marker captured from each call's own result, since `continue_conversation=True` was found empirically unreliable across separate SDK calls. This applies to both OAuth and API key access. A new persistent client resumes from the marker, or starts a fresh conversation if it cannot, so `~/.claude` must be writable.
- `claude_session_service.py` maintains one persistent Claude client per generation directory, never pooled or shared across sessions, which is what guarantees prompt-cache isolation between different sessions.
- A Claude library file change is detected by re-parsing it fresh on every turn and comparing it against the client's own stored persona, reconnecting only on an actual change.

### Limitations

- The agent Call pipeline is Chat-only for now - no handoff between Calls, no whitelist/access-tier enforcement, and no LLM-decided tool-calling (a reply is always sent as plain "text", never chosen by the LLM itself from `utils_agents/agent_tools.py`'s tool set) - see `CODE_TODO.md`.
- `gateway_alert` notification is dispatched synchronously on the RabbitMQ consumer thread.
- If the application crashes while answering a coalesced batch, only the last message is re-run. The earlier ones are lost without a notice, because their records are removed when the turn starts - see `CODE_TODO.md`.
- A crash between publishing a reply and removing its record causes the task to be answered twice.
- A re-run does not include media, since media URLs are not saved.
- The `gateway_alert` throttle window is a rolling cooldown, not a calendar-day reset.
- `qwen_interface.py`'s endpoint/model are unconfirmed assumptions, not verified against a real account.
- `codex_interface.py`'s accepted `reasoning_effort` values per model, and its previous_response_id-rejection detection, are unconfirmed against a real account.
- A failed `session_reset`/rejection publish during a global session reset has no retry or backstop - the requesting admin's task may be left open on `telegram_gateway`'s side.
- A session receiving a continuous, gapless stream of messages can delay its own retirement indefinitely during a global session reset, blocking every later reset request until it finishes.
- A call against Claude's persistent session platform that exceeds `AGENT_QUERY_TIMEOUT_SECONDS` is only best-effort cancelled - the abandoned call may continue running in the background, though the next call for that same session always builds a fresh client rather than queuing behind it.

### Environment Variables

#### Application / Logging

| Variable | Purpose |
|---------|---------|
| LOG_LEVEL | Root logger verbosity. |
| LOG_MAX_SIZE_MB | File size that triggers a log rotation, alongside the daily rotation. |
| LOG_RETENTION_DAYS | Number of rotated log files kept before deletion. |

#### Timezone

| Variable | Purpose |
|---------|---------|
| TZ | IANA timezone name (e.g. `Asia/Singapore`). Sourced from `config.ini`'s `CHATBOT_TZ`, shared with `telegram_gateway` (both set the container's own `TZ` env var to the same value - see `compose.dev.yml`). Governs this application's own log timestamps and every wall-clock timing decision it makes - `SESSION_RESET_TIME` (below) is interpreted as a wall-clock time in this zone, not the container's raw local time. Defaults to `UTC` if unset or unrecognised - see `config.py::get_env_timezone()`. |

#### LLM Provider

| Variable | Purpose |
|---------|---------|
| LLM_CHAT_TYPE | Provider used by the Chat Call, and the fallback for every other Call's own type below. |
| LLM_ARCHITECT_TYPE / LLM_CODER_TYPE / LLM_REVIEW_TYPE / LLM_DOCUMENTATION_TYPE | Per-Call provider override, falling back to LLM_CHAT_TYPE if unset. |
| LLM_CLAUDE_ACCESS_TYPE / LLM_CLAUDE_TOKEN | Claude's access type (`"OAUTH"` or `"API"`) and credential. |
| LLM_CODEX_ACCESS_TYPE / LLM_CODEX_TOKEN | Codex's access type (`"API"` only - OAuth is not developed) and API key. |
| LLM_DEEPSEEK_ACCESS_TYPE / LLM_DEEPSEEK_TOKEN | DeepSeek's access type (`"API"` only) and API key. |
| LLM_QWEN_ACCESS_TYPE / LLM_QWEN_TOKEN | Qwen's access type (`"API"` only) and API key. |

#### Agent Call Pipeline

| Variable | Purpose |
|---------|---------|
| CALL_MAX_HOPS | Maximum handoff/corrective-retry hops a single turn may consume before it is closed with an error. |
| AGENT_QUERY_TIMEOUT_SECONDS | Maximum seconds to wait for a reply from an always-on, persistent-connection agent session platform (today, only Claude's). |
| AGENT_SHUTDOWN_TIMEOUT_SECONDS | Maximum seconds to wait for such a platform's clients/thread to stop cleanly during shutdown. |

#### Bot Identity

| Variable | Purpose |
|---------|---------|
| TELEGRAM_BOT_NAME | Persona name, shared with `telegram_gateway` - used as the SMTP `From` display name. |

#### Queue Connection

| Variable | Purpose |
|---------|---------|
| Q_HOST / Q_USER / Q_PASSWORD / Q_PORT / Q_VHOST | RabbitMQ connection details. |
| Q_CHANNEL_IN | Queue this application consumes from. |
| Q_CHANNEL_OUT | Queue this application publishes to. |
| Q_PUSH_MAX_ATTEMPTS / Q_PUSH_RETRY_DELAY | Bounded retry/backoff for a publish call. |
| Q_HEARTBEAT / Q_BLOCKED_CONNECTION_TIMEOUT | Pika connection-level timeouts. |
| Q_CONSUME_RETRY_DELAY | Delay before the consumer reconnects after a connection failure. |
| Q_CONSUME_MAX_ATTEMPTS | Retry attempts for a message before it is dropped. |
| Q_CONSUMER_STOP_TIMEOUT | Maximum seconds to wait at shutdown for the consumer to finish its current message (default 10). |
| Q_CONNECT_RETRY_DELAY_SECONDS | Delay between startup connection attempts while RabbitMQ is unreachable. |

#### SMTP / Mailer

| Variable | Purpose |
|---------|---------|
| SMTP_ENABLE_MAILER | `send_mail()` is a no-op until this is `true`. |
| SMTP_FORCE_SSL | Connect via implicit TLS instead of STARTTLS. |
| SMTP_AUTH_TYPE | `"NONE"` skips authentication; any other value authenticates via SMTP_USERNAME/SMTP_PASSWORD. |
| SMTP_SKIP_TLS | No TLS at all - only for a trusted internal relay. |
| SMTP_HOST / SMTP_PORT | SMTP server connection details. |
| SMTP_FROM_EMAIL | Envelope and header sender address. |
| SMTP_TO_EMAIL | Recipient for a `gateway_alert` notification, and the default test recipient. |
| SMTP_USERNAME / SMTP_PASSWORD | SMTP credentials. |

#### gateway_alert Throttle

| Variable | Purpose |
|---------|---------|
| GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS | Minimum time between notification emails, and the length of the window alerts are counted in (default 86400). |

#### Session Routing

| Variable | Purpose |
|---------|---------|
| SESSION_INBOX_MAX_SIZE | Bounds each `SessionWorker`'s own inbox (default 100). |
| SESSION_SHUTDOWN_TIMEOUT_SECONDS | Maximum seconds to wait for each `SessionWorker` to finish on shutdown (default 30, `0` waits indefinitely). |
| TASK_RERUN_MAX_AGE_SECONDS | An unfinished task older than this is not re-run at startup (default 86400, matching `telegram_gateway`'s own task expiry). |

#### Media Attachments

| Variable | Purpose |
|---------|---------|
| MEDIA_MAX_BYTES | Largest single attachment this application will download (default 20971520, Telegram's own bot download limit). Larger files are rejected. |
| MEDIA_DOWNLOAD_TIMEOUT_SECONDS | Time allowed for one download attempt, both per network read and in total (default 60). |
| MEDIA_DOWNLOAD_MAX_ATTEMPTS | Total download attempts including the first (default 3, `1` disables retrying). Only transient failures are retried. |
| MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS | First backoff delay between attempts, doubled for each further retry and capped at 30 seconds (default 2). |
| MEDIA_ALLOWED_HOSTS | Comma-separated hosts media may be downloaded from (default `api.telegram.org`). Must include the host of `telegram_gateway`'s `TELEGRAM_API_BASE_URL` if that is changed. |
| MEDIA_ALLOWED_IMAGE_EXTENSIONS | Comma-separated extensions accepted for an `image_url` download (default `.jpg,.jpeg,.png,.webp,.gif`). Anything else is rejected before it is stored. |
| MEDIA_ALLOWED_VIDEO_EXTENSIONS | Comma-separated extensions accepted for a `video_url` download (default `.mp4,.mov,.m4v,.webm,.mkv`). |
| MEDIA_ALLOWED_FILE_EXTENSIONS | Comma-separated extensions accepted for a `file_url` download (default `.pdf,.txt,.md,.csv,.tsv,.json,.xml,.yaml,.yml,.log,.html,.rtf,.docx,.xlsx,.pptx,.py,.js,.ts,.java,.c,.cpp,.h,.go,.rs,.sql`). A photo or video sent as a document arrives as a file, so its extension must be listed here too. Archives and executables are deliberately not accepted by default. |

#### Session Reset

| Variable | Purpose |
|---------|---------|
| SESSION_RESET_TIME | Optional daily wall-clock time (e.g. `13:00` or `1:00pm`) at which this application fires a global session reset itself, on its own schedule - publishing `session_reset` (`task_id: null`) directly, the same as an accepted `session_clear_request` but with no requesting task to echo back. Empty (default) means no timed reset - `telegram_gateway` has no authority to trigger one on a schedule; only this timer or an admin command (via `session_clear_request`) ever starts one. Accepts a 24-hour value with no am/pm suffix, or a 12-hour value with one; `12:00am` and `12:00pm` are both read as noon - see `config.py::get_env_time()`. Interpreted as a wall-clock time in `TZ` (above), not the container's raw local time. |

#### Session Summary

| Variable | Purpose |
|---------|---------|
| SESSION_SUMMARY_TIME | Optional daily wall-clock time at which every active session is summarised. Sourced from `config.ini`'s `CHATBOT_SESSION_SUMMARY_TIME`. Empty (default) means no timed summary. Accepts the same values as `SESSION_RESET_TIME`, in `TZ`. |
| SESSION_SUMMARY_MIN_TOKENS | Smallest session the timed summary will compact, in tokens (default 15000). |

#### Postgres Connection

| Variable | Purpose |
|---------|---------|
| DB_HOST / DB_PORT / DB_DATABASE | PostgreSQL connection target. |
| DB_USER / DB_PASSWORD | PostgreSQL credentials, shared by both applications. |
| DB_POOL_MIN_CONN / DB_POOL_MAX_CONN | Connections kept open, and the most in use at once (default 5 and 20). Further requests wait in a queue. |
| DB_POOL_MAX_RETRY | Stale connections replaced before acquiring one fails (default 5). Keep it at least equal to DB_POOL_MIN_CONN. |
| DB_QUEUE_TIMEOUT_SECONDS | Longest wait in the queue before a request fails (default 30). |
| DB_QUEUE_DRAIN_SECONDS | Time given to current requests at shutdown before the queue is cleared (default 5). |
| DB_CONNECT_TIMEOUT_SECONDS | Limit on one connection attempt. |
| DB_CONNECT_RETRY_DELAY_SECONDS | Delay between startup connection attempts while PostgreSQL is unreachable. |
| DB_QUERY_MAX_ATTEMPTS / DB_QUERY_RETRY_DELAY_SECONDS | Bounded retry applied to each query whose connection fails (default 3 attempts, 1 second apart). |

## Project Architecture

```mermaid
flowchart TD

    Start(["Process start (main.py)"]) --> Setup["Ensure DATA_DIR/SESSION_DIR + setup_logging()"]
    Setup --> Signals["Register SIGINT/SIGTERM -> ShutdownSignal"]
    Signals --> Init["initialise_application()"]

    subgraph INIT["Startup"]
        Init --> LLMServices["initialise_llm_services() - starts each provider's own always-on service, if any (today, Claude's claude_session_service.py, gated on OAuth)"]
        LLMServices --> LLMTest["test_llm_tokens() - smoke test per configured provider"]
        LLMTest --> PG["initialise_postgres_connection() - retries until reachable"]
        PG --> RMQ["initialise_rabbitmq_connection() - retries until reachable"]
        RMQ --> Tables["initialise_database() - creates any missing table"]
        Tables --> BotStarted["_push_bot_started() - publish {type: bot_started}, best-effort"]
        BotStarted --> Rerun["rerun_unfinished_tasks() - re-run each unfinished task once, or ask the user to resend it"]
        Rerun --> Schedule["start_session_reset_schedule() - no-op unless SESSION_RESET_TIME is set"]
        Schedule --> Summary["start_session_summary_schedule() - no-op unless SESSION_SUMMARY_TIME is set"]
        Summary --> Consumer["start_queue_consumer()"]
    end

    Consumer --> Block(["Main thread blocks on shutdown_event.wait()"])
    Consumer -.-> QLoop

    subgraph QLoop["RabbitMQ consumer loop (per message)"]
        Q1["basic_consume Q_CHANNEL_IN"] --> Q2["process_message() determines effective type"]
        Q2 --> Q3{"type"}
        Q3 -- gateway_alert --> GA["_handle_gateway_alert()"]
        Q3 -- gateway_recover --> GR["_handle_gateway_recover()"]
        Q3 -- session_cleared --> SC["retire() SessionWorker (or clear directly if none active)"]
        Q3 -- session_clear_request --> CR["handle_session_clear_request()"]
        Q3 -- "task / poll_timed_out / delivery_failed" --> SR["get_or_create_session_worker().submit()"]
        GA --> Q4["ack / nack + requeue up to Q_CONSUME_MAX_ATTEMPTS"]
        GR --> Q4
        SC --> Q4
        CR --> Q4
        SR --> Q4
        Q4 --> Q1
    end

    GA -.-> GA1
    GR -.-> GR1
    SR -.-> SW1
    CR -.-> RS1

    subgraph GAFlow["_handle_gateway_alert()"]
        GA1["record occurrence in PostgreSQL"] --> GA2{"should notify? (PostgreSQL cooldown, fails open)"}
        GA2 -- no --> GA3["log INFO - suppressed"]
        GA2 -- yes --> GA4["send_mail()"]
        GA4 -- sent --> GA5["mark notified"]
        GA4 -- failed --> GA6["log ERROR - retries next occurrence"]
    end

    subgraph GRFlow["_handle_gateway_recover()"]
        GR1["log INFO"] --> GR2["reset gateway_alert throttle"]
    end

    subgraph SWFlow["SessionWorker"]
        SW1["submit(): mark_task_active() + queue message"] --> SW2["_run(): block for one message, drain the rest"]
        SW2 --> SW3{"batch size > 1?"}
        SW3 -- yes --> SW4["close every task_id except the last"]
        SW3 -- no --> SW5
        SW4 -.-> SW5["combine text, run call_dispatch_handler.dispatch_call() (Chat Call only)"]
        SW5 --> SW6["execute_tool(): publish text+completed, or error, via agent_tools.py"]
    end

    subgraph ResetFlow["Global session reset sweep (session_clear_request or SESSION_RESET_TIME)"]
        RS1{"sweep already in progress?"} -- yes --> RS2["reject: publish error (session_clear_request) / skip (timed)"]
        RS1 -- no --> RS3["snapshot every active SessionWorker, mark pending"]
        RS3 --> RS4["publish session_reset immediately"]
        RS4 --> RS5["signal retire() on every snapshotted SessionWorker, concurrently"]
        RS5 --> RS6["each worker drains its queue, removes itself, reports retirement"]
        RS6 --> RS1
    end

    Schedule -.->|daily at SESSION_RESET_TIME| RS1

    Block -- "SIGINT/SIGTERM -> ShutdownRequested" --> Term["terminate_application()"]
    Term --> S0["stop_session_reset_schedule() / stop_session_summary_schedule() - harmless no-op if never started"]
    S0 --> S1["stop_queue_consumer()"]
    S1 --> S1b["shutdown_all_session_workers()"]
    S1b --> S1c["terminate_llm_services() - stops each provider's own always-on service, if started"]
    S1c --> S2["close_rabbitmq_connection()"]
    S2 --> S3["close_postgres_connection()"]
    S3 --> Exit(["Process exit"])

    RMQ -.->|depends on| RabbitMQ[("RabbitMQ")]
    LLMTest -.->|depends on| Claude[("LLM providers")]
    LLMServices -.->|depends on| Claude
    GA4 -.->|depends on, optional| SMTP[("SMTP relay")]
    PG -.->|depends on| Postgres[("PostgreSQL")]
    GA1 -.->|fails open| Postgres
```
