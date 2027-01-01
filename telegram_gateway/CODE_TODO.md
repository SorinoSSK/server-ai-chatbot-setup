# TODO Record for Telegram Gateway

Summarises what has been built in `telegram_gateway`, how it behaves, why it behaves that way, and what is still open. The gateway is the only service that talks to Telegram, and it exchanges messages with `bot_sanctuary` over RabbitMQ.

Condensed on 2026-12-28 from a longer record. Obsolete items were removed, and doubtful ones were checked against the code first. The full earlier text, including every rejected alternative, is in git at commit `15e1d35`. Section numbers and IDs are kept stable because other files refer to them, so IDs have gaps and are never reused. Findings labelled CCR-nnn belong to `CODE_NON_COMPLIANCE.md`, a protected record that is never edited from here.

**Status key:** 🟢 Closed = finished. 🟡 Ongoing = partly done, work remains. 🔴 Open = not started or undecided.

**Priority key:** **P1** = do next, because other work waits on it. **P2** = should be done soon. **P3** = optional, or whenever convenient.

**Action key:** **DECIDE** = needs your decision. **BUILD** = implementation work. **TEST** = verify, change nothing unless it fails. **CHECK** = confirm a fact. **DOC** = documentation only.

| # | Topic | Status | Next step |
|---|-------|--------|-----------|
| 1 | Admin-triggered global session reset | 🟡 Ongoing | Optional items only |
| 2 | Graceful `session_reset` | 🟢 Closed | None |
| 3 | Agent-call access tier (`coding_allowed`) | 🟡 Ongoing | Its own whitelist (TG-09) |
| 4 | Draft keep-alive button | 🟡 Ongoing | Let each press add time (TG-02) |
| 5 | Startup connection retry | 🟢 Closed | None |
| 6 | `gateway_recover` and alert persistence | 🟡 Ongoing | End-to-end test (TG-05) |
| 7 | Alert ordering and publish-channel safety | 🟢 Closed | None |
| 8 | Redis retry | 🟢 Closed | None |
| 9 | Timezone and central time | 🟢 Closed | None |
| 10 | Markdown to Telegram HTML | 🟡 Ongoing | Live test (TG-04) |
| 11 | Button presses | 🟢 Closed | None |
| 12 | Failed-delivery retry and message length | 🟡 Ongoing | Caption overflow (TG-03) |
| 13 | `billing_exhausted` message and button | 🔴 Open | Decide the button's action (TG-07) |
| 14 | Captioned media sent straight away | 🟡 Ongoing | Live test (TG-01) |
| 15 | Postgres and `workspace_id` | 🟡 Ongoing | Test the live gateway without Redis (TG-12) |
| 16 | Start-up and shutdown concerns | 🟡 Ongoing | Publish retry (TG-20) |
| 17 | "Gather thoughts" command | 🟡 Ongoing | Live test (TG-23) |
| 18 | "/help" command | 🟡 Ongoing | Live test (TG-24) |

**Action list: P1 and P2 items, highest priority first.**

| ID | Pri | Action | What | § |
|----|-----|--------|------|---|
| TG-01 | P1 | TEST | Captioned and captionless media on a live bot | 14 |
| TG-02 | P2 | BUILD | Let every button press add 5 minutes | 4 |
| TG-03 | P2 | BUILD | Length check for caption overflow | 12 |
| TG-04 | P2 | TEST | Formatting on a live message | 10 |
| TG-05 | P2 | TEST | A full alert and recovery, including a restart | 6 |
| TG-07 | P2 | DECIDE | What the `billing_exhausted` button does | 13 |
| TG-09 | P2 | DECIDE, BUILD | A separate whitelist for `coding_allowed` | 3 |
| TG-10 | P2 | BUILD, DOC | The `billing_exhausted` message and button (blocked by TG-07) | 13 |
| TG-12 | P2 | BUILD | Write the 9 gateway key behaviours on Postgres and stop using Redis (live since 2027-01-01, the live test remains) | 15 |
| TG-11 | P2 | BUILD | A permanent `workspace_id` per chat (blocked by TG-12 and `bot_sanctuary` BS-33) | 15 |
| TG-20 | P2 | BUILD | Retry a publish when RabbitMQ's host name cannot be found | 16 |
| TG-23 | P2 | TEST | The "gather thoughts" command on a live bot | 17 |
| TG-24 | P2 | TEST | "/help" and its buttons on a live bot | 18 |

P3 items are listed only in their own sections.

---

## 1. Admin-triggered global session reset

**Status:** 🟡 Ongoing

**What was done**
- An administrator can clear every session by sending "<bot's name> refresh yourself".

**Behaviour**
- The message must match the whole phrase, ignoring case and extra spaces, and come from a chat in `SESSION_RESET_ALLOWED_CHAT_IDS`. From anyone else it is treated as normal text.
- The command is not recognised while a draft is waiting, or in a caption.
- The gateway asks `bot_sanctuary`, which replies with one `session_reset`. The gateway then resets every chat, including the administrator's.
- `bot_started` completes any reset that was still waiting.

**Why**
- You set the rule that only an administrator or `bot_sanctuary`'s own timer may clear sessions, and that no chat can reset only itself.
- The gateway resets every chat itself because only it knows which chat owns which session.
- `chat_id` is never sent to `bot_sanctuary`, so that service cannot identify users.

**Still open**
- 🔴 **P3 · BUILD** Remove the `session_cleared` event from both services. `bot_sanctuary` already clears its own sessions during a global reset.
- 🟢 **P3 · BUILD** Remove the task record when `_push_task()` fails. Done on 2026-12-30: if the message cannot be sent to RabbitMQ, `delete_task()` removes the task, which otherwise stayed open for 24 hours and could hold up a reset. If the delete also fails, it is logged and the task stays until it expires.

---

## 2. Graceful `session_reset`

**Status:** 🟢 Closed

**What was done**
- A reset waits for a chat's open tasks to finish. The waiting reset is stored, so it survives a gateway restart.

**Behaviour**
- Nothing is sent to the chat while the reset waits. When the last task closes, the session is cleared and a notice is sent.
- If a task never finishes, the reset is applied anyway after `PENDING_RESET_MAX_WAIT_SECONDS`.
- An unanswered poll sends `poll_timed_out`, so `bot_sanctuary` can close its task.

**Why**
- Resetting at once would interrupt a poll or reply the user is still waiting for.
- The time limit covers every possible cause of a stuck task, not only the known ones.

---

## 3. Agent-call access tier (`coding_allowed`)

**Status:** 🟡 Ongoing

**What was done**
- Each new task carries `coding_allowed`, showing whether the chat may use the coding features.

**Behaviour**
- The gateway only labels the task. `bot_sanctuary` enforces it, and a chat without permission still gets normal conversation.
- The label uses the reset administrators' list, `SESSION_RESET_ALLOWED_CHAT_IDS`.
- Poll answers, button presses and failed-delivery messages do not carry it, and `bot_sanctuary` treats a missing label as not allowed.

**Why**
- The gateway knows who the user is, and `bot_sanctuary` knows what each Call can do, so each handles its own part.

**Still open**
- 🔴 **P2 · DECIDE, BUILD** [TG-09] Give it a separate whitelist, because permission to reset is not permission to code. The setting's name is your decision, which you deferred.
- 🔴 **P3 · DECIDE** Whether poll answers and button presses should also carry the label.

---

## 4. Draft keep-alive button

**Status:** 🟡 Ongoing

**What was done**
- Media sent without a caption is held as a draft while the bot waits for instructions. A button lets the user ask for more time.

**Behaviour**
- Each cycle lasts 5 minutes. Typing shows from 1 minute and the prompt with the button arrives at 2 minutes.
- Pressing the button lets the draft continue into another 5-minute cycle. Without a press it closes when the current cycle ends.
- A draft lasts 55 minutes at most. The last cycle has no button.

**Why**
- Telegram's file link is only guaranteed for one hour, so a draft must end before that.

**Still open**
- 🔴 **P2 · BUILD** [TG-02] Let each press add 5 minutes to the current wait (5, 10, 15 and so on, up to 55). Today only the first press in a cycle counts. You asked for no new helper functions. Update the comments and `README.md` afterwards.
- 🔴 **P3 · BUILD** Ignore a press on an earlier draft's button. An unused button stays valid for one hour. If it is pressed during the first 2 minutes of a new draft's cycle, `_draft_loop()` ends without closing the draft, because any signal ends those waits. The user gets no notice or closing message, and later drafts get no timer until a text message or a reset clears the entry. Found on 2026-12-30 while drafts were moved to Postgres, and it was there before. A test confirmed it.

---

## 5. Startup connection retry

**Status:** 🟢 Closed

**What was done**
- The gateway waits for Postgres and RabbitMQ at startup instead of crashing. Postgres was added on 2026-12-28.

**Behaviour**
- Postgres and RabbitMQ are retried every 5 seconds without a limit, and each attempt is logged. A stop request ends the wait. A host name that cannot be found is retried too. Redis is no longer used since 2026-12-31 (section 15, step 3.9).
- A wrong password is also retried forever.

**Why**
- You preferred stability over stopping early, since containers may start in any order.
- Only startup waits forever. Later publish attempts stay limited so that a message handler cannot hang.

---

## 6. `gateway_recover` and alert persistence

**Status:** 🟡 Ongoing

**What was done**
- The gateway reports when Telegram works again after an alert. The alert state is saved, so it survives a restart.

**Behaviour**
- One `gateway_alert` and one `gateway_recover` are sent per incident. `bot_sanctuary` handles both types (checked 2026-12-28).
- The count of consecutive failures starts again after a restart.

**Why**
- The usual fix for a bad token is a restart, which used to erase the alert state and lose the recovery message.
- A restart is treated as a fresh look at Telegram, so the failure count is not saved.

**Still open**
- 🔴 **P2 · TEST** [TG-05] Force an alert, let a message succeed, and confirm one recovery. Repeat with a restart in between.

---

## 7. Alert ordering and publish-channel safety

**Status:** 🟢 Closed

**What was done**
- Locks now cover sending alert and recovery events, and every use of the shared publish channel (CCR-020, CCR-021).

**Behaviour**
- Alert and recovery events cannot be sent in the wrong order. Threads publish one at a time.
- If RabbitMQ is down, a thread may wait about 30 seconds for its turn.

**Why**
- The decision and the message must share one lock. A second lock was tried and could still reorder them.
- A connection per thread was rejected, because the gateway starts many short-lived threads.

---

## 8. Redis retry

**Status:** 🟢 Closed

**What was done**
- Redis reads, writes and set operations retry on failure. Scans check the connection first.

**Behaviour**
- A short Redis outage no longer loses a task or lets a reset run while a task is open. After the last retry, each function returns its normal failure value.

**Why**
- Some operations retried and others did not, so an outage caused inconsistent results.
- The same guarantees must be kept when this moves to Postgres (section 15).

---

## 9. Timezone and central time

**Status:** 🟢 Closed

**What was done**
- Logs and stored times use the shared `TZ` setting, through one clock helper in `utilities.py`.

**Behaviour**
- Both services use the same zone (`Asia/Singapore` in the sample configuration). An invalid value falls back to UTC (CCR-025).

**Why**
- One source of time prevents parts of the application from disagreeing, and a typing mistake should not stop the gateway.

---

## 10. Markdown to Telegram HTML

**Status:** 🟡 Ongoing

**What was done**
- `markdown_converter.py` turns the persona's Markdown into Telegram HTML.

**Behaviour**
- Headings, bullets, bold, italic and code are converted in text replies. Unmatched symbols stay as plain characters. Captions and button labels are not converted.

**Why**
- Telegram's own Markdown modes showed `**bold**` as literal asterisks.
- Converting in code is reliable and leaves the persona unchanged, which you asked for.

**Still open**
- 🔴 **P2 · TEST** [TG-04] Send `**bold**`, `*bold*`, `<` and `&` through a live bot.

---

## 11. Button presses

**Status:** 🟢 Closed

**What was done**
- A press on any button created by the bot now reaches `bot_sanctuary`. Previously only the draft button worked and other presses were ignored.

**Behaviour**
- The press is sent under the original message's task. Each button works once.

**Why**
- The persona can invent any button purpose, so none are hard-coded.
- The original task is still open, so a new one is not needed.

---

## 12. Failed-delivery retry and message length

**Status:** 🟡 Ongoing

**What was done**
- Long replies are split into several messages. A task stays open while `bot_sanctuary` corrects a rejected reply.

**Behaviour**
- Text is split before formatting, so formatting is never cut in half. If one part is rejected, `bot_sanctuary` is told why and can try again.
- An `error` message closes its task straight away, because no correction will follow.

**Why**
- On 2026-09-16 a long reply was rejected, and its corrected version was dropped because the task had already been closed. The user received nothing after three Claude calls.

**Still open**
- 🔴 **P2 · BUILD** [TG-03] Add a length check to the message that carries the rest of an over-long caption.

---

## 13. `billing_exhausted` message and button

**Status:** 🔴 Open

**Behaviour today**
- `bot_sanctuary` reports an exhausted balance as `billing_exhausted`. The gateway shows its general error wording, with no button.

**Decided**
- Use a message in the persona's voice, with one button that starts the typing indicator.

**Why**
- The existing "taking a nap" message promises a recovery in a few hours, and an empty balance has no known end.
- The task is closed when the error is sent, so the button must be handled inside the gateway, like the draft button.

**Still open**
- 🔴 **P2 · DECIDE** [TG-07] What happens after typing starts. Showing typing alone would look stuck. Sending the last message again needs its text, which the gateway is not known to keep.
- 🔴 **P2 · BUILD, DOC** [TG-10] Build the message and button after TG-07, and document the error type.
- 🔴 **P3 · DECIDE** The wording, the button label, how long the button works, and what a second press does.

---

## 14. Captioned media sent straight away

**Status:** 🟡 Ongoing

**What was done**
- An image, video or file with a caption is now sent to `bot_sanctuary` immediately, with the caption as the instruction.

**Behaviour**
- Media without a caption, or with only spaces, is still held as a draft (section 4). An existing draft is not affected by new captioned media.
- Edited captions are ignored. Albums are refused, with a request to send items one at a time.
- `bot_sanctuary` uses the caption but cannot see the media yet (`bot_sanctuary/CODE_TODO.md` section 19).

**Why**
- A caption is already a complete instruction. Waiting for another message was unnecessary, and the request was lost if the draft expired.

**Still open**
- 🔴 **P1 · TEST** [TG-01] Not yet run. Test captioned and captionless media, a caption of only spaces, an edited caption, and captioned media sent while a draft is waiting.
- 🟢 **P3 · BUILD** Remove the old caption handling from the draft code. Done on 2026-12-30, when drafts moved to Postgres.

---

## 15. Postgres and `workspace_id`

**Status:** 🟡 Ongoing

**In short:** This is the gateway half of the direction you set on 2026-12-28 (`bot_sanctuary/CODE_TODO.md` section 20). It replaces the earlier `memory_id` plan. The gateway connects to Postgres at startup with the login it shares with `bot_sanctuary` (`utils_postgres/database.py`), but stores nothing there yet. On 2026-12-29 you decided that Postgres is the source of truth and that state must survive a crash, so the 6 tables and the 9 key behaviours can be built. The queue adapter is done. `workspace_id` still waits for BS-33.

**Behaviour today**
- Sessions, tasks, polls, drafts and waiting resets are stored in Postgres since 2026-12-30, and the alert state since 2026-12-31, once the gateway is restarted with this code.
- `session_id` is the only identifier sent to `bot_sanctuary`, and it changes on every reset.

**Proposed behaviour**
- The same state is stored in Postgres, with expiry times kept as a column and cleaned up regularly. A change counts as saved only once Postgres has committed it.
- Every message that carries `session_id` also carries a permanent, opaque `workspace_id`, which a reset does not change.

**Why**
- Notes, memory and images must outlast a reset, so they need an identifier that never changes.
- An opaque identifier keeps Telegram chat IDs inside the gateway.
- One source of truth avoids a crash leaving two stores that disagree. Keeping short-lived state in Redis was considered on 2026-12-29, because most of it is disposable, and was not chosen.

**Plan: the steps you set on 2026-12-29**

Steps 1, 2 and 3 are the gateway's and are listed below. Steps 1, 4 and 5 are `bot_sanctuary`'s and are listed in `bot_sanctuary/CODE_TODO.md` section 20. Each step and smaller step has its own status, so progress can be marked one at a time. Step 6, the switch-over, covers both services and is in the same place as steps 4 and 5.

**Step 1: queue adapter for Postgres (TG-13)**

🟢 Completed on 2026-12-29. All queries go through `request_postgres_connection()`. When 20 connections are in use, further requests enter the queue without any extra code in the caller. The reasons behind the design are in `bot_sanctuary/CODE_TODO.md` section 20, and the gateway has its own copy.

- 🟢 **Step 1.1** Settings in `config.py`.
  - 🟢 1.1.1 The limit is 20 connections (`DB_POOL_MAX_CONN`), raised from 5.
  - 🟢 1.1.2 Five connections stay open (`DB_POOL_MIN_CONN`), raised from 1, because psycopg2 closes every returned connection above that number.
  - 🟢 1.1.3 Up to 5 dead connections are replaced per request (`DB_POOL_MAX_RETRY`), raised from 3. After a Postgres restart, all 5 open ones are dead.
  - 🟢 1.1.4 New settings for the longest wait (`DB_QUEUE_TIMEOUT_SECONDS`, 30) and the time to finish at shutdown (`DB_QUEUE_DRAIN_SECONDS`, 5).
- 🟢 **Step 1.2** `request_postgres_connection()` in `utils_postgres/database.py`, used in a `with` block. It commits when the block completes, rolls back if it raises, and always returns the connection.
- 🟢 **Step 1.3** The queue for a full pool.
  - 🟢 1.3.1 A request takes a free connection, or waits in arrival order without any code in the caller.
  - 🟢 1.3.2 A finished request hands its place directly to the first one waiting, so no thread is needed to consume the queue.
  - 🟢 1.3.3 The start of a wait and its length are logged.
- 🟢 **Step 1.4** One `with` block is one transaction, so several statements succeed or fail together.
- 🟢 **Step 1.5** The connection check and release are internal to the file, so nothing can bypass the queue.
- 🟢 **Step 1.6** A request leaves the queue after 30 seconds with an `OperationalError`, or when its wait is interrupted.
- 🟢 **Step 1.7** At shutdown, new requests are refused and current ones get 5 seconds. Those still waiting are then cleared with an error.
- 🟢 **Step 1.8** Retry after a connection error, as you asked on 2026-12-30. `retry_on_connection_error()` in `utils_postgres/database.py` is a decorator on every function in `user_task.py` and `user_session.py`.
  - 🟢 1.8.1 Up to 3 attempts in total (`DB_QUERY_MAX_ATTEMPTS`), 1 second apart (`DB_QUERY_RETRY_DELAY_SECONDS`). The last failure is raised as `OperationalError`.
  - 🟢 1.8.2 Both `OperationalError` and `InterfaceError` are retried. A timeout or refusal by the queue raises `PostgresQueueError` and is not retried. Any other error is raised at once.
  - 🟢 1.8.3 It is a decorator because `request_postgres_connection()` cannot run the caller's `with` block a second time.

**Step 1: points to note**
- **Never ask for a second connection inside a `with` block.** If 20 did, each would wait for the others, so the second request raises a `RuntimeError`.
- **Take a lock in memory before asking for a connection, never while holding one.** Otherwise a connection holder and a lock holder can wait for each other. In the gateway this applies to the poll lock and the alert lock. The locks per chat were removed on 2026-12-30.
- **Keep the total wait short.** The RabbitMQ consumer runs its handlers on its own thread, so a wait longer than the heartbeat (`Q_HEARTBEAT`, 600 seconds by default) can drop its connection.
- **Shutdown has 20 seconds.** Docker ends the container after that (`stop_grace_period`). The consumer may use 10 of them. The queue may use 5.
- **Every new query function needs `@retry_on_connection_error`.** The whole function runs again, so it must be safe to repeat.
- **If Postgres hangs instead of refusing,** connections are opened one at a time and each may take 10 seconds to fail. A request can then take longer than its 30 seconds in the queue.
- **A retry after a lost commit can see its own earlier change.** An insert then looks like a duplicate, and a read-and-clear looks already cleared. The steps affected say how to handle it.
- **The queue will rarely be used.** With a few chats, 20 connections are unlikely to fill, so only a deliberate test will show that it works.

**Step 2: create the gateway's 5 tables (TG-14)**

- 🟢 **Step 2.1** Create `gateway_sessions`, the current session of each user in a chat. Done on 2026-12-29.
  - 🟢 2.1.1 Chat and user together as the primary key, so each user has one session per chat.
  - 🟢 2.1.2 Session ID unique, and generated by Postgres as a `UUID`.
  - 🟢 2.1.3 `pending_reset`, whether the session is waiting to be reset. False for a new session. Added on 2026-12-30, as you asked. A table created before that date does not get the column, because `CREATE TABLE IF NOT EXISTS` leaves an existing table unchanged.
  - 🟢 2.1.3 The user is stored and is part of the key, as you asked on 2026-12-30. In a private chat nothing changes. In a group, each person would have their own session.
- 🟢 **Step 2.2** Create `gateway_tasks`, the session of each task. Done on 2026-12-30, because finding a session from a task needs it.
  - 🟢 2.2.1 Task ID as the primary key, generated by Postgres as a `UUID`. The application created it at first; you changed this on 2026-12-30.
  - 🟢 2.2.2 No retry flag. It was a column at first and was removed on 2026-12-30 (step 3.3).
  - 🟢 2.2.3 Expiry time required.
  - 🟢 2.2.4 Session linked to `gateway_sessions`, so deleting a session deletes its tasks. The chat and user are found through the session.
- 🟢 **Step 2.3** Create `gateway_drafts`, media waiting for an instruction. Done on 2026-12-30.
  - 🟢 2.3.1 Session as the primary key, linked to `gateway_sessions`, so a session has one draft and deleting the session deletes it. The first design used the chat, because a draft could exist before its session. `_handle_update()` now finds or creates the session first.
  - 🟢 2.3.2 Media type limited to image, video or file.
  - 🟢 2.3.3 Expiry time required.
  - 🟢 2.3.4 No caption columns. Media with a caption is sent straight away, so the caption of a new draft is always empty.
- 🟢 **Step 2.4** Create `gateway_polls`, open polls and their latest answer. Done on 2026-12-30.
  - 🟢 2.4.1 Poll ID as the primary key.
  - 🟢 2.4.2 Answer stored as a list of numbers, empty until someone answers.
  - 🟢 2.4.3 Expiry time required.
  - 🟢 2.4.4 Linked to `gateway_sessions` instead of storing the chat, so deleting a session deletes its polls. The message ID is lost with the row, so a reset must close the polls on Telegram before it deletes the session (step 3.1.8).
  - 🟢 2.4.5 No link to `gateway_tasks`, because a poll can outlive its task.
  - 🟢 2.4.6 No `user_id`. Redis stores who answered, but no code reads it.
- 🟢 **Step 2.5** `gateway_pending_resets`, resets waiting for tasks to finish. **Not needed**, decided on 2026-12-30, so this table is not created.
  - 🟢 2.5.1 `pending_reset` in `gateway_sessions` (2.1.3) says who is waiting, and `session_reset_trigger` in `gateway_persistent` (step 2.8) says since when. The task ID was only used in log messages and is no longer kept.
- 🟢 **Step 2.6** Store whether an alert is outstanding. Done on 2026-12-31 as the column `tier2_alert_armed` in `gateway_persistent`. A separate `gateway_alert_state` table was planned first and is **not needed**, because `gateway_persistent` already holds one row of values that survive a restart.
  - 🟢 2.6.1 `TRUE` means that no alert is outstanding, and is the default. The Redis key was not set on 2026-12-31, so there is no value to copy.
  - 🟢 2.6.2 `initialise_database()` adds the column with `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, because the table already exists and `CREATE TABLE IF NOT EXISTS` would not change it. Tested in a temporary schema with a new database, an existing table and a second startup, which keeps a stored `FALSE`. The live table gets the column at the next gateway restart.
- 🟢 **Step 2.8** Create `gateway_persistent`, values for the whole gateway that must survive a restart. Added on 2026-12-30, as you asked.
  - 🟢 2.8.1 `session_reset_trigger`, when a session reset was triggered. Null means that no reset is outstanding. You did not name a type. `TIMESTAMPTZ` was chosen because the one-hour limit on a waiting reset needs the time it started.
  - 🟢 2.8.2 `initialise_database()` inserts one null row if the table is empty, so a restart keeps the stored time. There should only be one row at any point in time. A comment states this, but the table does not enforce it.
  - 🟢 2.8.3 `update_session_reset_trigger()` and `clear_session_reset_trigger()` in `utils_postgres/persistent.py` set the current time and null.
  - 🟢 2.8.4 `get_session_reset_trigger()` reads the time, and `session_reset_handler.py` uses all three (step 3.8).
- 🟢 **Step 2.7** Call the table creation from `initialise_application()`.
  - 🟢 2.7.1 `initialise_database()` in `utils_postgres/database.py` creates the tables through `request_postgres_connection()`. The functions that use a table are in its own file, such as `user_session.py`.
  - 🟢 2.7.2 Add the tables to that function one at a time, as you asked on 2026-12-29. They are created together in one transaction at startup. All five are done.
  - 🟢 2.7.3 It is the first step in the list passed to `_run_startup_steps()`, before `start_queue_consumer`.
  - 🟢 2.7.4 Retry if the connection is lost, and stop start-up only for an unexpected error. `initialise_application()` already does both.
  - 🟢 2.7.5 Test on an empty database, then again with the tables already there. Done on 2026-12-30.

Created at startup with `CREATE TABLE IF NOT EXISTS`, after Postgres connects and before leftover drafts, polls and resets are processed. The statements ran without errors on a temporary `postgres:18.6` container.

```sql
CREATE TABLE IF NOT EXISTS gateway_sessions (
    chat_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    session_id UUID UNIQUE NOT NULL DEFAULT gen_random_uuid(),
    pending_reset BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chat_id, user_id)
);

CREATE TABLE IF NOT EXISTS gateway_tasks (
    task_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES gateway_sessions (session_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS gateway_drafts (
    session_id UUID PRIMARY KEY REFERENCES gateway_sessions (session_id) ON DELETE CASCADE,
    media_type TEXT NOT NULL CHECK (media_type IN ('image', 'video', 'file')),
    media_url TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS gateway_polls (
    poll_id TEXT PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES gateway_sessions (session_id) ON DELETE CASCADE,
    task_id UUID NOT NULL,
    message_id BIGINT NOT NULL,
    option_ids INTEGER[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

-- There should only be one row in this table at any point in time.
CREATE TABLE IF NOT EXISTS gateway_persistent (
    session_reset_trigger TIMESTAMPTZ
);

-- Adds the column to a table created before it existed.
ALTER TABLE gateway_persistent ADD COLUMN IF NOT EXISTS tier2_alert_armed BOOLEAN NOT NULL DEFAULT TRUE;
```

- Names start with `gateway_` because both services share one database and schema.
- Task and session IDs use the `UUID` type with `gen_random_uuid()`, as in `V-Project-Multimedia-Application`. They were text without hyphens at first, to match the IDs the application created. Postgres now creates both, so messages carry the IDs exactly as stored. You changed this on 2026-12-30. Looking up a malformed ID raises an error instead of finding nothing.
- A task stores its session instead of its chat. The first design copied the Redis layout, where every entry had to carry its own chat. You corrected this on 2026-12-30.
- `user_id` is kept with the session only. The gateway serves private chats, where it equals the chat ID, and no code reads it from a task.
- A draft and a poll are linked to their session in the same way as a task. A poll has no foreign key to its task, because it can outlive it.

**Step 2: points to note**
- **The order at startup matters.** Tables must exist before the consumer handles its first message.
- **`CREATE TABLE IF NOT EXISTS` never changes an existing table.** Once the tables hold data, a new column needs its own `ALTER TABLE` statement.

**Step 3: write 9 behaviours for the gateway, one per key (TG-12)**

Nine Redis keys become five tables, because the waiting resets and the alert state are columns, `pending_retry` is dropped and the two lists become queries. The session and task functions have new names and arguments, so their callers change at the switch-over.

- 🟡 **Step 3.1** `session:<chat_id>` → `gateway_sessions`. Return the chat's session, or create one if there is none. Two callers at once must get the same session. It never expires. List every chat that has a session, for the global reset. Functions: `generate_session()` (replaced on 2026-12-30), `reset_session()` (removed on 2026-12-30), `get_all_session_chat_ids()` (replaced on 2026-12-30). `insert_session()`, `get_session()`, `get_session_by_task()`, `get_chat_by_session()`, `get_all_pending_reset_sessions()`, `update_session_pending_reset()` and `delete_session()` exist in `utils_postgres/user_session.py`. `reset_session()` still uses Redis.
  - 🟢 3.1.1 Insert only if the user has no session in the chat, then return the stored one, so two callers get the same ID. Looking up and deleting a session need both the chat and the user.
  - 🟢 3.1.2 Look up by task, which stores its session. Repairing a missing session is no longer needed, because a task cannot exist without one.
  - 🟢 3.1.3 The global reset marks every session with `update_session_pending_reset()`, then lists the marked ones with `get_all_pending_reset_sessions()`, which returns the chat and user of each. You agreed to a list here on 2026-12-30. Fetching one session at a time was rejected, because a session waiting on an open task is not deleted, so the function would have to remember its place. If Postgres cannot be reached, the `session_reset` message is retried up to `Q_CONSUME_MAX_ATTEMPTS` times.
  - 🟢 3.1.4 `_apply_session_reset()` deletes the session with `delete_session()`, done on 2026-12-30. One statement deletes the session, its tasks and its waiting mark. The Redis `reset_session()` was removed. The session ID is read with `get_session()` and sent to `bot_sanctuary` before the delete. If the ID came from the delete, a connection dropped just as it was saved would lose the ID, and nobody would be told. A crash in between repeats the reset, so `bot_sanctuary` can be told twice, which is safe. Known limits: a crash after the delete loses the notice to the user, and if the user writes within the second before a dropped delete is retried, the retry can delete their new session.
  - 🔴 3.1.5 Test two callers at once, and a crash during a reset.
  - 🟢 3.1.6 `_handle_update()` calls `insert_session()` before anything else, through `_resolve_session_id()`. If Postgres cannot be reached or the ID is not a valid UUID, the user is asked to repeat what they said and the update is dropped, not retried. Added on 2026-12-30. The ID is then passed to `_push_task()`.
  - 🟢 3.1.7 `generate_session()` and `_get_or_create_session()` are removed. Button presses, poll events and `delivery_failed` then used `get_session_by_task()`, and since step 3.3 they use the session the message was sent for. A button pressed by someone else in a group therefore still reaches the right one.
  - 🟢 3.1.8 Clear the draft and the open polls during a reset. Done on 2026-12-30. You decided on 2026-12-30 that this waits until both are in Postgres (steps 3.5 to 3.7). `reset_session()` did this in Redis. The draft part is done since 2026-12-30: a draft is deleted with its session, in an immediate, waiting or forced reset, and its timer is stopped. `_apply_session_reset()` closes the session's open polls before it deletes the session, so every kind of reset does it, and the separate closing in the forced and `bot_started` resets was removed. No answer is sent for them. Known limit: a poll sent while the reset is being applied can lose its row before it is closed, and then stays open on Telegram with its answers ignored. Tasks opened before the restart are not in Postgres and their replies are dropped, so restart with no open tasks.
- 🟢 **Step 3.2** `task:<task_id>` → `gateway_tasks`. Create a task for the chat's session, look it up, and delete it when finished. It expires after 24 hours. Functions: `create_task_mapping()`, `get_task_mapping()` and `delete_task_mapping()` were removed on 2026-12-30 and replaced by `insert_task()`, `get_chat_id()` and `delete_task()` in `utils_postgres/user_task.py`.
  - 🟢 3.2.1 Insert the task for an existing session, with an expiry of 24 hours. `_push_task()` and `_handle_system_command()` do this with the session from `_handle_update()`. If a reset removes the session in between, or Postgres cannot be reached, the user is told the bot is gathering its thoughts and to get back in a while. The reset command keeps the "might be sick" reply.
  - 🟢 3.2.2 Every insert creates a new task, because Postgres generates the ID. Treating a repeated ID as success was dropped with it on 2026-12-30, because the application no longer supplies an ID that could repeat. If the connection drops just as a task is saved, the retry (step 1.8) creates a second one, and the first stays unused until it expires after 24 hours. A reset could wait for it.
  - 🟢 3.2.6 `insert_task()` returns `None` if the session is waiting to be reset, as you asked on 2026-12-30, so new messages no longer prolong the wait. It locks the session while it checks, so a task cannot be saved just after the session is marked. The user gets the same replies as in 3.2.1. The mark goes when the reset deletes the session (3.1.4), and the next message creates a new one.
  - 🟢 3.2.3 Look up by task ID, ignoring expired rows, and return the `chat_id` through its session. The reset still needs this to find the chat that asked for it. Replies find their chat through the session instead (step 3.3).
  - 🟢 3.2.4 Delete by task ID. The chat is no longer needed. `clear_task()` deletes every task of a user's session in a chat and keeps the session.
  - 🟢 3.2.5 If Postgres cannot be reached, a reply from `bot_sanctuary` is kept until it is back (TG-21). A poll answer or `delivery_failed` is logged and dropped. After an error reply has been sent, a failed delete is ignored so that the reply is not sent again, and the task stays until it expires.
- 🟢 **Step 3.3** `pending_retry:<task_id>` → not carried over. You agreed on 2026-12-30 that a retry does not need to be stored. In Redis, deleting a finished task also deleted the only record of its chat, so a corrected reply had nowhere to go. The flag delayed that deletion. In Postgres the session keeps the chat, so a finished task can always be deleted. The flag also had a fault, found by reading the code: `bot_sanctuary` sends no `completed` after a poll or buttons, so a rejected one left the flag set and kept the corrected task open. Done on 2026-12-30.
  - 🟢 3.3.1 `get_chat_by_session()` finds the chat and user of a session.
  - 🟢 3.3.2 `process_message()` finds the chat with the `session_id` in the reply. A reply without one, or with an unknown one, is logged and dropped.
  - 🟢 3.3.3 `bot_sanctuary` adds `session_id` to the two replies that lacked it: `completed` for merged messages in `_close_intermediate_task_ids()`, and the error in `_reject_session_clear_request()`. For the second one, the gateway now sends `session_id` with `session_clear_request`, because `bot_sanctuary` did not know which session had asked. Both services must be restarted together.
  - 🟢 3.3.4 Polls and buttons store the session they are sent for, and `delivery_failed` uses the one in the rejected reply, so none of them need the task. A poll answer, timed-out poll or button press is dropped if a reset has deleted the session, because `bot_sanctuary` would otherwise start the cleared conversation again.
  - 🟢 3.3.5 `set_pending_retry()`, `pop_pending_retry()` and their two callers are removed. `_handle_completed()` always deletes the task. `get_session_by_task()` has no caller left.
  - Accepted: a reset can go ahead while a corrected reply is on its way, and that reply is dropped. The conversation is being cleared anyway.
- 🟢 **Step 3.4** `session_tasks:<chat_id>` → query on `gateway_tasks`. Report whether the user has open tasks in the chat, so that a reset waits for them. Done on 2026-12-30. `session_reset_handler.py` uses `has_open_tasks()` from `utils_postgres/user_task.py` before a reset, after a task finishes and at startup. The Redis one was removed.
  - 🟢 3.4.1 Check for any unexpired task of the user in the chat, through the session.
  - 🟢 3.4.2 A failed check never resets a session. The function raises the error and the callers handle it: a `session_reset` message is processed again, startup repeats the step, and after a finished task the error is logged and the session stays marked. Returning yes instead was rejected, because an idle session would then wait for up to an hour with no task left to finish.
- 🟢 **Step 3.5** `draft:<chat_id>` → `gateway_drafts`. Keep one draft per session. The table and the functions in `utils_postgres/user_draft.py` are done, and drafts are saved only in Postgres since 2026-12-30. A new draft replaces an expired one but never a live one. Look up, delete, and list all for startup. It expires after 1 hour. Functions: `create_chat_draft()`, `get_chat_draft()`, `delete_chat_draft()` and `get_all_chat_draft_ids()` were removed and replaced by `insert_draft()`, `get_draft()`, `delete_draft()` and `get_all_drafts()`.
  - 🟢 3.5.1 Insert, replacing the existing draft only if it has expired. Done on 2026-12-30 with `insert_draft()`, which returns nothing if another live draft exists.
  - 🟢 3.5.2 Look up, ignoring an expired draft. Done on 2026-12-30 with `get_draft()`, which returns a `Draft` from `config.py` with the session, chat, media type and link.
  - 🟢 3.5.3 Delete by session. Done on 2026-12-30 with `delete_draft()`.
  - 🟢 3.5.4 List all for `close_orphaned_drafts()`. Done on 2026-12-30 with `get_all_drafts()`. If Postgres is lost during startup, the step is repeated.
  - 🟢 3.5.5 On a retry, treat a draft with the same media as success. Its expiry is renewed.
  - 🟢 3.5.6 Test a live draft and an expired one. Done on 2026-12-30 on a temporary Postgres.
  - 🟢 3.5.7 Use these functions in `gateway_inbound.py` and `image_draft_handler.py`, then remove the four Redis ones. Done on 2026-12-30.
  - 🟢 3.5.8 If Postgres cannot be reached for a draft, the user is asked to repeat the message and nothing is sent. Done on 2026-12-30. With Redis, a failed look-up sent the text without its image. The draft is deleted before its timer is stopped, so a failed delete leaves the timer running.
  - 🟢 3.5.9 The draft timer knows its session, so it deletes the draft when it closes. Done on 2026-12-30. If that fails, it is logged and the draft stays until it expires, so it can still be added to the next message.
- 🟢 **Step 3.6** `poll:<poll_id>` → `gateway_polls`. Create, look up and delete a poll, and list all for startup. Each answer replaces the last one and renews the 10-minute expiry, in one update. Functions: `create_poll_mapping()`, `get_poll_mapping()`, `update_poll_answer()`, `delete_poll_mapping()`, `get_all_poll_ids()`.
  - 🟢 3.6.1 Insert with an expiry of 10 minutes. Done on 2026-12-30 with `insert_poll()` in `user_poll.py`.
  - 🟢 3.6.2 Look up, ignoring an expired poll. Done on 2026-12-30 with `get_poll()`, which returns a `Poll` from `config.py` with the poll, session, chat, task, message and answer.
  - 🟢 3.6.3 Save the answer and renew the expiry in one update. Done on 2026-12-30 with `update_poll_answer()`. It does not take the user, because the table does not store who answered.
  - 🟢 3.6.4 Delete by poll ID. Done on 2026-12-30 with `delete_poll()`.
  - 🟢 3.6.5 List all for `close_orphaned_polls()`. Done on 2026-12-30 with `get_all_polls()`.
  - 🟢 3.6.6 On a retry, treat a poll with the same ID as success. Otherwise its answers are not collected. Done on 2026-12-30. The expiry is renewed and an answer is kept.
  - 🟢 3.6.7 Use these functions in `message_handler.py` and `poll_response_handler.py`, then remove the Redis ones. Done on 2026-12-30. The lock per chat and the helpers only polls used went with them, so Redis now holds only the alert state (step 3.9).
  - 🟢 3.6.8 If a sent poll cannot be saved, it is closed on Telegram, as agreed on 2026-12-30. Before, it stayed open and its answers were ignored. The error is not raised, because handling the message again would send the poll twice. `bot_sanctuary` is not told, so the task stays open until it expires.
  - 🟢 3.6.9 If Postgres cannot be reached when a poll closes, nothing is sent and the poll is kept. `close_orphaned_polls()` closes it at the next startup and sends its answer, unless it has expired by then. An answer that cannot be saved is logged and ignored, as before.
  - 🟢 3.6.10 `close_orphaned_polls()` skips a poll that has a timer, because the queue consumer is already running and may have sent it. This matters more now that the step is repeated when Postgres is lost.
- 🟢 **Step 3.7** `session_polls:<chat_id>` → query on `gateway_polls`. List the chat's open polls, so that a reset can close them. Function: `get_session_poll_ids()`.
  - 🟢 3.7.1 List the unexpired polls of the session. Done on 2026-12-30 with `get_session_polls()`. It works by session instead of chat, so in a group it leaves out the polls of other users.
  - 🟢 3.7.2 Raise an error if the query fails, like the other Postgres functions. Redis returned an empty list. A reset would then delete the session while its polls stay open on Telegram.
  - 🟢 3.7.3 Use it in `session_reset_handler.py`, before the session is deleted (step 3.1.8). Done on 2026-12-30.
- 🟢 **Step 3.8** `pending_reset:<chat_id>` → `pending_reset` in `gateway_sessions` and `session_reset_trigger` in `gateway_persistent`. Done on 2026-12-30. `set_pending_reset()`, `get_pending_reset()`, `clear_pending_reset()` and `get_all_pending_resets()` were removed from Redis.
  - 🟢 3.8.5 The reset works by chat and user, done on 2026-12-30. Each function in `session_reset_handler.py` passes on the user, and `get_chat_id()` returns both as a `ChatUser`. That class is in `config.py`, and `get_chat_by_session()` and `get_all_pending_reset_sessions()` return it too. A reset waiting in Redis from before this change is not carried over, so restart with no waiting resets.
  - 🟡 3.8.6 In a group, one user's reset should not affect another's draft or polls. Polls and stored drafts work by session since 2026-12-30. The draft timer still works by chat, so one user's reset stops another's timer, and that draft then stays until it expires.
  - 🟢 3.8.1 A waiting reset is forced, even with a task open, when the trigger is null, when the current time is less than it, or when it is an hour old (`PENDING_RESET_MAX_WAIT_SECONDS`). You asked for the first two. The hour was kept, because without it a normal wait would never end. The trigger is the time the reset started, so a time ahead of the clock means that the clock moved backwards.
  - 🟢 3.8.2 The trigger is stored before the sessions are marked, and the sessions are listed before the trigger is read. In any other order, a new reset could look like one without a time and be forced at once.
  - 🟢 3.8.3 The mark is deleted together with the session, so a crash before that repeats the reset instead of losing it. The trigger is cleared once no session is waiting.
  - 🟢 3.8.4 If Postgres is lost when a task finishes, the error is logged and the session stays marked. Raising it would process the message again and repeat an error reply to the user. The reset then waits for the one-hour limit or the next startup.
  - 🟡 3.8.7 Known limits. One time applies to every session, so a second reset restarts the hour for those already waiting. If the last waiting session finishes at the moment a new reset starts, the new time can be cleared and the new reset is forced early, but not lost.
- 🟢 **Step 3.9** `tier2_alert_armed` → `tier2_alert_armed` in `gateway_persistent`. Read and set the flag. Functions: `get_tier2_alert_armed()`, `set_tier2_alert_armed()`. The column (step 2.6) and both functions in `utils_postgres/persistent.py` replaced the Redis ones on 2026-12-31. The gateway has run without Redis since its restart on 2027-01-01.
  - 🟢 3.9.1 Read the flag at startup. Done on 2026-12-31. A failed read is raised, so the startup step is repeated until Postgres answers. The first plan treated a failure as armed, which could lose a recovery notice.
  - 🟢 3.9.2 Set the flag. Done on 2026-12-31. `_save_tier2_alert_state()` in `error_handling.py` logs a failed save instead of raising it, because the Postgres functions raise errors where the Redis ones returned `False`. Otherwise a database outage would stop the alert from being sent. After a failed save, a restart loads the previous state, so one recovery notice can be lost or repeated.
  - 🟢 3.9.3 Test that an alert left open before a restart still gets its recovery notice. Done on 2026-12-31 with a real database, a simulated restart, and stand-ins for RabbitMQ and Telegram. The live test is TG-05.
  - 🟢 3.9.4 Remove what is left of Redis in the gateway. The connect and close steps, `utils_redis/`, the `redis` package and the `REDIS_*` settings were removed on 2026-12-31. `REDIS_TASK_MAPPING_TTL_SECONDS` sets when a task in Postgres expires, so it was renamed to `TASK_MAPPING_TTL_SECONDS` and is still 24 hours. Every module was imported with the `redis` package blocked to confirm that none needs it. The gateway's Redis login and its `depends_on` were removed from `compose.dev.yml` and `setup.sh` on the same day, and the README and the sequence diagram describe Postgres instead. On 2027-01-01 the image was rebuilt without the package, and the recreated container started without Redis and read the alert state from Postgres.
  - 🟢 3.9.5 Keep the Redis container, its health check and the account the check logs in with, as you asked on 2026-12-31. `bot_sanctuary` stopped using Redis later the same day, so you then asked for all of it to be removed. The service, the check and the accounts are gone from `compose.dev.yml`. You removed the running container on 2027-01-01 (`bot_sanctuary/CODE_TODO.md` section 20, step 6.4).

Rules that apply to all of step 3:
- Each function repeats its `with request_postgres_connection()` block a limited number of times after an `OperationalError`, then returns its usual failure value. The settings for this replace `REDIS_TASK_MAX_ATTEMPTS` and `REDIS_TASK_RETRY_DELAY`.
- Expired rows are ignored by every read and removed by the clean-up thread below (TG-15).
- A reset deletes the session, its tasks and its waiting mark in one statement, so a crash cannot leave them half done. The session's draft and polls are deleted in the same statement, after the polls have been closed on Telegram. The lock per chat was removed with the Redis functions.
- An administrator whose chat has no session gets one when sending the reset command, because the command creates a task. That chat then also receives the reset notice.
- One more behaviour changes. In Redis an expired task stays in the chat's list and delays a reset until the ceiling applies. In Postgres it stops counting once it expires.

**Step 3: points to note**
- **Use Postgres's clock for expiry.** Set and compare `expires_at` with `NOW()`, so that one clock decides.
- **Expiry must stay longer than the timers in memory.** A draft lives up to 55 minutes against 60, and a poll up to 8 against 10. TG-02 lets button presses add time, so check the draft expiry when it is built.
- **A failed look-up and a missing task look the same to the caller.** Both drop the bot's reply, as today. Postgres is on the USB SSD while Redis is on the SD card, so a disconnected SSD would now cause this.
- **Two locks are held while a query runs:** the poll lock in `poll_response_handler.py` and the alert lock in `error_handling.py`. A long wait there delays every poll, or every message sent.
- **Not covered by Postgres alone.** A database change and a RabbitMQ message cannot be saved together. For example, `_finalise_poll()` deletes the poll before it sends the answer, so a crash in between loses that answer. This is the same today, and changing the order could send an answer twice instead.
- **Expired while the gateway was off.** A poll or draft that expires during a long stop is ignored at startup, so the user gets no closing message. Redis does the same.

**Clean-up thread for expired data (TG-15)**

**A new thread is needed in the gateway, and only there.** Redis deletes expired data itself, and Postgres does not. The thread keeps the tables small. It is not needed for correct behaviour, because every read already ignores expired rows.

| Data | Wiped by the thread | When |
|------|---------------------|------|
| `gateway_tasks` | Yes | 24 hours after creation |
| `gateway_drafts` | Yes | 1 hour after creation |
| `gateway_polls` | Yes | 10 minutes after creation or the last answer |
| `gateway_sessions` | No | Only a reset removes it. Wiping it would end a conversation |
| `gateway_persistent` | No | A single row, whose values are changed instead of deleted |
| `sanctuary_active_tasks` | No | An old row means unfinished work, which startup needs to find |
| `sanctuary_alert_throttle` | No | A single row, whose times are checked when read |

- 🟢 **Clean-up 1** Add a setting for how often it runs. `TASK_RESET_INTERVAL_SECONDS`, every hour by default, agreed on 2026-12-30.
- 🟢 **Clean-up 2** Write one function per table that deletes its expired rows through the adapter and returns how many were removed, so that each table keeps its queries in its own file. The thread logs the numbers. `clear_expired_task()` in `utils_postgres/user_task.py` is done and in use. `clear_expired_draft()` in `utils_postgres/user_draft.py` is also in use since 2026-12-30. Each is run separately, so a failure in one does not skip the other. `clear_expired_poll()` in `utils_postgres/user_poll.py` completed the list on 2026-12-30.
- 🟢 **Clean-up 3** Run it on its own thread, with start and stop functions like those of the pending-reset ceiling thread. It is in `utils_session/task_reset_handler.py`. It is separate from the ceiling thread so that a slow clean-up cannot delay a reset. An idle thread costs about 24 KB of memory and almost no CPU, measured on the Raspberry Pi.
- 🟢 **Clean-up 4** Start it after the leftover drafts, polls and resets have been processed. Stop it before the pool closes. The first run is one interval after startup.
- 🟢 **Clean-up 5** If a run fails, log it and try again at the next one. The thread must not end.
- 🟢 **Clean-up 6** Test that expired rows go, live rows stay, and a poll answered during the clean-up is kept. Done on 2026-12-30.

- A separate thread is proposed over reusing the ceiling thread, which runs every minute and has a different purpose. Reusing it would save a thread but tie the two together.
- Anything else you want wiped, such as sessions unused for a number of days, can be added as another rule here (TG-16).

**Plan: gateway stages**

The full plan is in `bot_sanctuary/CODE_TODO.md` section 20. The gateway takes part in these stages:
- **Stage 2, Postgres (TG-13, TG-14, TG-12).** The connection pool, shared login, queue and tables are done. Finish the key behaviours. Switch over with no open tasks and after the SSD passes its write test (`bot_sanctuary` BS-47), then remove Redis.
- **Stage 4, workspace (TG-11).** Create `workspace_id` once per chat and send it beside `session_id`.
- **Stage 7, reset.** The refresh command and its whitelist stay as they are. `bot_sanctuary` consolidates before it clears.

**Still open**
- 🟢 **P2 · BUILD** [TG-14] Create the tables at startup. Done on 2026-12-31. Five tables hold everything: sessions, tasks, drafts, polls and persistent. Of the 6 first planned, `gateway_pending_resets` and `gateway_alert_state` are not needed (steps 2.5 and 2.6), and `gateway_persistent` was added.
- 🟡 **P2 · BUILD** [TG-12] Write the 9 key behaviours, keeping the retry, locking and expiry of the Redis layer, then stop using Redis. The alert state moved on 2026-12-31. Redis is gone from the code, the deployment files and the documentation. The rebuilt image has been live since 2027-01-01 (step 3.9.4). The live test (`bot_sanctuary/CODE_TODO.md` section 20, step 6.2.3) and the open points in step 3 remain.
- 🟢 **P2 · BUILD** [TG-15] Add the clean-up thread for expired tasks, drafts and polls. Done on 2026-12-30.
- 🟢 **P2 · BUILD** Keep the pending-reset ceiling thread running after an error. Done on 2026-12-30. `_pending_reset_ceiling_loop()` logs the error and tries again on the next round. Before, one uncaught error stopped it until the gateway restarted, and the Postgres functions raise errors where the Redis ones handled their own.
- 🟢 **P2 · BUILD** [TG-21] Keep a message from `bot_sanctuary` when Postgres is away for more than a few seconds. Found and done on 2026-12-30.
  - The consumer tried a message 5 times (`Q_CONSUME_MAX_ATTEMPTS`) without a pause, about 10 seconds in total, and then dropped it. A lost `completed` left its task open for up to 24 hours, so a later reset waited its full hour.
  - `_process_when_connected()` in `utils_queue/queue.py` now keeps the message and tries again every 5 seconds (`DB_CONNECT_RETRY_DELAY_SECONDS`) until Postgres is back. You asked for the wait to be its own function. Any other error still counts towards the 5 attempts.
  - Putting the message back in the queue was rejected, because `completed` could then overtake a reply, and a waiting reset would drop that reply.
  - If the gateway stops or the channel closes during the wait, the message is not confirmed, so RabbitMQ delivers it again.
  - A closed consume channel is now reopened. Before, only a closed connection was, so the consumer stayed stuck until a restart.
  - Not covered: if Postgres is lost just after an error reply was sent, the task stays open until it expires (step 3.2.5).
- 🔴 **P3 · DECIDE** [TG-22] Whether a waiting reset should also be applied when its last open task expires. Only `completed`, `error`, a restart or the one-hour limit ends the wait today, so the user is asked to come back later for up to an hour. Found on 2026-12-30.
- 🔴 **P3 · DECIDE** [TG-16] Whether anything else should be wiped automatically, and after how long.
- 🔴 **P3 · DECIDE** Whether to copy existing sessions from Redis at the switch-over. Without a copy, each chat starts a new conversation once.
- 🔴 **P2 · BUILD** [TG-11] Create `workspace_id` and add it to every message that carries `session_id`.
- 🔴 **P3 · DECIDE** A command to erase a chat's notes and memory, and who may use it.
- 🔴 **P3 · DECIDE** Whether the reset notice ("let's start fresh") should change once the bot remembers after a reset.

---

## 16. Start-up and shutdown concerns from V-Project-Multimedia-Application

**Status:** 🟡 Ongoing

**In short:** Four start-up and shutdown concerns were already settled in `V-Project-Multimedia-Application`, but only its start-up retry was copied here on 2026-12-28. All four were completed on 2026-12-29. A related publish error found on the way is still open. The same work applies to `bot_sanctuary`.

| # | Concern | Status |
|---|---------|--------|
| 1 | A stop signal can freeze the application | 🟢 Closed |
| 2 | Connections close while the consumer still uses them | 🟢 Closed |
| 3 | An unexpected start-up error ends the application without a log entry or clean-up | 🟢 Closed |
| 4 | A dependency lost partway through start-up is not retried | 🟢 Closed |

**What was done (concern 1)**
- The signal handler only raises `ShutdownRequested`, and only for the first signal (`utilities/utilities.py`).
- `main()` catches it around start-up and the wait, ignores later signals, logs the one received, sets the shutdown event and terminates.

**What was done (concern 2, TG-17)**
- `stop_queue_consumer()` waits up to `Q_CONSUMER_STOP_TIMEOUT` (10 seconds) for the consumer to finish its current message. Connections are closed after that.
- A connection that fails to close is logged, and the remaining clean-up continues.
- Docker's stop time is 20 seconds in `compose.dev.yml` and in this service's `setup.sh`.

**What was done (concern 3, TG-18)**
- `initialise_application()` catches any unexpected error, logs it as critical with its traceback, sets the shutdown event and returns `False`. `main()` then terminates as in a normal stop.

**What was done (concern 4, TG-19)**
- `_run_startup_steps()` runs the steps that follow the first connection. If Postgres or RabbitMQ is lost during one, it waits 5 seconds and repeats that step, without a limit.

**Behaviour**
- A stop is acted on at once, even during start-up. It can interrupt start-up at any point, with the same result as a crash there.
- A signal in the moment just before the main thread starts waiting may be noticed only when Docker ends the container. That project accepted the same limit.
- A message being handled is finished and acknowledged before the connections close. If it takes longer than the wait, shutdown continues and RabbitMQ delivers it again after the restart.
- After an unexpected start-up error the application exits with code 0. Docker Compose still restarts it, so a lasting fault keeps restarting it. The standalone `setup.sh` has no restart policy, so there the container stays stopped.
- An error before logging is ready, such as a folder that cannot be created, appears only in the container output.
- The Telegram polling thread is not waited for, because one request can last 40 seconds. Telegram sends an unconfirmed update again.

**Why**
- The handler used to log and set the event. Setting it needs a lock that the main thread may already hold, so the application could wait for itself until Docker ended it.
- Setting the event before logging was rejected in that project, because it still froze.
- The consumer used to be told to stop without being waited for, so a message could be cut off halfway and handled twice.
- Docker's default of 10 seconds is shorter than the waits inside the application.
- A start-up error used to appear only in the container output, not in the log file, and nothing was closed.
- Only the failed step is repeated, unlike in that project, which repeats the whole setup. Repeating everything could close a new poll as if it were left over from the last run.
- The second check of the consumer in that project was left out, because the wait already covers it.

**Still open**
- 🔴 **P2 · BUILD** [TG-20] If the RabbitMQ container is stopped while the application runs, its host name cannot be found. `queue_push_task()` does not catch that error (`socket.gaierror`), so the publish fails at once instead of being retried. Found while working on concern 4 and left out because it is outside it.

---

## 17. "Gather thoughts" command

**Status:** 🟡 Ongoing

**In short:** Any allowed user can send "<bot's name> gather thoughts" to have their own conversation summarised and then carry on. Both sides are built (`bot_sanctuary/CODE_TODO.md` section 22), and the command works on the live bot.

**What was done (2026-12-31)**
- `_is_summarise_command()` in `gateway_inbound.py` recognises the phrase, and `_handle_update()` then sends a `session_compact_request`.
- The comparison moved from `_is_reset_command()` into `_matches_command()`, which both commands use. "Refresh yourself" is recognised exactly as before.
- `_handle_reset_command()` became `_handle_system_command()`, and `push_session_clear_request()` became `push_system_command()`. Both take the command, so a reset and a summary share the same task creation and failure handling.
- The command is a `SystemCommand` from `config.py`, not a string, as you asked. The value of `RESET` and `SUMMARY` is the message type sent, `session_clear_request` and `session_compact_request`.

**Behaviour**
- The message must match the whole phrase, ignoring case and extra spaces.
- It works in every allowed chat, without an administrator check, and also while a draft is waiting. The draft is kept and still waits for its instruction. The command is not recognised in a caption.

**Why**
- You asked for the command to work whether or not a draft is waiting, so it is checked before the draft, unlike "refresh yourself".
- One shared comparison keeps both commands consistent, including the handling of stray spaces in the configured bot name (CCR-024).
- The conversation is summarised, not cleared, so the rule that no chat can reset only itself (section 1) still holds.

**Still open**
- 🟡 **P2 · TEST** [TG-23] Test the command on the live bot while a draft is waiting, and from a chat that is not an administrator's. It worked on 2026-12-31 as a normal message.

---

## 18. "/help" command

**Status:** 🟡 Ongoing

**In short:** Any allowed user can send "/help" to get one button for each command they can use. Pressing a button sends that command.

**What was done (2027-01-01)**
- The text of all three commands moved to `config.py` as `COMMAND_HELP`, `COMMAND_RESET` and `COMMAND_SUMMARY`. They are fixed text, not environment variables. `_matches_command()` now compares against the full command.
- `_is_help_command()` recognises the command, `_get_available_commands()` lists what the chat can use, and `_handle_help_command()` sends the buttons.

**Behaviour**
- The message must be "/help" and nothing else, ignoring case and surrounding spaces. Anything longer is treated as normal text.
- Every allowed chat sees "gather thoughts". Only a chat in `SESSION_RESET_ALLOWED_CHAT_IDS` sees "refresh yourself".
- It works while a draft is waiting, and the draft is kept. "Refresh yourself" is then left out, because its text would be taken as the draft's instruction (section 1).
- The gateway answers by itself. No task is created, and nothing is sent to `bot_sanctuary`.

**Why**
- The buttons are a Telegram reply keyboard, which sends the button's text as the user's own message, as you asked. A press is therefore handled as if it had been typed, and the permission is checked again when it arrives.
- Inline buttons, as used for drafts (section 4), were not chosen. They do not post a message in the chat, would need their own handling for each command, and stop working after an hour or a restart.

**Still open**
- 🔴 **P2 · TEST** [TG-24] Test "/help" on the live bot, from an administrator's chat and from another chat, and press each button. Refreshing clears every chat. Tested so far only with Telegram, PostgreSQL and RabbitMQ replaced by stubs.
