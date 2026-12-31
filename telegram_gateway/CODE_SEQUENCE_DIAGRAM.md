# Telegram Gateway — Code Sequence Diagrams

Sequence diagrams for every use case scenario identified in the Telegram Gateway application. Grouped and numbered to mirror the consolidated use case list.

## Table of Contents

1. [Application Lifecycle](#1-application-lifecycle)
2. [Inbound Message Reception (Long Polling)](#2-inbound-message-reception-long-polling)
3. [Plain Text Message Handling](#3-plain-text-message-handling)
4. [Media & Draft Handling](#4-media--draft-handling)
5. [Callback Query (Inline Button) Handling](#5-callback-query-inline-button-handling)
6. [Outbound Message Dispatch (from RabbitMQ)](#6-outbound-message-dispatch-from-rabbitmq)
7. [Poll Answer Collection](#7-poll-answer-collection)
8. [Session Reset Flow](#8-session-reset-flow)
9. [Typing Indicator](#9-typing-indicator)
10. [Error Handling / Delivery Failure Tiers](#10-error-handling--delivery-failure-tiers) (incl. §10.6 Tier 2 state restore, CCR-019 fix)
11. [Connection & Infrastructure Resilience](#11-connection--infrastructure-resilience)
12. [Security / Data Hygiene](#12-security--data-hygiene)

---

## 1. Application Lifecycle

### 1.1 – 1.3 Cold start (incl. crash recovery sweeps)

```mermaid
sequenceDiagram
    participant Main as main.py
    participant Log as logging_setup
    participant Init as initialise.py
    participant MQ as RabbitMQ
    participant Postgres as PostgreSQL
    participant ErrorMod as error_handling.py
    participant Draft as image_draft_handler
    participant Poll as poll_response_handler
    participant Session as session_reset_handler
    participant Gateway as gateway_inbound (poll_updates)

    Main->>Main: DATA_DIR.mkdir()
    Main->>Log: setup_logging()
    Main->>Main: register SIGINT/SIGTERM handlers
    Main->>Init: initialise_application()
    Init->>MQ: initialise_rabbitmq_connection() (publish + consume)
    Init->>MQ: start_queue_consumer() (background thread)
    Init->>ErrorMod: load_tier2_alert_state()
    Note over Postgres,ErrorMod: see §10.6 - restores Tier 2's armed/disarmed flag so a restart doesn't orphan a pending gateway_recover
    Init->>Draft: close_orphaned_drafts()
    Note over Draft,Postgres: see §4.9 for detail
    Init->>Poll: close_orphaned_polls()
    Note over Poll,Postgres: see §7.6 for detail
    Init->>Session: resync_pending_resets()
    Note over Session,Postgres: see §8.6 for detail
    Init->>Session: start_pending_reset_ceiling_sweep() (background thread)
    Init->>Session: start_task_reset() (background thread, clears expired tasks, drafts and polls hourly)
    Init->>Gateway: start poll_updates() (background thread)
    Main->>Main: shutdown_event.wait() (blocks main thread)
```

### 1.2 Graceful shutdown (SIGINT/SIGTERM)

```mermaid
sequenceDiagram
    participant OS as OS Signal
    participant Main as main.py
    participant ShutdownEvt as ShutdownSignal
    participant Term as terminate_application()
    participant Gateway as gateway_inbound
    participant Session as session_reset_handler
    participant MQ as RabbitMQ
    participant Postgres as PostgreSQL

    OS->>ShutdownEvt: SIGINT / SIGTERM
    ShutdownEvt->>Main: handle_signal() raises ShutdownRequested (first signal only)
    Main->>Main: ignore later signals, log the one received
    Main->>ShutdownEvt: trig_terminating_signal()
    Main->>Term: terminate_application()
    Term->>Gateway: stop_polling()
    Term->>Session: stop_pending_reset_ceiling_sweep()
    Term->>Session: stop_task_reset()
    Term->>MQ: stop_queue_consumer() (waits up to Q_CONSUMER_STOP_TIMEOUT)
    Term->>MQ: close_rabbitmq_connection()
    Term->>Postgres: close_postgres_connection()
    Note over Gateway,Session: these threads are not joined - they exit on their own next wake-up
```

---

## 2. Inbound Message Reception (Long Polling)

Covers: normal poll cycle, network/timeout failure, per-update retry/give-up, missing chat/user id, unauthorised access (first + repeat), unrecognised update type.

```mermaid
sequenceDiagram
    participant TG as Telegram Bot API
    participant Gateway as poll_updates()
    participant Gatekeeper as gatekeeper.py
    participant Handler as _handle_update()

    loop long-poll cycle (until stop_polling())
        Gateway->>TG: GET /getUpdates (offset, timeout, allowed_updates)
        alt network/timeout error
            TG-->>Gateway: RequestException
            Gateway->>Gateway: log_sanitised_exception(); sleep(5)
        else success
            TG-->>Gateway: 200 OK, [updates]
            loop for each update in result
                alt update missing chat_id or user_id
                    Gateway->>Gateway: log & skip (offset still advances)
                else chat_id not in TELEGRAM_ALLOWED_CHAT_IDS
                    Gateway->>Gatekeeper: track_unauthorised_access(chat_id)
                    alt first access from this chat_id
                        Gatekeeper-->>Gateway: chat_id
                        Gateway->>TG: sendMessage ("family only" + chat_id, HTML)
                    else repeat access
                        Gatekeeper-->>Gateway: None
                        Gateway->>Gateway: debug log only, no reply
                    end
                else authorised update (message / callback_query / poll_answer)
                    Gateway->>Gateway: _summarise_update() for safe logging
                    Gateway->>Handler: _handle_update(chat_id, user_id, update)
                    alt handler raises exception
                        Handler-->>Gateway: Exception
                        Gateway->>Gateway: _update_attempts[update_id] += 1
                        alt attempts < TELEGRAM_UPDATE_MAX_ATTEMPTS
                            Gateway->>Gateway: log, break batch (offset NOT advanced)
                        else attempts exhausted
                            Gateway->>Gateway: give up, log, advance offset anyway
                        end
                    else handled OK
                        Handler-->>Gateway: done
                        Gateway->>Gateway: offset = update_id + 1
                    end
                end
            end
        end
    end
```

---

## 3. Plain Text Message Handling

```mermaid
sequenceDiagram
    participant User
    participant TG as Telegram Bot API
    participant Handler as _handle_update() / _push_task()
    participant Postgres
    participant MQ as RabbitMQ (Q_CHANNEL_OUT)
    participant Typing as typing_indicator

    User->>TG: sends plain text message
    TG-->>Handler: update delivered via getUpdates
    Handler->>Postgres: insert_session(chat_id, user_id)
    alt PostgreSQL unreachable or invalid session_id
        Postgres-->>Handler: error
        Handler->>TG: sendMessage ("missed what you just said, please repeat")
    else session resolved
        Postgres-->>Handler: session_id
        Handler->>Postgres: insert_task(session_id)
        alt task creation fails, or the session is waiting to be reset
            Postgres-->>Handler: error or None
            Handler->>TG: sendMessage ("gathering some thoughts, get back in a while")
        else task created
            Postgres-->>Handler: task_id
            Handler->>MQ: queue_push_task({task_id, session_id, text})
            alt push fails
                MQ-->>Handler: False
                Handler->>Postgres: delete_task(task_id)
                Handler->>TG: sendMessage ("bedridden, will help when better")
            else push succeeds
                MQ-->>Handler: True
                Handler->>Typing: start_typing(task_id, chat_id)
                loop typing indicator
                    Typing->>TG: sendChatAction(typing)
                end
            end
        end
    end
```

---

## 4. Media & Draft Handling

### 4.1 – 4.3 New media received (captioned: task; captionless: draft creation)

```mermaid
sequenceDiagram
    participant User
    participant TG as Telegram Bot API
    participant Gateway as _handle_update()
    participant Postgres
    participant DraftTimer as image_draft_handler

    User->>TG: sends photo / video / document
    TG-->>Gateway: update (media)
    alt caption non-blank (accepted even while a draft is pending)
        alt update is an edited_message
            Gateway->>Gateway: ignored (logged)
        else new message
            Gateway->>TG: POST /getFile (file_id)
            alt getFile fails after retries
                Gateway->>TG: sendMessage ("had trouble receiving, please resend")
            else getFile succeeds
                Gateway->>Gateway: _push_task(chat_id, session_id, caption, <type>_url)
                Note over Gateway,Postgres: no draft created; an already-pending draft is left untouched
            end
        end
    else no caption (or whitespace-only)
    Gateway->>Postgres: get_draft(session_id)
    Note over Gateway,Postgres: Postgres unreachable - the user is asked to repeat the message, nothing is stored
    alt existing draft already pending
        Postgres-->>Gateway: draft
        Gateway->>TG: sendMessage ("still curious about the earlier media")
    else no existing draft
        Postgres-->>Gateway: None
        Gateway->>TG: POST /getFile (file_id)
        alt getFile fails after retries
            TG-->>Gateway: error / timeout
            Gateway->>TG: sendMessage ("had trouble receiving, please resend")
        else getFile succeeds
            TG-->>Gateway: file_path -> public download URL
            Gateway->>Postgres: insert_draft(session_id, media_type, url)
            Gateway->>DraftTimer: start_draft_timer(chat_id, session_id, media_type)
        end
    end
    end
```

### 4.4 Draft finalisation (text arrives while draft pending)

```mermaid
sequenceDiagram
    participant User
    participant TG as Telegram Bot API
    participant Gateway as _handle_update()
    participant Postgres
    participant DraftTimer as image_draft_handler
    participant Push as _push_task()

    User->>TG: sends text (instruction)
    TG-->>Gateway: update (text)
    Gateway->>Postgres: get_draft(session_id)
    Postgres-->>Gateway: draft (media_type, media_url)
    Gateway->>Postgres: delete_draft(session_id)
    Note over Gateway,Postgres: Postgres unreachable for either call - the user is asked to repeat the message, the draft and its timer are kept
    Gateway->>DraftTimer: stop_draft_timer(chat_id)
    Gateway->>Push: _push_task(chat_id, session_id, text, <media_field>=media_url)
    Note over Push: continues exactly as §3 (task mapping -> session -> queue push -> typing)
```

### 4.5 – 4.8 Draft keep-alive cycle (notice / continue button / expiry)

```mermaid
sequenceDiagram
    participant DraftLoop as _draft_loop()
    participant TG as Telegram Bot API
    participant User
    participant Button as button_prompt_handler
    participant Gateway as gateway_inbound
    participant Postgres

    loop each cycle (DRAFT_CYCLE_SECONDS, up to DRAFT_CLOSE_SECONDS total)
        DraftLoop->>DraftLoop: silent wait
        DraftLoop->>TG: sendChatAction(typing) (held for DRAFT_TYPING_LEAD_SECONDS)
        alt final cycle
            DraftLoop->>TG: sendMessage (final notice, no button)
        else non-final cycle
            DraftLoop->>Button: register_bot_button("give me a little while more")
            DraftLoop->>TG: send_message_with_buttons(cycle notice + inline keyboard)
        end
        DraftLoop->>DraftLoop: _wait_full_duration() - wait out this cycle's remaining time (DRAFT_CYCLE_NOTICE_LEAD_SECONDS)
        opt user presses continue at any point during this wait (non-final cycle only)
            loop for every press received before this cycle's wait elapses
                User->>TG: taps "give me a little while more"
                TG-->>Gateway: update (callback_query, data=token)
                Gateway->>Button: validate_bot_callback(token, chat_id)
                Button-->>Gateway: {purpose: draft_continue}
                Gateway->>DraftLoop: continue_draft_timer(chat_id)
                DraftLoop->>TG: sendMessage (acceptance message)
                Note over DraftLoop: acknowledged immediately - does NOT shorten this cycle; the remaining wait still plays out in full before the loop advances
            end
        end
        alt draft finalised elsewhere while this cycle's wait was still running
            DraftLoop->>DraftLoop: stop signal received - exit loop immediately (no close message here - see §4.4)
        else wait elapsed uninterrupted, pressed at least once this cycle (non-final only)
            DraftLoop->>DraftLoop: "extended" - proceed to next scheduled cycle
        else wait elapsed uninterrupted, never pressed this cycle (or this was the final cycle)
            DraftLoop->>DraftLoop: stop timer
            DraftLoop->>TG: sendMessage ("doing other work for now" close message)
            DraftLoop->>Postgres: delete_draft(session_id)
            DraftLoop->>DraftLoop: exit loop
        end
    end
```

### 4.9 Orphaned draft recovery on startup

```mermaid
sequenceDiagram
    participant Init as initialise_application()
    participant DraftMod as image_draft_handler
    participant Postgres
    participant TG as Telegram Bot API

    Init->>DraftMod: close_orphaned_drafts()
    DraftMod->>Postgres: get_all_drafts()
    Postgres-->>DraftMod: [draft, ...] (expired ones left out)
    loop each draft
        DraftMod->>Postgres: delete_draft(session_id)
        DraftMod->>TG: sendMessage (standard close message)
    end
```

### 4.10 Album (media_group_id) handling

```mermaid
sequenceDiagram
    participant User
    participant TG as Telegram Bot API
    participant Gateway as _handle_update()
    participant Postgres

    User->>TG: sends album item (shared media_group_id)
    TG-->>Gateway: update (media, media_group_id set)
    Gateway->>Postgres: get_draft(session_id)
    Postgres-->>Gateway: draft or None
    Gateway->>Gateway: _should_reply_to_album(media_group_id)
    alt first item seen for this media_group_id
        alt existing draft pending
            Gateway->>TG: sendMessage ("still curious about the earlier media")
        else no existing draft
            Gateway->>TG: sendMessage ("send them one at a time, please")
        end
    else already replied for this media_group_id
        Gateway->>Gateway: dedupe - no reply sent
    end
```

---

## 5. Callback Query (Inline Button) Handling

```mermaid
sequenceDiagram
    participant User
    participant TG as Telegram Bot API
    participant Gateway as _handle_update()
    participant Button as button_prompt_handler
    participant DraftTimer as image_draft_handler

    User->>TG: presses an inline button
    TG-->>Gateway: update (callback_query, data=token)
    Gateway->>Button: validate_bot_callback(token, chat_id)
    alt token unknown / expired / already used / forged
        Button-->>Gateway: None
        Gateway->>Gateway: log warning, ignore
    else token registered to a different chat_id
        Button-->>Gateway: None
        Gateway->>Gateway: log warning, ignore
    else valid token, purpose = draft_continue
        Button-->>Gateway: {purpose, payload}
        Gateway->>DraftTimer: continue_draft_timer(chat_id)
        alt no active draft timer for chat_id
            DraftTimer-->>Gateway: False
            Gateway->>Gateway: log warning
        else active timer signalled
            DraftTimer-->>Gateway: True
        end
    else valid token, other purpose
        Button-->>Gateway: {purpose, payload}
        Gateway->>Gateway: log "no handler wired up for this purpose yet"
    end
```

---

## 6. Outbound Message Dispatch (from RabbitMQ)

### 6.1 `text` payload (with optional buttons)

```mermaid
sequenceDiagram
    participant Orchestrator
    participant MQ as RabbitMQ (Q_CHANNEL_IN)
    participant Consumer as queue_consume_task()
    participant Handler as message_handler
    participant Postgres
    participant Button as button_prompt_handler
    participant TG as Telegram Bot API

    Orchestrator->>MQ: publish {type: text, task_id, session_id, text, buttons?}
    MQ-->>Consumer: deliver message
    Consumer->>Handler: process_message(payload)
    Handler->>Handler: stop_typing(task_id)
    Handler->>Postgres: get_chat_by_session(session_id)
    alt session not found
        Postgres-->>Handler: None
        Handler->>Handler: log error & drop
    else session found
        Postgres-->>Handler: chat_id, user_id
        alt buttons provided and valid
            Handler->>Button: register_bot_button() per button spec
            Handler->>Button: send_message_with_buttons(chat_id, text, rows)
        else no buttons / all failed to register
            Handler->>TG: send_message(chat_id, text)
        end
        alt Telegram rejects the send
            TG-->>Handler: {error, status_code, reason}
            Handler->>Handler: push_tier1_delivery_failed()
        end
    end
    Consumer->>MQ: basic_ack
```

### 6.2 `image` / `video` / `file` payload (caption overflow split)

```mermaid
sequenceDiagram
    participant Handler as message_handler (_handle_image/video/file)
    participant TG as Telegram Bot API

    alt caption > TELEGRAM_CAPTION_MAX_LENGTH
        Handler->>TG: sendPhoto/sendVideo/sendDocument(url, caption[:MAX])
        alt primary send succeeds
            TG-->>Handler: True
            Handler->>TG: send_message(chat_id, remainder text)
        else primary send rejected
            TG-->>Handler: {error, status_code, reason}
            Handler->>Handler: push_tier1_delivery_failed()
        end
    else caption within limit
        Handler->>TG: sendPhoto/sendVideo/sendDocument(url, caption)
        alt rejected
            TG-->>Handler: {error, status_code, reason}
            Handler->>Handler: push_tier1_delivery_failed()
        end
    end
```

### 6.3 `album` payload

```mermaid
sequenceDiagram
    participant Handler as message_handler (_handle_album)
    participant TG as Telegram Bot API

    alt items missing / not a list / contains invalid item
        Handler->>Handler: log error & drop
    else more than 10 items
        loop each chunk of up to 10
            Handler->>Handler: _send_album_chunk(chunk)
        end
    else 1-10 items
        Handler->>Handler: _send_album_chunk(items)
    end
    Note over Handler,TG: _send_album_chunk(): 1 item -> sendPhoto/sendVideo; 2-10 -> sendMediaGroup
    alt Telegram rejects the chunk
        TG-->>Handler: {error, status_code, reason}
        Handler->>Handler: push_tier1_delivery_failed(attempted_type="album")
    end
```

### 6.4 `poll` payload

```mermaid
sequenceDiagram
    participant Handler as message_handler (_handle_poll)
    participant TG as Telegram Bot API
    participant Postgres
    participant PollTimer as poll_response_handler

    alt question missing
        Handler->>Handler: log error & drop
    else question present
        Handler->>TG: sendPoll(question, options, is_anonymous=False)
        alt rejected
            TG-->>Handler: {error, status_code, reason}
            Handler->>Handler: push_tier1_delivery_failed(attempted_type="poll")
        else sent successfully
            TG-->>Handler: {poll_id, message_id}
            Handler->>Postgres: insert_poll(poll_id, session_id, task_id, message_id)
            alt poll saved
                Handler->>PollTimer: start_poll_timer(poll_id, chat_id)
            else poll not saved
                Handler->>Handler: log error (not raised, so the poll is not sent twice)
                Handler->>TG: stopPoll(chat_id, message_id)
            end
        end
    end
```

### 6.5 – 6.9 `completed` / `error` / `session_reset` / `bot_started` markers

```mermaid
sequenceDiagram
    participant Orchestrator
    participant MQ as RabbitMQ (Q_CHANNEL_IN)
    participant Handler as message_handler
    participant Postgres
    participant Session as session_reset_handler
    participant TG as Telegram Bot API

    alt type = completed
        Orchestrator->>MQ: {type: completed, task_id, session_id}
        MQ-->>Handler: deliver
        Handler->>Postgres: delete_task(task_id)
        Handler->>Session: resolve_pending_reset_if_ready(chat_id, user_id)
    else type = error, error_type = token_exhausted
        Orchestrator->>MQ: {type: error, task_id, session_id, error_type, message: seconds_left}
        MQ-->>Handler: deliver
        Handler->>TG: sendMessage ("taking a nap" [+ duration if valid])
        Handler->>Postgres: delete_task(task_id)
        Handler->>Session: resolve_pending_reset_if_ready(chat_id, user_id)
    else type = error, other error_type
        Orchestrator->>MQ: {type: error, task_id, session_id, message}
        MQ-->>Handler: deliver
        Handler->>TG: sendMessage (html.escape(message), parse_mode=HTML)
        Handler->>Postgres: delete_task(task_id)
        Handler->>Session: resolve_pending_reset_if_ready(chat_id, user_id)
    else type = session_reset (task_id present or absent)
        Orchestrator->>MQ: {type: session_reset, task_id?}
        MQ-->>Handler: deliver (dispatched ahead of the shared task_id gate)
        Handler->>Session: handle_session_reset_request(task_id)
        Note over Session: full flow in §8
    else type = bot_started
        Orchestrator->>MQ: {type: bot_started}
        MQ-->>Handler: deliver (dispatched ahead of the shared task_id gate - no task_id/chat_id/session_id at all)
        Handler->>Session: resolve_pending_resets_on_bot_started()
        Note over Session: full flow in §8.8
    end
```

### 6.9 – 6.12 Malformed payloads & consumer-level failure handling

```mermaid
sequenceDiagram
    participant MQ as RabbitMQ (Q_CHANNEL_IN)
    participant Consumer as queue_consume_task()
    participant Handler as message_handler

    MQ-->>Consumer: deliver message body
    alt body not UTF-8 decodable
        Consumer->>Consumer: log error, basic_nack(requeue=False) [dropped]
    else decodes OK
        Consumer->>Handler: process_message(payload)
        alt invalid / non-object JSON
            Handler->>Handler: log critical, return (dropped)
            Consumer->>MQ: basic_ack
        else missing task_id
            Handler->>Handler: log critical, return (dropped)
            Consumer->>MQ: basic_ack
        else unknown/expired task_id mapping
            Handler->>Handler: log error, return (dropped)
            Consumer->>MQ: basic_ack
        else unrecognised type
            Handler->>Handler: log error, return (dropped)
            Consumer->>MQ: basic_ack
        else PostgreSQL cannot be reached
            Handler-->>Consumer: OperationalError
            loop until processed (_process_when_connected())
                Consumer->>Consumer: connection.sleep(DB_CONNECT_RETRY_DELAY_SECONDS)
                Consumer->>Handler: process_message(payload)
            end
            Consumer->>MQ: basic_ack
            Note over Consumer,MQ: if the consumer stops or the channel closes first, the message is left unacked and delivered again
        else processing raises any other exception
            Handler-->>Consumer: Exception propagates
            Consumer->>Consumer: _message_attempts[body] += 1
            alt attempts >= Q_CONSUME_MAX_ATTEMPTS
                Consumer->>MQ: basic_nack(requeue=False) [gives up, dropped]
            else attempts < MAX
                Consumer->>MQ: basic_nack(requeue=True) [retried]
            end
        end
    end
```

---

## 7. Poll Answer Collection

### 7.1 – 7.4 Poll lifecycle: timeout, first answer, debounce, settle

```mermaid
sequenceDiagram
    participant PollLoop as _poll_loop()
    participant User
    participant TG as Telegram Bot API
    participant Postgres
    participant MQ as RabbitMQ (Q_CHANNEL_OUT)

    PollLoop->>PollLoop: wait up to POLL_TIMEOUT_SECONDS (AWAITING FIRST ANSWER)
    alt no answer received in time
        PollLoop->>Postgres: get_poll(poll_id)
        PollLoop->>TG: stopPoll(chat_id, message_id)
        PollLoop->>Postgres: delete_poll(poll_id)
        PollLoop->>TG: sendMessage ("didn't hear back in time")
        PollLoop->>MQ: push {type: poll_timed_out, task_id, session_id}
    else user answers before timeout
        User->>TG: selects a poll option
        TG-->>PollLoop: poll_answer update (via handle_poll_answer)
        PollLoop->>Postgres: update_poll_answer(poll_id, option_ids) (renews the expiry)
        PollLoop->>PollLoop: event.set() -> enters DEBOUNCING
        loop debounce window (initial, then subsequent, capped at POLL_GLOBAL_CAP_SECONDS)
            alt answer changes again before deadline
                User->>TG: changes selection
                TG-->>PollLoop: poll_answer update
                PollLoop->>Postgres: update_poll_answer(poll_id, option_ids)
                PollLoop->>PollLoop: reset debounce deadline (subsequent window)
            else debounce settles / global cap reached
                PollLoop->>Postgres: get_poll(poll_id)
                PollLoop->>TG: stopPoll(chat_id, message_id)
                PollLoop->>Postgres: delete_poll(poll_id)
                PollLoop->>MQ: push {task_id, session_id, poll_answer: option_ids}
            end
        end
    end
    Note over PollLoop,Postgres: if Postgres cannot be reached on closing, nothing is pushed and §7.6 closes the poll at the next startup
```

### 7.5 poll_answer for unknown/closed poll

```mermaid
sequenceDiagram
    participant TG as Telegram Bot API
    participant Gateway as _handle_poll_answer()
    participant PollMod as poll_response_handler

    TG-->>Gateway: poll_answer update (poll_id)
    Gateway->>PollMod: handle_poll_answer(poll_id, user_id, option_ids)
    PollMod-->>Gateway: False (no active timer found)
    Gateway->>Gateway: log warning "unknown/already-closed poll_id"
```

### 7.6 Orphaned poll recovery on startup

```mermaid
sequenceDiagram
    participant Init as initialise_application()
    participant PollMod as poll_response_handler
    participant Postgres
    participant TG as Telegram Bot API
    participant MQ as RabbitMQ

    Init->>PollMod: close_orphaned_polls()
    PollMod->>Postgres: get_all_polls()
    Postgres-->>PollMod: [Poll, ...]
    loop each poll
        alt poll already has a timer (sent by this run)
            PollMod->>PollMod: leave open
        else left behind by a previous run
            PollMod->>PollMod: _finalise_poll(poll)
            Note over PollMod,MQ: pushes poll_answer or poll_timed_out, per §7.1-7.4
        end
    end
    Note over Init,PollMod: repeated if Postgres is lost during it
```

### 7.7 Poll force-closed by a session reset

```mermaid
sequenceDiagram
    participant Session as session_reset_handler
    participant PollMod as poll_response_handler
    participant TG as Telegram Bot API
    participant Postgres

    Session->>Postgres: get_session_polls(session_id)
    Postgres-->>Session: [Poll, ...]
    loop each open poll, before the session is deleted
        Session->>PollMod: stop_poll_for_reset(poll_id)
        PollMod->>PollMod: control["stop"] = True; event.set()
        PollMod->>Postgres: get_poll(poll_id)
        alt poll_id already unknown (race with natural closure)
            Postgres-->>PollMod: None
            PollMod->>PollMod: no-op, return quietly
        else poll found
            Postgres-->>PollMod: Poll
            PollMod->>TG: stopPoll(chat_id, message_id)
            PollMod->>Postgres: delete_poll(poll_id)
            Note over PollMod: no answer pushed, no chat message - deliberate clean slate
        end
    end
```

---

## 8. Session Reset Flow

### 8.0 Admin command detected → `session_clear_request` round trip

```mermaid
sequenceDiagram
    participant Admin as Whitelisted chat
    participant TG as Telegram Bot API
    participant Gateway as gateway_inbound (_handle_system_command)
    participant Postgres
    participant MQ as RabbitMQ
    participant Orchestrator

    Admin->>TG: sends "${TELEGRAM_BOT_NAME} refresh yourself"
    TG-->>Gateway: update delivered via getUpdates
    Gateway->>Gateway: chat_id in SESSION_RESET_ALLOWED_CHAT_IDS and text matches command phrase?
    alt not whitelisted, or text doesn't match, or a draft is pending
        Gateway->>Gateway: fall through to _push_task() as an ordinary text message
    else whitelisted admin command, no draft pending
        Gateway->>Postgres: insert_task(session_id)
        alt task creation fails, or the session is waiting to be reset
            Postgres-->>Gateway: error or None
            Gateway->>TG: sendMessage (apology)
        else task created
            Postgres-->>Gateway: task_id
            Gateway->>MQ: push {type: session_clear_request, task_id, session_id}
            alt push fails
                MQ-->>Gateway: False
                Gateway->>Postgres: delete_task(task_id) (rollback)
                Gateway->>TG: sendMessage (apology)
            else push succeeds
                Orchestrator->>Orchestrator: sweep already in progress?
                alt sweep already in progress
                    Orchestrator->>MQ: push {type: error, task_id, session_id} (request ignored, nothing else happens)
                else no sweep in progress
                    Orchestrator->>MQ: push {type: session_reset, task_id} IMMEDIATELY
                    Note over Orchestrator: then begins gracefully finishing/clearing every session it holds, in parallel with §8.1 below
                end
            end
        end
    end
```

### 8.1 – 8.3 Reset request: close triggering task, broad per-chat sweep

```mermaid
sequenceDiagram
    participant Orchestrator
    participant MQ as RabbitMQ (Q_CHANNEL_IN)
    participant Handler as message_handler
    participant Session as session_reset_handler
    participant Postgres
    participant TG as Telegram Bot API

    Orchestrator->>MQ: {type: session_reset, task_id?}
    MQ-->>Handler: deliver
    Handler->>Session: handle_session_reset_request(task_id)
    Note over Session: no whitelist check here - trusted as already authorised (§8.0), or bot-triggered directly
    alt task_id present
        Session->>Postgres: get_chat_id(task_id)
        alt task found
            Postgres-->>Session: chat_id, user_id
            Session->>Postgres: delete_task(task_id) (closes it like a completed/error)
        else task not found (already expired)
            Session->>Session: log error, proceed regardless
        end
    else task_id absent (orchestrator triggered the reset itself)
        Session->>Session: nothing to close, proceed straight to the sweep
    end
    Session->>Postgres: update_session_reset_trigger() (stores the current time)
    Session->>Postgres: update_session_pending_reset(True) (marks every session)
    Session->>Postgres: get_all_pending_reset_sessions()
    Postgres-->>Session: [(chat_id, user_id), ...]
    loop each session, independently
        Session->>Postgres: has_open_tasks(chat_id, user_id)
        alt open task(s) exist
            Postgres-->>Session: True
            Note over Session: stays marked in Postgres, no user-facing notice sent yet
        else no open tasks
            Postgres-->>Session: False
            Session->>Session: _apply_session_reset(chat_id, user_id)
            Session->>Session: stop_draft_timer(chat_id)
            Session->>Postgres: get_session(chat_id, user_id)
            Postgres-->>Session: session_id
            alt session_id existed
                Session->>TG: stopPoll for each open poll of the session (§7.7)
                Session->>MQ: push {type: session_cleared, session_id}
                Session->>Postgres: delete_session(chat_id, user_id) (with its tasks, draft, polls and waiting mark)
                Session->>TG: sendMessage (reset notice)
            else no session existed (§8.7)
                Session->>Session: no-op (nothing to clear/ack/notify)
            end
            Note over Session,Postgres: clear_session_reset_trigger() once no session is waiting
        end
    end
```

### 8.4 Deferred reset resolves naturally

```mermaid
sequenceDiagram
    participant Handler as message_handler (_handle_completed / _handle_error)
    participant Postgres
    participant Session as session_reset_handler
    participant TG as Telegram Bot API
    participant MQ as RabbitMQ

    Handler->>Postgres: delete_task(task_id)
    Handler->>Session: resolve_pending_reset_if_ready(chat_id, user_id)
    Session->>Postgres: get_all_pending_reset_sessions()
    alt this user is not waiting
        Session->>Session: no-op
    else reset pending
        Session->>Postgres: has_open_tasks(chat_id, user_id)
        alt still has open tasks
            Postgres-->>Session: True
            Session->>Session: no-op (keeps waiting)
        else no open tasks left
            Postgres-->>Session: False
            Session->>Session: _apply_session_reset(chat_id, user_id)
            Session->>MQ: push {type: session_cleared}
            Session->>TG: sendMessage (reset notice)
        end
    end
```

### 8.5 Ceiling sweep force-applies an overdue reset

```mermaid
sequenceDiagram
    participant Sweep as _pending_reset_ceiling_loop()
    participant Session as session_reset_handler
    participant Postgres
    participant TG as Telegram Bot API
    participant MQ as RabbitMQ

    loop every PENDING_RESET_SWEEP_INTERVAL_SECONDS
        Sweep->>Session: enforce_pending_reset_ceiling()
        Session->>Postgres: get_all_pending_reset_sessions()
        Postgres-->>Session: [(chat_id, user_id), ...]
        Session->>Postgres: get_session_reset_trigger()
        alt trigger less than PENDING_RESET_MAX_WAIT_SECONDS old
            Session->>Session: skip (still within grace period)
        else trigger null, ahead of the current time, or too old
            loop each waiting session
                Session->>Session: _apply_session_reset(chat_id, user_id) (closes open polls, §7.7)
                Session->>MQ: push {type: session_cleared}
                Session->>TG: sendMessage (reset notice)
                Session->>Session: log warning (force-applied)
            end
        end
    end
```

### 8.6 Startup resync of deferred resets

```mermaid
sequenceDiagram
    participant Init as initialise_application()
    participant Session as session_reset_handler
    participant Postgres
    participant TG as Telegram Bot API
    participant MQ as RabbitMQ

    Init->>Session: resync_pending_resets()
    Session->>Postgres: get_all_pending_reset_sessions()
    Postgres-->>Session: [(chat_id, user_id), ...]
    loop each pending reset
        Session->>Postgres: has_open_tasks(chat_id, user_id)
        alt still open, not yet due to be forced
            Session->>Session: leave marked in Postgres
        else still open, due to be forced (see §8.5)
            Session->>Session: _force_apply_session_reset(chat_id, user_id)
        else no open tasks (resolvable now)
            Session->>Session: _apply_session_reset(chat_id, user_id)
            Session->>MQ: push {type: session_cleared}
            Session->>TG: sendMessage (reset notice)
        end
    end
```

### 8.7 Reset applied where no session ever existed

```mermaid
sequenceDiagram
    participant Session as _apply_session_reset()
    participant Postgres
    participant MQ as RabbitMQ
    participant TG as Telegram Bot API

    Session->>Session: stop_draft_timer(chat_id)
    Session->>Postgres: get_session(chat_id, user_id)
    alt no session existed for the user in the chat
        Postgres-->>Session: None
        Session->>Session: no-op (no ack, no notice)
    else session existed
        Postgres-->>Session: session_id
        Session->>TG: stopPoll for each open poll of the session (§7.7)
        Session->>MQ: push {type: session_cleared, session_id}
        Session->>Postgres: delete_session(chat_id, user_id)
        Session->>TG: sendMessage (reset notice)
    end
```

### 8.8 Orchestrator restart reconciliation (`bot_started`)

```mermaid
sequenceDiagram
    participant Orchestrator
    participant MQ as RabbitMQ (Q_CHANNEL_IN)
    participant Handler as message_handler
    participant Session as session_reset_handler
    participant Postgres
    participant TG as Telegram Bot API

    Orchestrator->>MQ: {type: bot_started} (fired unconditionally on every startup)
    MQ-->>Handler: deliver (dispatched ahead of the shared task_id gate)
    Handler->>Session: resolve_pending_resets_on_bot_started()
    Session->>Postgres: get_all_pending_reset_sessions()
    Postgres-->>Session: [(chat_id, user_id), ...]
    loop each pending reset, unconditionally (no has_open_tasks()/expiry check)
        Session->>Session: _apply_session_reset(chat_id, user_id) (closes open polls, §7.7)
        Session->>MQ: push {type: session_cleared}
        Session->>TG: sendMessage (reset notice)
        Session->>Session: log info (resolved via bot_started)
    end
```

---

## 9. Typing Indicator

```mermaid
sequenceDiagram
    participant Push as _push_task() / message_handler
    participant TypingLoop as _typing_loop()
    participant TG as Telegram Bot API

    Push->>TypingLoop: start_typing(task_id, chat_id)
    loop until stopped or ping cap reached
        TypingLoop->>TG: sendChatAction(typing)
        alt ping cap (randomised) reached
            TypingLoop->>TypingLoop: self-terminate, remove from registry (ghost-task protection)
        else response for task_id arrives
            Push->>TypingLoop: stop_typing(task_id)
            TypingLoop->>TypingLoop: event.set() -> loop exits
        else neither yet
            TypingLoop->>TypingLoop: wait a randomised jittered interval, loop again
        end
    end
    Note over TypingLoop: Draft keep-alive typing uses a distinct key ("draft:<chat_id>") - see §4.5-4.8
```

---

## 10. Error Handling / Delivery Failure Tiers

### 10.1 – 10.4 Tier 2 (systemic) failure classification and alerting

```mermaid
sequenceDiagram
    participant SendFn as gateway_outbound.send_*()
    participant TG as Telegram Bot API
    participant ErrorMod as error_handling.py
    participant Postgres as PostgreSQL
    participant MQ as RabbitMQ

    SendFn->>TG: POST (any Telegram Bot API call)
    alt success
        TG-->>SendFn: 200 OK
        SendFn->>ErrorMod: record_send_success(status_code)
        ErrorMod->>ErrorMod: consecutive_failures = 0; re-arm alert
        alt was disarmed (prior alert active)
            ErrorMod->>Postgres: set_tier2_alert_armed(True)
            ErrorMod->>MQ: push {type: gateway_recover, tier: 2, reason: "recovered", status_code}
        else was already armed (no prior alert)
            ErrorMod->>ErrorMod: no-op (ordinary success, nothing to report)
        end
    else 401 Unauthorized / 404 Not Found
        TG-->>SendFn: 401 / 404
        SendFn->>ErrorMod: record_send_failure("unauthorized"/"not_found", status_code)
        alt alert currently armed
            ErrorMod->>ErrorMod: disarm alert
            ErrorMod->>Postgres: set_tier2_alert_armed(False)
            ErrorMod->>MQ: push {type: gateway_alert, tier: 2} (fires immediately)
        else already disarmed (prior incident still active)
            ErrorMod->>ErrorMod: no-op
        end
    else connection/timeout exhausted after retries
        TG-->>SendFn: ConnectionError / Timeout (all attempts failed)
        SendFn->>ErrorMod: record_send_failure("unreachable")
        ErrorMod->>ErrorMod: consecutive_failures += 1
        alt consecutive_failures >= GATEWAY_ALERT_FAILURE_THRESHOLD and armed
            ErrorMod->>ErrorMod: disarm alert
            ErrorMod->>Postgres: set_tier2_alert_armed(False)
            ErrorMod->>MQ: push {type: gateway_alert, tier: 2}
        else below threshold or already disarmed
            ErrorMod->>ErrorMod: no-op
        end
    else other rejection (e.g. 400 bad request)
        TG-->>SendFn: 4xx (not 401/404)
        SendFn->>SendFn: return {error: True, status_code, reason}
        Note over SendFn: caller reports this as Tier 1 - see 10.5 below
    end
    Note over ErrorMod,Postgres: a failed save is logged and the push still happens
```

### 10.5 Tier 1 (per-task) delivery-failure push

```mermaid
sequenceDiagram
    participant Handler as message_handler
    participant ErrorMod as error_handling.py
    participant MQ as RabbitMQ (Q_CHANNEL_OUT)

    Handler->>ErrorMod: push_tier1_delivery_failed(task_id, session_id, attempted_type, status_code, reason)
    ErrorMod->>MQ: push {type: delivery_failed, tier: 1, task_id, session_id, attempted_type, status_code, reason}
    alt push fails
        MQ-->>ErrorMod: False
        ErrorMod->>ErrorMod: log error, event dropped
    end
```

### 10.6 Tier 2 armed/disarmed state — startup restore (CCR-019 fix)

```mermaid
sequenceDiagram
    participant Init as initialise_application()
    participant ErrorMod as error_handling.py
    participant Postgres as PostgreSQL

    loop until the read succeeds
        Init->>ErrorMod: load_tier2_alert_state()
        ErrorMod->>Postgres: get_tier2_alert_armed()
        alt PostgreSQL unreachable
            Postgres-->>ErrorMod: OperationalError
            ErrorMod-->>Init: OperationalError
            Init->>Init: log warning, wait DB_CONNECT_RETRY_DELAY_SECONDS, repeat the step
        else success
            Postgres-->>ErrorMod: True | False
        end
    end
    ErrorMod->>ErrorMod: _alert_armed = <loaded value>
    Note over ErrorMod: consecutive_failures is NOT restored - always starts at 0, by design (see §10.1-10.4 module Notes)
    alt loaded as disarmed
        ErrorMod->>ErrorMod: log warning - incident left outstanding by a prior run
        Note over ErrorMod: the next successful send now correctly fires gateway_recover (§10.1-10.4), closing CCR-019
    else loaded as armed
        ErrorMod->>ErrorMod: log info - no incident outstanding
    end
```

---

## 11. Connection & Infrastructure Resilience

### 11.1 RabbitMQ publish retry

```mermaid
sequenceDiagram
    participant Caller as queue_push_task()
    participant MQ as RabbitMQ

    loop attempt 1..Q_PUSH_MAX_ATTEMPTS
        Caller->>MQ: basic_publish(payload)
        alt UnroutableError (misconfigured queue/binding)
            MQ-->>Caller: UnroutableError
            Caller->>Caller: log error, return False (not retried)
        else connection-level failure
            MQ-->>Caller: AMQPConnectionError / StreamLostError / ChannelWrongStateError / ChannelClosed
            Caller->>Caller: log warning, sleep(Q_PUSH_RETRY_DELAY), retry
        else success
            MQ-->>Caller: publish confirmed
            Caller->>Caller: return True
        end
    end
    Caller->>Caller: attempts exhausted -> log error, return False
```

### 11.2 RabbitMQ consumer reconnect

```mermaid
sequenceDiagram
    participant Consumer as queue_consume_task()
    participant MQ as RabbitMQ

    loop while _consumer_running
        Consumer->>MQ: basic_consume() / start_consuming()
        alt connection lost
            MQ-->>Consumer: AMQPConnectionError / StreamLostError / ChannelWrongStateError
            Consumer->>Consumer: log warning, sleep(Q_CONSUME_RETRY_DELAY)
            Consumer->>Consumer: loop -> reconnect
        else only the channel closed
            MQ-->>Consumer: ChannelClosedByBroker
            Consumer->>Consumer: log exception, sleep(Q_CONSUME_RETRY_DELAY)
            Consumer->>MQ: open a new channel
        else unexpected exception
            MQ-->>Consumer: Exception
            Consumer->>Consumer: log exception, sleep, retry
        end
    end
```

### 11.3 PostgreSQL query retry

```mermaid
sequenceDiagram
    participant Caller as utils_postgres function (retry_on_connection_error)
    participant Postgres as PostgreSQL

    loop attempt 1..DB_QUERY_MAX_ATTEMPTS
        Caller->>Postgres: run the query in one transaction
        alt connection-level failure
            Postgres-->>Caller: OperationalError / InterfaceError
            Caller->>Caller: log warning, sleep(DB_QUERY_RETRY_DELAY_SECONDS), retry
        else queue refuses the request, or any other error
            Caller->>Caller: raise at once (NOT retried)
        else success
            Postgres-->>Caller: result
            Caller->>Caller: return result
        end
    end
    Caller->>Caller: attempts exhausted -> raise OperationalError
```

---

## 12. Security / Data Hygiene

### 12.1 Bot token redaction in logs

```mermaid
sequenceDiagram
    participant SendFn as gateway_outbound.*
    participant Log as log_sanitised_exception()
    participant Disk as Log File

    SendFn->>SendFn: requests exception raised (URL embeds bot token)
    SendFn->>Log: log_sanitised_exception(context_message)
    Log->>Log: traceback.format_exc().replace(TOKEN, "***REDACTED***")
    Log->>Disk: write redacted log line
```

### 12.2 PII-safe update logging

```mermaid
sequenceDiagram
    participant Gateway as poll_updates()
    participant Summary as _summarise_update()
    participant Disk as Log File

    Gateway->>Summary: _summarise_update(update)
    Summary-->>Gateway: {update_id, event_type}
    Gateway->>Disk: log summary only - never the raw update (avoids leaking sender PII / message content)
```

### 12.3 HTML-escaping untrusted agent-supplied error text

```mermaid
sequenceDiagram
    participant Handler as _handle_error()
    participant Escape as html.escape()
    participant TG as Telegram Bot API

    Handler->>Escape: html.escape(agent_supplied_message)
    Escape-->>Handler: safe_text
    Handler->>TG: sendMessage(chat_id, "<b>Error:</b> " + safe_text, parse_mode="HTML")
```

---

*Generated from a full read-through of `telegram_gateway/telegram_gateway_application/` (main.py, config.py, utilities/*).*
