# TODO Record for Bot Sanctuary

Summarises what has been built in `bot_sanctuary`, how it behaves, why it behaves that way, and what is still open. `bot_sanctuary` consumes messages from `telegram_gateway` over RabbitMQ, runs each chat session through an LLM, and publishes the reply.

Condensed on 2026-12-28 from a longer record. Obsolete items were removed, and doubtful ones were checked against the code first. The full earlier text, including every rejected alternative, is in git at commit `15e1d35`. Section numbers and IDs are kept stable because code comments and `telegram_gateway/CODE_TODO.md` refer to them, so IDs have gaps and are never reused.

**Status key:** 🟢 Closed = finished. 🟡 Ongoing = partly done, work remains. 🔴 Open = not started or undecided.

**Priority key:** **P1** = do next, because other work waits on it. **P2** = should be done soon. **P3** = optional, or whenever convenient.

**Action key:** **DECIDE** = needs your decision. **BUILD** = implementation work. **TEST** = verify, change nothing unless it fails. **CHECK** = confirm a fact. **DOC** = documentation only.

| # | Topic | Status | Next step |
|---|-------|--------|-----------|
| 1 | Container and runtime | 🟡 Ongoing | Verify the x86_64 build (BS-19) |
| 2 | Authentication and provider credentials | 🟢 Closed | None |
| 3 | RabbitMQ and threading model | 🟢 Closed | None |
| 4 | Error handling and alerting (SMTP) | 🟡 Ongoing | Optional items only |
| 5 | Agent "Call" model | 🟡 Ongoing | Wire the four specialised Calls (BS-04) |
| 6 | Workspace and repository access | 🟡 Ongoing | Read-only code tools (BS-06) |
| 7 | Provider-unavailable errors | 🔴 Open | Decide the error type (BS-18) |
| 8 | Global session clear and `bot_started` | 🟡 Ongoing | Publish backstop (BS-09) |
| 9 | Timed reset, timezone and central time | 🟢 Closed | None |
| 10 | Claude client clean-up after a timeout | 🟡 Ongoing | Optional items only |
| 11 | Token-usage cost review | 🟡 Ongoing | Measure usage (BS-11) |
| 12 | Non-text payload fields | 🟡 Ongoing | Read media fields (BS-03, section 19) |
| 13 | Persona and library-file loading | 🟡 Ongoing | Verify the Claude API path (BS-12) |
| 14 | Claude API-path timeout | 🟢 Closed | None |
| 15 | Qwen interface | 🟡 Ongoing | Optional items only |
| 16 | DeepSeek interface | 🟡 Ongoing | One real call (BS-15) |
| 17 | API retry and billing errors | 🟡 Ongoing | Claude billing (BS-16) |
| 18 | Codex interface | 🟡 Ongoing | Optional items only |
| 19 | Media attachments | 🟡 Ongoing | Test the download layer (BS-21) |
| 20 | Persistent sessions, workspace and memory | 🟡 Ongoing | Test the live bot without Redis (BS-39), approve the rest (BS-33) |
| 21 | Start-up and shutdown concerns | 🟡 Ongoing | Publish retry (BS-54) |
| 22 | Session compaction ("gather thoughts") | 🟡 Ongoing | Measure a long chat (BS-55) |

**Action list: P1 and P2 items, highest priority first.**

| ID | Pri | Action | What | § |
|----|-----|--------|------|---|
| BS-33 | P1 | DECIDE | Approve the rest of the rewrite plan and its open decisions | 20 |
| BS-03 | P2 | BUILD | Umbrella for reading media fields (BS-21 to BS-32) | 12, 19 |
| BS-04 | P2 | BUILD | Wire the four specialised Calls to `handle(prompt, session_dir, coding_allowed)` | 5 |
| BS-06 | P2 | BUILD | Read-only code tools for a pulled repository (blocked by BS-04) | 6 |
| BS-07 | P2 | DECIDE | What to do when a pulled repository was force-pushed | 6 |
| BS-08 | P2 | DOC, TEST | Document the git setup in `README.md` and add tests | 6 |
| BS-09 | P2 | BUILD | Backstop for a failed accept or reject publish | 8 |
| BS-11 | P2 | TEST | Measure token usage after the fixes | 11 |
| BS-12 | P2 | TEST | Verify persona, tools and model on the Claude API path | 13 |
| BS-15 | P2 | TEST | One real DeepSeek chat call | 16 |
| BS-16 | P2 | BUILD | Report Claude's `billing_error` as `billing_exhausted` | 17 |
| BS-17 | P2 | TEST | Retry and billing behaviour, stubbed and on a real account | 17 |
| BS-18 | P2 | DECIDE | A distinct "provider unavailable" error | 7 |
| BS-19 | P2 | TEST | Build and verify the image on x86_64 | 1 |
| BS-21 | P2 | TEST | Media phase 1: test the download layer | 19 |
| BS-22 | P2 | BUILD | Media phase 2: collect media per turn (blocked by BS-21) | 19 |
| BS-23 | P2 | BUILD | Media phase 3: failure handling (blocked by BS-22) | 19 |
| BS-24 | P2 | BUILD | Media phase 4a: carry attachments to the providers (blocked by BS-22) | 19 |
| BS-25 | P2 | BUILD | Media phase 4b: Claude (blocked by BS-24) | 19 |
| BS-26 | P2 | BUILD | Media phase 4c: Qwen (blocked by BS-24, BS-32) | 19 |
| BS-27 | P2 | BUILD | Media phase 4d: Codex (blocked by BS-24) | 19 |
| BS-28 | P2 | BUILD | Media phase 4e: DeepSeek (blocked by BS-24) | 19 |
| BS-29 | P2 | BUILD | Media phase 5: content safety (blocked by BS-21) | 19 |
| BS-30 | P2 | TEST, DOC | Media phase 6: tests and documentation | 19 |
| BS-31 | P2 | DECIDE | Video handling per provider | 19 |
| BS-32 | P2 | CHECK | Qwen's media input schema | 19 |
| BS-46 | P2 | TEST | Trial the note tools on the installed Claude SDK (blocked by BS-33) | 20 |
| BS-39 | P2 | BUILD | Test the live bot after the switch-over, then delete the Redis data folder | 20 |
| BS-47 | P2 | TEST | Write test of the SSD, and a real reboot with Postgres on it | 20 |
| BS-40 | P2 | BUILD | Sessions and unfinished tasks survive a restart (blocked by BS-39 and BS-33) | 20 |
| BS-41 | P2 | BUILD | Per-chat workspace, notes and memory (blocked by BS-40 and BS-46, and by TG-11) | 20 |
| BS-42 | P2 | BUILD | Daily summary and consolidation (blocked by BS-41) | 20 |
| BS-43 | P2 | BUILD | Store media in the workspace with a 100 GB limit (blocked by BS-41) | 20 |
| BS-44 | P2 | BUILD | Make both resets consolidate first (blocked by BS-42) | 20 |
| BS-45 | P2 | TEST, DOC | Tests and documentation for the rewrite | 20 |
| BS-54 | P2 | BUILD | Retry a publish when RabbitMQ's host name cannot be found | 21 |
| BS-55 | P2 | TEST | The tokens that compacting a long chat saves | 22 |

P3 items are listed only in their own sections.

---

## 1. Container and runtime

**Status:** 🟡 Ongoing

**What was done**
- One `python:3.12.4-slim` image runs the application, for both dev and prod Dockerfiles.
- The native `claude` CLI is installed for the application user. `claude-agent-sdk` is pinned at 0.2.199 since 2026-12-31. It was 0.2.152 before. The new version was confirmed in the running container the same day (BS-56).
- 0.2.199 was tried in a temporary folder in the container before the change. The application's code ran on it unchanged, including a compaction, with RabbitMQ and Redis replaced by stand-ins.

**Behaviour**
- The application talks to Claude through the SDK. The CLI is for administrator use, such as `claude setup-token`.
- `bot_directory/claude` is mounted to `~/.claude`, so that an administrator's login survives a container being recreated. On 2026-12-31 the folder was found empty and owned by `root`, so the application cannot write to it. No script created it, so Docker most likely did, as `root`. Since 2027-01-01, `bs_set_bot_directory_owner()` in `bot_sanctuary/setup.sh` creates the folder if it is missing and gives it to UID and GID 1000, the container's user. It runs each time either `setup.sh` starts the dev container, and uses `sudo` only when something has the wrong owner. Starting Compose by hand skips it. The live folder was confirmed writable the same day, and OAuth chats are saved there (section 20, BS-40).
- `libraries/claude/chat.json` asks for `sonnet`, so the SDK version decides the model. It was Sonnet 5 on 0.2.152 and is Sonnet 5.5 on 0.2.199.
- Codex, DeepSeek and Qwen are called over REST and need no CLI.
- In the dev deployment, cloned repositories have their own volume at `sanctuary/repositories/` under `CHATBOT_DATA_PATH` (`/mnt/rpi_pool/applications/ai_bots`). Each service has a log volume, at `sanctuary/` and `gateway/` under `CHATBOT_LOGS_PATH` (`/mnt/rpi_pool/applications/ai_bots/logs`). Sessions and Git SSH keys stay in the repository's `data` folder. The gateway has no data volume because it only writes logs. Notes and images will also go under `sanctuary/` once they are built (section 20). The root `setup.sh` creates the folders, owned by the user who ran it, even through `sudo`. The standalone `setup.sh` in each service still uses the `data` folder in the repository for everything.

**Why**
- The native installer avoids adding Node and picks the right build for the host. Installing it as the application user lets the app and `docker exec` share one installation.
- SDK 0.2.199 was chosen because it includes Claude Code 2.1.352, the version Anthropic marks as stable. The latest, 0.2.205, also passed the compaction test, but it was a week old and moves `sonnet` to the newly released Sonnet 5.6.

**Still open**
- 🟢 **P2 · TEST** [BS-56] Rebuild with SDK 0.2.199, then test a normal chat and a web search on the live bot. Both worked on 2026-12-31. A question about gold and DBS used 3 searches and 23,920 tokens. A similar one on 0.2.152 used 8 searches, 3 of them meaningless, and 94,790 tokens.
- 🔴 **P2 · TEST** [BS-19] Build the image on x86_64 and confirm that the SDK and CLI include real binaries. The Raspberry Pi (arm64) build is in use.

---

## 2. Authentication and provider credentials

**Status:** 🟢 Closed

**What was done**
- Each provider has its own access type and token (`LLM_<PROVIDER>_ACCESS_TYPE`, `LLM_<PROVIDER>_TOKEN`). Each Call can choose its own provider, falling back to `LLM_CHAT_TYPE`.
- `agent_interface.query_llm()` routes a prompt to the chosen provider. `test_llm_tokens()` checks every configured token at startup.

**Behaviour**
- An administrator runs `claude setup-token` once and puts the token in `config.ini`. Claude supports `OAUTH` and `API`. The other three accept an API key only, and their OAuth functions log "not supported".
- A provider without a token is skipped.

**Why**
- `setup-token` gives a long-lived token that needs no refresh, which suits a headless machine.
- Direct REST calls through the standard library avoid adding a dependency per provider.

---

## 3. RabbitMQ and threading model

**Status:** 🟢 Closed

**What was done**
- One consumer thread reads the inbound queue and routes by `session_id` to a long-lived `SessionWorker` thread. Each worker has its own inbox and publish connection.
- Active tasks are recorded in Postgres (Redis until 2026-12-31) so that work left behind by a crash can be found at startup.

**Behaviour**
- A session handles one turn at a time, in arrival order. Messages already waiting are combined into one turn. Every task except the last is closed silently, and the last one receives the reply.
- A message is acknowledged once it is in the worker's inbox. A full inbox (100 by default) rejects the newest message, which is retried a limited number of times.
- Workers stop in three ways: `stop()` abandons queued work, `shutdown()` finishes it, and `retire()` finishes it and then clears the session.
- Session directories are kept across a restart. Until 2027-01-01 every startup deleted them all, and any unfinished task triggered a `session_reset` (section 20, BS-40).

**Why**
- A `pika` connection belongs to one thread, so sharing one between workers is unsafe.
- Combining messages when they are read adds no delay to a single message. A waiting period in the gateway would have delayed every message.
- Dropping the newest message when an inbox is full avoids blocking the one consumer that serves every session.
- `retire()` lets the current turn finish, because clearing files during a turn caused a race.

---

## 4. Error handling and alerting (SMTP)

**Status:** 🟡 Ongoing

**What was done**
- `smtp_handler.py` sends email and has a manual test command.
- `gateway_alert` and `gateway_recover` from the gateway are handled, with a limit on emails stored in Postgres (Redis until 2026-12-31).

**Behaviour**
- Every alert is logged and counted. At most one email is sent per `GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS` (24 hours by default). A failed email does not start the cooldown, so the next alert tries again.
- `gateway_recover` clears the limit, so a new incident is reported straight away.
- If Postgres is unavailable, the email is sent anyway.

**Why**
- An alert means Telegram is unreachable, so it is sent by email instead.
- Sending too many alerts was judged less harmful than sending none.
- The cooldown is a fixed window. A window renewed by each alert would never end while alerts kept arriving.

**Still open**
- 🔴 **P3 · BUILD** Move email and database calls off the consumer thread.

---

## 5. Agent "Call" model

**Status:** 🟡 Ongoing

**What was done**
- Five Calls exist: Chat, Architect, Coder, Review and Documentation. Every turn enters at Chat, and handoffs go through a per-session dispatch queue.
- Reply tools (text, poll, image and others) are described to the LLM as JSON, then checked before anything is sent.
- Claude OAuth sessions use one persistent client per session.
- Phase 6 is done: `coding_allowed` is enforced in `message_dissect()`.
- `allowed_tools` is set on both Claude paths, so the tools listed in `chat.json` (`WebSearch` and `WebFetch`) are approved.

**Behaviour**
- The LLM answers with one JSON object: a reply or a handoff. An invalid answer goes back to the same Call with the reason. `CALL_MAX_HOPS` (5) limits handoffs and corrections together.
- A chat without `coding_allowed` stays on Chat. A handoff it attempts is turned into a correction.
- A poll, or a text with buttons, keeps its task open until the user answers.
- `session_reset` and `bot_started` are not offered as tools, so an LLM cannot clear sessions.

**Why**
- Prompted JSON works the same way for all four providers, unlike each provider's native tool calling.
- One place (`message_dissect()`) judges replies, so correction rules are not repeated in every Call.
- Chat has no file access, which makes the Chat-only tier a real boundary.
- `bypassPermissions` was rejected because it would also approve shell and file-writing tools.

**Still open**
- 🔴 **P2 · BUILD** [BS-04] Wire Architect, Coder, Review and Documentation: accept `session_dir` and `coding_allowed`, and write their personas and library files. Chat is the only Call wired so far.
- 🔴 **P3 · BUILD** Phase 5: native tool calling per provider, if the JSON approach proves unreliable.
- 🔴 **P3 · BUILD** Phase 7: structured logs for a handoff chain and a manual test command.
- 🔴 **P3 · CHECK** The persona reads as cold rather than quietly introverted. Not diagnosed.
- 🔴 **P3 · DOC** `README.md` still says there is no access-tier enforcement and that the LLM cannot choose a reply tool. Both are out of date.

---

## 6. Workspace and repository access

**Status:** 🟡 Ongoing

**What was done**
- Phase 1: a persistent repository folder, `data/repositories/<domain>/<repository>`.
- Phase 2: a chat with `coding_allowed` can send a Gitea or GitHub URL to clone or update a repository. This is implemented in `git_hosts.py` and `repository_pull.py`.

**Behaviour**
- A pull needs a trigger word ("pull", "clone" or "fetch") and a domain listed in `GIT_HOSTS`. It is decided by code and not by the LLM.
- "clone" on an existing repository changes nothing. "pull" or "fetch" updates it with `git pull --ff-only`.
- SSH or HTTPS follows the URL. Plain `http://` is refused. A different repository with the same name is refused rather than overwritten.
- One deploy key per domain is generated at startup. The administrator adds the logged public key to the git host.
- Nothing can read a pulled repository yet, and nothing can push.

**Why**
- A trigger word is required so that ordinary links are not treated as pull requests.
- The agents never see git credentials. Only fixed startup and pull code uses them.
- Code tools must work for all four providers, so they will be generic rather than Claude's own.
- Review will happen in a separate system with its own interface, not through Telegram buttons.

**Still open**
- 🔴 **P2 · BUILD** [BS-06] Phase 3: read-only tools to list and read files, for the four specialised Calls. Needs a decision on which repositories a turn can see. Blocked by BS-04.
- 🔴 **P2 · DECIDE** [BS-07] A force-pushed remote makes the update fail. Proposed: reset to the remote only when there are no local changes or commits, otherwise refuse clearly.
- 🔴 **P2 · DOC, TEST** [BS-08] `README.md` does not cover `GIT_HOSTS`, `data/git_ssh/` or registering the deploy key, and there are no automated tests.
- 🔴 **P3 · BUILD** Phase 5: write tools and pushing a `bot/<task_id>` branch, only after a positive review.
- 🔴 **P3 · BUILD** Phase 6: run tests in a sandbox, after write access exists.
- 🔴 **P3 · DECIDE** Phase 4: the contract with the review system, once that system exists.
- 🔴 **P3 · BUILD** Log one clear error when `ssh-keygen` is missing, and rebuild a missing `ssh_config`.

---

## 7. Provider-unavailable errors

**Status:** 🔴 Open

**Behaviour today**
- An exhausted balance is reported separately for Codex, DeepSeek and Qwen (section 17). Every other provider failure reaches the user as the general `call_pipeline_unavailable`.

**Still open**
- 🔴 **P2 · DECIDE** [BS-18] Whether to add a distinct "provider unavailable" error, and whether to pause a provider after its quota runs out. Claude's rate-limit and authentication errors would first need checking against SDK 0.2.199.

---

## 8. Global session clear and `bot_started`

**Status:** 🟡 Ongoing

**What was done**
- `session_clear_request` from an administrator is accepted or rejected here, then every session is retired.
- `bot_started` is published on every startup.

**Behaviour**
- On acceptance, one `session_reset` is published straight away, then every worker finishes its queue and clears itself.
- A second request during a running clear is rejected with an error message, so the administrator knows why nothing happened.
- `bot_started` lets the gateway finish any reset it was still holding.

**Why**
- Publishing before clearing lets both services work in parallel.
- Sessions finish their current turn because the gateway waits for that reply before it resets the chat.
- The set of sessions still retiring is also the "in progress" signal, so two flags can never disagree.
- An interrupted clear is not resumed, because `bot_started` already tells the gateway what it needs.

**Still open**
- 🔴 **P2 · BUILD** [BS-09] Add a fallback that closes the administrator's task when the accept or reject message cannot be published.
- 🔴 **P3 · BUILD** Let a session retire even while messages keep arriving without a pause.
- 🔴 **P3 · TEST** Finishing the current turn during a clear has not been confirmed with a long real turn.

---

## 9. Timed reset, timezone and central time

**Status:** 🟢 Closed

**What was done**
- An optional daily reset at `SESSION_RESET_TIME`, a shared `TZ` setting, and one shared clock helper (`application_time()`) in each service.

**Behaviour**
- When the setting is empty, no timed reset runs. When set, it clears every session daily, using the same process as section 8. It is skipped if a clear is already running.
- It accepts "13:00" or "1:00pm". Both "12:00am" and "12:00pm" mean noon by your instruction, so midnight is written "00:00".
- An invalid `TZ` falls back to UTC instead of stopping the application.

**Why**
- Only this service may start a scheduled reset. An early version in the gateway broke that rule and was removed.

---

## 10. Claude client clean-up after a timeout

**Status:** 🟡 Ongoing

**What was done**
- A timed-out turn now removes the session's persistent Claude client. `AGENT_QUERY_TIMEOUT_SECONDS` was raised from 120 to 900.

**Behaviour**
- The next message starts a new client instead of waiting behind the abandoned one. The abandoned call may still finish in the background.

**Why**
- On 2026-09-16 a turn made 12 web searches in a row and reached the 120-second limit. The leftover client could have blocked the next turn as well.

**Still open**
- 🔴 **P3 · TEST** Not confirmed with a real repeated timeout.

---

## 11. Token-usage cost review

**Status:** 🟡 Ongoing

**What was done**
- Traced why about 13% of the plan was used between 06:59 and 09:30 on 2026-09-16, and fixed failed replies being retried and then lost (`telegram_gateway/CODE_TODO.md` section 12).

**Behaviour**
- Every reply re-reads the whole session. Cached reads rose from about 3,500 to 56,000 tokens in two and a half hours. Only a reset stops this growth today.

**Why**
- A limit on the number of tool steps was rejected, because it could leave a genuine multi-step question unanswered.
- The daily consolidation in section 20 is now the intended fix, replacing the idea of a reset after idle time.

**Still open**
- 🔴 **P2 · TEST** [BS-11] Measure usage after the fixes to confirm the expected drop.

---

## 12. Non-text payload fields

**Status:** 🟡 Ongoing

**What was done**
- `_extract_item_text()` turns a button press, poll answer or failed-delivery notice into text for the LLM.

**Behaviour**
- These events used to produce a blank prompt. The LLM now sees what happened and can respond or correct its reply.
- A poll answer is given as option numbers, and the LLM relies on the conversation to know what they mean.

**Why**
- The gateway keeps no link back to the poll question, so option numbers are all it can send.

**Still open**
- 🔴 **P2 · BUILD** [BS-03] `image_url`, `video_url` and `file_url` are still ignored. See section 19.

---

## 13. Persona and library-file loading

**Status:** 🟡 Ongoing

**What was done**
- Persona text moved to `libraries/persona/<call>.md`, shared by all providers. Each provider's JSON file holds its model and tools.
- `agent_persona.py` loads both.

**Behaviour**
- Each provider loads its persona and model just before querying, so an edit takes effect on the next turn. The persistent Claude client reconnects when its file changes.
- An empty library file means "not written yet" and is not an error.

**Why**
- One shared persona keeps the character the same across providers.
- The persona goes through each provider's own system-prompt field, because adding it to every message cost more and prevented caching.

**Still open**
- 🔴 **P2 · TEST** [BS-12] Confirm on the Claude API path that the persona, tools and model reach the SDK.
- 🔴 **P3 · BUILD** Let the persistent Claude client load any Call's persona. It loads only Chat's today. Goes with BS-04.
- 🔴 **P3 · DECIDE** Remove the unused `load_persona()` call in `chat_call.py`, and choose one style for resolving personas across providers.

---

## 14. Claude API-path timeout

**Status:** 🟢 Closed

**What was done**
- The one-shot Claude path now has the same time limit as the persistent one.

**Behaviour**
- A turn that runs too long is dropped, logged, and reported as a general failure. Its session marker is not updated.

**Why**
- Without a limit, a stuck process could block a session forever. You asked for the API path to behave like OAuth, so no separate timeout error was added.

---

## 15. Qwen interface

**Status:** 🟡 Ongoing

**What was done**
- Qwen uses the Responses API, takes its model from its library file, and has retry and billing handling.

**Behaviour**
- Conversations continue through `previous_response_id`, saved in the session directory and trusted for `QWEN_SESSION_TTL_DAYS` (2). If Qwen rejects the ID, the call is retried once as a new conversation.
- The persona is sent on every call.

**Why**
- Qwen does not carry instructions forward, so sending the persona only once would silently lose it.
- The local limit is shorter than Qwen's own 7 days, so an old conversation is never relied on.

**Still open**
- 🔴 **P3 · TEST** Nothing here has run against a real account, including how a rejected ID is recognised.
- 🔴 **P3 · DECIDE** Tools: Qwen needs the application to run each tool call and return the result. Section 20 needs this for notes.
- 🔴 **P3 · BUILD** Handle a corrupt marker file by starting a new conversation.

---

## 16. DeepSeek interface

**Status:** 🟡 Ongoing

**What was done**
- A discontinued model name was replaced. The model and reasoning effort come from the library file.
- Conversations are kept in a local transcript with size and age limits. Usage and incomplete replies are logged.

**Behaviour**
- The full transcript is sent on every call. The oldest turns are dropped above `DEEPSEEK_TRANSCRIPT_MAX_BYTES` (200,000), and the file expires after `DEEPSEEK_SESSION_TTL_DAYS` (2).
- If DeepSeek says the conversation is too long, the older half is dropped and the call is retried once.

**Why**
- DeepSeek stores no conversation, so this application has to.
- The size limit uses bytes as a simple stand-in for tokens.

**Still open**
- 🔴 **P2 · TEST** [BS-15] Run one real chat call to confirm that reasoning effort is honoured and to see how long it takes. The startup check does not cover this.
- 🔴 **P3 · BUILD** Retry a reply cut off during download, as Codex and Qwen do.
- 🔴 **P3 · DECIDE** Each stored message includes about 1.3 KB of tool instructions, which fills the transcript faster.
- 🔴 **P3 · DECIDE** Tools, as for Qwen (section 15).

---

## 17. API retry and billing errors

**Status:** 🟡 Ongoing

**What was done**
- `api_retry.py` retries temporary failures for Codex, DeepSeek and Qwen.
- An exhausted balance is reported to the user as `billing_exhausted`.

**Behaviour**
- Server and connection errors are retried with increasing delays, up to `API_RETRY_MAX_ATTEMPTS` (3) and within a total time budget. Timeouts and permanent errors are not retried.
- Rate limits (HTTP 429) are retried for Codex and DeepSeek, but not for Qwen, whose limits do not clear within a few seconds.
- Billing failures are never retried. The provider's own message goes to the log only.

**Why**
- Retrying a timeout would multiply an already long wait.
- `billing_exhausted` is separate from the gateway's "taking a nap" message, because an empty balance has no known recovery time.
- You asked for no new error handler, so billing uses the existing error reply.

**Still open**
- 🔴 **P2 · BUILD** [BS-16] Detect Claude's billing error by reading the SDK's `AssistantMessage.error`.
- 🔴 **P2 · TEST** [BS-17] Test the retry rules with stubbed responses, and confirm the billing signals on a real account.
- 🔴 **P3 · CHECK** Whether the Claude SDK returns some API errors as ordinary text, which would cause repeated corrections.
- 🔴 **P3 · DOC** `README.md` does not mention `billing_exhausted`.
- The user-facing message and button are tracked in `telegram_gateway/CODE_TODO.md` section 13 (TG-07, TG-10).

---

## 18. Codex interface

**Status:** 🟡 Ongoing

**What was done**
- Rebuilt on 2026-09-23 to call OpenAI's Responses API directly. The earlier version ran the `codex` command-line tool.

**Behaviour**
- Codex works like Qwen: API key only, conversation continued through `previous_response_id`, a 2-day local limit, retry, billing handling and usage logging.
- The model and reasoning effort come from `libraries/codex/chat.json`.

**Why**
- Running the tool exposed the bot's other secrets to commands started by the model, and needed a separate login. A direct call avoids both.

**Still open**
- 🔴 **P3 · TEST** Nothing here has run against a real account, including the model name and accepted effort levels.

---

## 19. Media attachments

**Status:** 🟡 Ongoing

**What was done**
- Phase 1: `media_download.py` downloads an image, video or file safely. Nothing calls it yet, and it has not been tested.

**Behaviour**
- Today the LLM receives the caption but never the media.
- Once connected, the downloader accepts only approved hosts and file extensions, up to 20 MB, and refuses redirects. A failure returns nothing rather than raising an error.

**Why**
- The media URL contains the Telegram bot token, so it is never logged and never sent to another host.
- The URL is only guaranteed for about an hour, so media has to be downloaded rather than linked.
- All four providers are in scope. DeepSeek accepts text only, so it must say that it cannot view the attachment.

**Still open**
- 🔴 **P2 · TEST** [BS-21] Phase 1: test size limits, retries, refused redirects and hosts, safe file names, and that no URL is logged.
- 🔴 **P2 · BUILD** [BS-22] Phase 2: download each message's media in `_process_batch()` and attach it to the turn.
- 🔴 **P2 · BUILD** [BS-23] Phase 3: if a download fails, still run the turn and tell the LLM that the attachment is missing.
- 🔴 **P2 · BUILD** [BS-24] Phase 4a: pass attachments through the dispatcher and Calls to each provider. The specialised Calls need BS-04 first.
- 🔴 **P2 · BUILD** [BS-25] Phase 4b, Claude: files sit outside Claude's working directory, so decide how it opens them.
- 🔴 **P2 · BUILD** [BS-26] Phase 4c, Qwen: send media in the request, once BS-32 confirms the format.
- 🔴 **P2 · BUILD** [BS-27] Phase 4d, Codex: send images as `input_image`. Check the file types and limits for `input_file`.
- 🔴 **P2 · BUILD** [BS-28] Phase 4e, DeepSeek: reply that it cannot view the attachment.
- 🔴 **P2 · BUILD** [BS-29] Phase 5: check the real content type, never run a downloaded file, and treat text inside files as data rather than instructions. Storage limits moved to BS-43.
- 🔴 **P2 · TEST, DOC** [BS-30] Phase 6: tests and documentation, then close BS-03.
- 🔴 **P2 · DECIDE** [BS-31] Video: DeepSeek cannot view it, and Codex has no documented support. Claude and Qwen are unchecked. Either say so or send a few still frames, which needs `ffmpeg`.
- 🔴 **P2 · CHECK** [BS-32] Qwen's request format, size limits and supporting model for media.

---

## 20. Persistent sessions, workspace and memory

**Status:** 🟡 Ongoing

**In short:** You set a new direction on 2026-12-28. It replaces the earlier long-term memory plan (BS-34 to BS-38). The Postgres container and each service's connection to it are built, but no state is stored there yet. On 2026-12-29 you decided that Postgres is the source of truth and that state must survive a crash, which approves stage 2. The rest of the plan is waiting for your approval.

**What was asked for**
- Replace Redis with Postgres, as the source of truth.
- Send every query through a queue adapter, so that queries wait when 20 connections are in use and callers need no extra code.
- Keep sessions after a crash.
- Summarise and consolidate sessions every day.
- Give the bot its own workspace and keep it within that workspace.
- Let the bot write its own notes. Memory holds only the important points, and the bot looks up the rest in its notes.
- Store images in the workspace, up to 100 GB per user or chat, removing old images to make room.
- Keep "<bot's name> refresh yourself", and the timed reset when `SESSION_RESET_TIME` is not empty.
- Telegram categories (topics) were considered and removed from scope at your request.

**What was done (Postgres, 2026-12-28)**
- `compose.dev.yml` runs `postgres:18.6` with its data in `postgres/` under `CHATBOT_DATA_PATH`. No port is published.
- Both services share one database and one login, as in `V-Project-Multimedia-Application`. A login and schema per service was built first and removed the same day at your request, so both services' tables will share the `public` schema and need distinct names. The login is created only on the first start, while the data folder is empty, so changing it in `config.ini` later has no effect on the database.
- Each service has a connection pool in `utils_postgres/database.py`, opened at startup and closed at shutdown.
- The start-up behaviour follows decisions already settled in `V-Project-Multimedia-Application`:
  - RabbitMQ and Postgres only set the start order in Compose. Waiting for them to be healthy could make Compose give up on a slow boot and never create the bots.
  - Each service retries both without a limit, every 5 seconds, and a stop request ends the wait. A wrong password is also retried, with its own log message.
  - A connection attempt is limited to 10 seconds. Connections are checked before use, and broken ones are discarded.
  - Postgres and RabbitMQ have `oom_score_adj: -500`, so the kernel stops other processes first when memory runs out.
- Redis had to be healthy before the bots were created, because the gateway tried it only once (`telegram_gateway/CODE_TODO.md` section 5). Neither service waits for it since 2026-12-31.
- Not copied from that project: `restart: always` (this one uses `unless-stopped`), and using the username as the password.
- Tested in a separate Compose project: start-up with each dependency missing, a Postgres restart, a wrong password, a stop while waiting, both services on the shared login, and data surviving `down --volumes`. It has run in the live deployment since the evening of 2026-12-28, and both services connected to Postgres there.

**Behaviour today**
- Session directories are kept across a restart, so each chat continues where it stopped. Until 2027-01-01 every startup deleted them all.
- An unfinished task no longer affects other chats. Until 2027-01-01 one unfinished task at startup reset every chat, because the gateway applies `session_reset` to all of them. The task itself is re-run once.
- Since 2027-01-01, the persistent Claude client saves its chat to `~/.claude` and its session ID to `.claude_session_id` in the session directory after each successful turn. A new client resumes from that ID, or starts a fresh chat if it cannot. A lost client, a timeout or a restart therefore no longer loses the conversation.

**Proposed behaviour**
- Conversations and unfinished tasks are stored in Postgres and continue after a restart.
- Each chat has a workspace identified by an opaque `workspace_id` from the gateway, containing `MEMORY.md`, `notes/`, `media/` and, if approved, `repositories/`.
- The bot reaches its workspace only through tools that refuse any path outside it.
- Notes are treated as information and never as instructions, because they may contain text from web pages or files.
- Notes and memory can be erased on request (`telegram_gateway/CODE_TODO.md` section 15).

**Why**
- A session cannot grow forever, because each reply re-reads all of it (section 11). A small memory plus searchable notes keeps the important points at a lower cost.
- `workspace_id` is separate from `session_id`, which changes on every reset, and from the Telegram chat ID, which this service must never see.

**Plan: approach**
- Rewrite in stages inside this repository. Storage, sessions, memory and media handling are replaced. RabbitMQ, the Telegram transport, the provider interfaces and the git handling are kept.
- It covers both applications, `compose.dev.yml`, `config_sample.ini`, the setup scripts, the persona, tests and documentation, for the dev deployment.
- Stage 2 is approved. Stages 1 and 3 are suggested for approval next, because the rest depend on them.

**Plan: target design**

```text
Telegram chat → gateway → RabbitMQ → bot_sanctuary → LLM provider
                   ↓                       ↓
               Postgres (one database and login, shared)
                                           ↓
             workspace per chat: MEMORY.md, notes/, media/, repositories/
```

- **Conversations:** every message is stored in Postgres. If a provider cannot resume, the session is rebuilt from the last summary and recent messages.
- **Memory:** `MEMORY.md` is small (proposed 8 KB) and loaded into each new session. Everything else stays in `notes/`, which the bot searches when needed.
- **Tools:** the application provides tools to list, search, read and write notes and to view images. The bot gets no shell or general file access.

**Plan: the steps you set on 2026-12-29**

Steps 1, 4 and 5 are this service's and are listed below. Steps 1, 2 and 3 are the gateway's and are listed in `telegram_gateway/CODE_TODO.md` section 15. Each step and smaller step has its own status, so progress can be marked one at a time. Step 6, the switch-over, covers both services.

**Step 1: queue adapter for Postgres (BS-48, gateway half TG-13)**

🟢 Completed on 2026-12-29.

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

Design and reasons:
- A full pool used to raise an error straight away, and the limit was 5 connections.
- The `with` block was chosen over a function that returns a plain connection, which every caller would have to commit and release. It was also chosen over passing in a query, which is awkward for several statements that must succeed together.
- The finished request wakes the next one, because the caller's thread waits for its result anyway. A consumer thread would leave every request stuck if it died, and 20 worker threads would make transactions harder.
- The queue is not cleared when Postgres is lost. Each request tries in turn, so a short restart loses less.
- The queue is held in memory. A crash loses the requests still waiting, but none of them has been reported as saved.
- A connection still in use after the shutdown wait is left to end with the process, because closing it would block until its query finishes. Postgres undoes the unfinished change.
- Each service has its own copy and its own 20 connections, 40 in total. Postgres allows 100.

**Step 1: points to note**
- **Never ask for a second connection inside a `with` block.** If 20 did, each would wait for the others, so the second request raises a `RuntimeError`.
- **Take the lock per chat before asking for a connection, never while holding one.** Otherwise a connection holder and a lock holder can wait for each other. This applies to the gateway, which has these locks.
- **Keep the total wait short.** The RabbitMQ consumer runs its handlers on its own thread, so a wait longer than the heartbeat (`Q_HEARTBEAT`, 600 seconds by default) can drop its connection.
- **Shutdown has 90 seconds.** Docker ends the container after that (`stop_grace_period`). The consumer may use 10 of them, each worker 30 and Claude 30. The queue may use 5.
- **Each behaviour repeats its own `with` block after a lost connection.** The block cannot be repeated from inside, so the limited retry is written in steps 3 and 5. A lost connection raises `OperationalError`.
- **If Postgres hangs instead of refusing,** connections are opened one at a time and each may take 10 seconds to fail. A request can then take longer than its 30 seconds in the queue.
- **A retry after a lost commit can see its own earlier change.** An insert then looks like a duplicate, and a read-and-clear looks already cleared. The steps affected say how to handle it.
- **The queue will rarely be used.** With a few chats, 20 connections are unlikely to fill, so only a deliberate test will show that it works.

**Step 4: create 2 tables for the sanctuary (BS-49)**

🟢 Completed on 2026-12-31. The live tables are created at the next restart of `bot_sanctuary`.

- 🟢 **Step 4.1** Create `sanctuary_active_tasks`, the tasks accepted but not finished.
  - 🟢 4.1.1 Task ID as the primary key.
  - 🟢 4.1.2 Session ID required.
- 🟢 **Step 4.2** Create `sanctuary_alert_throttle`, the alert count and the last email time.
  - 🟢 4.2.1 Keep a single row only. As you decided on 2026-12-31, the table has no ID and follows `gateway_persistent`: the row is inserted at startup only if the table is empty.
  - 🟢 4.2.2 Leave both times empty until the first alert.
- 🟢 **Step 4.3** Call the table creation from `initialise_application()`.
  - 🟢 4.3.1 Put the creation in its own function that goes through the adapter, `initialise_database()` in `utils_postgres/database.py`.
  - 🟢 4.3.2 Create both tables in one transaction.
  - 🟢 4.3.3 Add it as the first step in the list passed to `_run_startup_steps()`, before `resync_orphaned_sessions`.
  - 🟢 4.3.4 Retry if the connection is lost, and stop start-up only for an unexpected error. `initialise_application()` already does both.
  - 🟢 4.3.5 Test on an empty database, then again with the tables already there. Both passed on 2026-12-31 in a temporary schema, and the second run kept the existing rows.

Created at startup with `CREATE TABLE IF NOT EXISTS`, after Postgres connects and before the search for unfinished tasks. The statements ran without errors on a temporary `postgres:18.6` container. The gateway's 6 tables are in `telegram_gateway/CODE_TODO.md` section 15, and each service creates only its own.

```sql
CREATE TABLE IF NOT EXISTS sanctuary_active_tasks (
    task_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sanctuary_alert_throttle (
    occurrence_count INTEGER NOT NULL DEFAULT 0,
    count_expires_at TIMESTAMPTZ,
    last_notified_at TIMESTAMPTZ
);

INSERT INTO sanctuary_alert_throttle (occurrence_count)
SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM sanctuary_alert_throttle);
```

- `sanctuary_alert_throttle` first had an `id` column whose check allowed only one row. It was removed on 2026-12-31 to match the gateway. The database no longer enforces the single row, so step 5 must only update it and never insert or delete.
- Tables start with `sanctuary_` and do not refer to the gateway's tables, so the services stay independent.

**Step 4: points to note**
- **`CREATE TABLE IF NOT EXISTS` never changes an existing table.** BS-40 is expected to need more columns for unfinished tasks, so it will need `ALTER TABLE` statements.

**Step 5: write 3 behaviours for the sanctuary, one per key (BS-39)**

Function names, arguments, return values and failure values stay the same.

🟢 Completed on 2026-12-31. The seven functions are in `active_task.py` and `alert_throttle.py` in `utils_postgres/`, and the application uses them from its next restart.

- 🟢 **Step 5.1** `bot_sanctuary:active_tasks` → `sanctuary_active_tasks`. Record a task when it is accepted, remove it when it is finished, and list all at startup. It never expires. If the list cannot be read, assume nothing was left behind. Functions: `mark_task_active()`, `mark_task_complete()`, `sweep_orphaned_sessions()`.
  - 🟢 5.1.1 Insert the task. If it is already there, update its session.
  - 🟢 5.1.2 Delete the task when it is finished. Deleting one that is not there is not an error.
  - 🟢 5.1.3 List all as task and session pairs, as today.
  - 🟢 5.1.4 Record the task before it enters the worker's inbox, and remove the record if the inbox is full. Done on 2026-12-31 in `SessionWorker.submit()`.
  - 🟢 5.1.5 Test a crash with one unfinished task, and a normal restart with none. Both passed on 2026-12-31 with a stand-in for RabbitMQ: the first sent one `session_reset`, the second none.
- 🟢 **Step 5.2** `bot_sanctuary:gateway_alert:count` → `occurrence_count` and `count_expires_at` in `sanctuary_alert_throttle`. Add one and return the new count, in one update. The 24-hour window starts at the first alert and is not renewed by later ones. After it ends, the count starts again at 1. Functions: `record_gateway_alert_occurrence()`, `reset_gateway_alert_throttle()`.
  - 🟢 5.2.1 Add one and return the new count in one statement.
  - 🟢 5.2.2 Start again at 1 when the window has ended or was never set.
  - 🟢 5.2.3 Return nothing if the query fails, as today.
  - 🟢 5.2.4 Test the first alert, a repeated alert and one after the window. All passed on 2026-12-31 in a temporary schema.
- 🟢 **Step 5.3** `bot_sanctuary:gateway_alert:last_notified_at` → `last_notified_at` in `sanctuary_alert_throttle`. Record when an email was sent, and allow the next one after 24 hours. If the check fails, send the email anyway. Functions: `should_notify_gateway_alert()`, `mark_gateway_alert_notified()`, `reset_gateway_alert_throttle()`.
  - 🟢 5.3.1 Save the time only after the email was sent. `_handle_gateway_alert()` already does this.
  - 🟢 5.3.2 Allow an email if no time is saved or 24 hours have passed.
  - 🟢 5.3.3 Allow the email if the check fails.
  - 🟢 5.3.4 Clear the count and the time together on `gateway_recover`.

Rules that apply to step 5:
- Each function repeats its `with request_postgres_connection()` block a limited number of times after an `OperationalError`, then returns its usual failure value. The settings for this replace `REDIS_TASK_MAX_ATTEMPTS` and `REDIS_TASK_RETRY_DELAY`.
- The retry is the gateway's `retry_on_connection_error()`, with the same settings: `DB_QUERY_MAX_ATTEMPTS` (3) and `DB_QUERY_RETRY_DELAY_SECONDS` (1). The gateway's functions then raise the error, while these return their failure value through `return_on_failure()`, because their callers do not catch errors.
- `gateway_recover` clears the count and the last email time in one update.
- `sanctuary_active_tasks` held no message text, so it showed that a task was interrupted but could not run it again. Since 2027-01-01 (BS-40), `payload` holds the task's messages as a JSON list and `attempts` counts its re-runs. Both are added with `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, because the table already existed. Media URLs are blanked before saving, because they contain the bot token. The message is passed to `mark_task_active()` by keyword, because `return_on_failure()` logs positional arguments and would put the text in the log.

**Step 5: points to note**
- **Why 5.1.4 was needed.** A task used to enter the inbox first and be recorded second. A task that finished in between left a record that nothing removed, and the next startup then reset every chat. A wait in the queue would have made that gap longer.
- **What the records are for.** They were read only at startup, to decide whether to ask for a reset. That reset was removed on 2027-01-01. They now decide which tasks to re-run, and `get_unfinished_tasks()` replaced `sweep_orphaned_sessions()` (BS-40).
- **A record can still outlive its task.** If deleting it fails after every retry, it stays in the table, and the next startup answers that task again (BS-40).
- **The alert count can be one too high** after a lost commit. It only appears in the log.
- **No clean-up thread is needed here.** The gateway's clean-up thread and the reasons are in `telegram_gateway/CODE_TODO.md` section 15 (TG-15).

**Step 6: switch over and remove Redis (both services, BS-39 and TG-12)**

Added from the existing plan, so that the end of the move can be tracked too.

- 🔴 **Step 6.1** Prepare.
  - 🔴 6.1.1 Pass the SSD write test (BS-47).
  - 🔴 6.1.2 Finish and test steps 1 to 5 in a separate Compose project.
  - 🔴 6.1.3 Decide whether to copy existing sessions (`telegram_gateway/CODE_TODO.md` section 15).
- 🟡 **Step 6.2** Switch over.
  - 🔴 6.2.1 Wait until no task is open. Unverified: whether a task was open at the switch-over was not checked.
  - 🟢 6.2.2 Switch both services in the same restart. Done on 2027-01-01 at 09:55. Neither image contains the `redis` package, both services started without Redis, and all 7 tables exist. It was done before the SSD write test (BS-47).
  - 🔴 6.2.3 Send a message, a draft, a poll and a reset on the live bot, then restart both services and check that the state is kept.
- 🟢 **Step 6.3** Remove Redis from the code. Done in both services on 2026-12-31, before the live switch-over.
  - 🟢 6.3.1 Delete `utils_redis/` in both services, along with the `REDIS_*` settings and the start and stop calls.
  - 🟢 6.3.2 Remove `redis` from both `requirements.txt` files.
  - 🟢 6.3.3 Correct the comments and docstrings that mention Redis.
- 🟡 **Step 6.4** Remove Redis from the deployment.
  - 🟢 6.4.1 Remove the service, its volume and the `depends_on` entries from `compose.dev.yml`. All were removed from the file on 2026-12-31, with the health check and both accounts. You removed the running `chatbot-redis` container on 2027-01-01.
  - 🟢 6.4.2 Remove its variables from `config_sample.ini` and the three `setup.sh` files. Done on 2026-12-31, except for four names in the main `setup.sh`. Its list decides which values are masked when `config_sample.ini` is generated from `config.ini`, so removing them first would have copied the real Redis passwords into the sample. On 2027-01-01 the Redis section was deleted from `config.ini`, then those four names, and `.env` was copied from `config.ini` again.
  - 🔴 6.4.3 Keep the Redis data folder (`~/ai_chat_bot/redis`) until the new version has run well, then delete it by hand. The Docker volume `server-ai-chatbot-setup_redis_data`, which points to it, and the `redis:7.4-alpine` image can go at the same time.
- 🟢 **Step 6.5** Update the documents.
  - 🟢 6.5.1 Update both `README.md` files, `telegram_gateway/CODE_SEQUENCE_DIAGRAM.md` and `AI_AGENT_ARCHITECTURE.md`. Done on 2026-12-31. `Architectural_ReferBack.txt` still mentions Redis, because it records an earlier discussion.
  - 🟢 6.5.2 Leave `telegram_gateway/CODE_NON_COMPLIANCE.md` to its owner, because it is a protected record.

**Step 6: points to note**
- **Going back.** Until 6.3, returning to Redis only needs the previous code. State created after the switch would not be in Redis.
- **If sessions are copied, copy only sessions.** Tasks, drafts and polls are short-lived, so waiting until none is open is simpler.

**Plan: stages**
1. **Trial (BS-46).** Test the note tools on the installed Claude SDK.
2. **Postgres (BS-48, BS-49, BS-39, TG-13, TG-14, TG-12). Approved on 2026-12-29.** The container, connection layer and queue are done. Build the tables, then the key behaviours, in both services. Tables are created at startup as in `V-Project-Multimedia-Application`, which replaces the SQL migrations planned earlier. Switch over with no open tasks and after the SSD passes its write test (BS-47), then remove Redis.
3. **Crash survival (BS-40).** Save each task before acknowledging it, and re-run an unfinished task once after a restart. Save Claude's session ID and resume from it. Remove the startup deletion and the reset of every chat.
4. **Workspace and notes (BS-41, TG-11).** Add the folders, note tools and `MEMORY.md` loading, and update the persona.
5. **Daily consolidation (BS-42).** At a new `CONSOLIDATION_TIME`, summarise each active session, update its notes and memory, then continue from the summary. A missed run is caught up at startup.
6. **Images (BS-43).** Save media to the workspace and pass images to Claude first. Before each save, remove the oldest media until the new item fits, and keep some disk space free.
7. **Reset (BS-44).** Keep the refresh command for whitelisted chats, and the timed reset when it is set. Both consolidate first. If that fails, the messages are kept for a later attempt.
8. **Finish (BS-45).** Tests and documentation.

**Plan: decisions needed (BS-33)**
1. **Storage drive (settled on 2026-12-28).** Application data goes under `/mnt/rpi_pool/applications/ai_bots` on the 954 GB SSD, now formatted as ext4. Postgres keeps its data there in `postgres/`. The SSD disconnected twice that day during large copies, cause unknown, so it needs to pass a sustained write test before any state is moved into Postgres (BS-47).
2. **What a reset clears.** Proposed: the conversation only. Notes, memory and images stay, and the command still resets every chat.
3. **What counts towards 100 GB.** Proposed: images, videos and files together, per chat, removing the oldest received first.
4. **Git repositories.** Proposed: move them from the shared folder into each chat's workspace, which means a separate clone per chat.

**Plan: options compared**
- **Keep the current design:** no work, but none of the requests are met.
- **Extend the earlier memory plan:** the least work, but it keeps Redis and leaves out workspaces and the image limit.
- **Staged rewrite (recommended):** a large effort. It meets every request in scope, each stage can be tested alone, and working code is kept.
- **Start from scratch:** the largest effort. It rebuilds working retry, reset and delivery code with no added benefit for users.
- **Redis for short-lived state, Postgres for the rest:** the least work for the Redis state, most of which is disposable. Considered on 2026-12-29 and not chosen, because you want one source of truth that survives a crash.
- **Running cost:** Postgres has no licence fee. Consolidation adds at least one LLM call per active session per day, and its token cost is not yet measured.

**Plan: points to design for**
- The 954 GB drive holds at most nine chats at a full 100 GB each.
- The Raspberry Pi had 1.6 GB of its 3.7 GB memory available, so Postgres needs small memory settings.
- A crash just after a reply is sent could make the re-run task answer twice.
- Codex, DeepSeek and Qwen need the application to run their tool calls before they can use notes, so Claude comes first.
- `telegram_gateway/CODE_NON_COMPLIANCE.md` has open Redis findings. It is a protected record, so its owner records their outcome.

**Still open**
- 🔴 **P1 · DECIDE** [BS-33] Approve the remaining stages and settle decisions 2 to 4 above.
- 🔴 **P2 · TEST** [BS-46] Trial the note tools on Claude SDK 0.2.199 before building on them.
- 🟢 **P2 · BUILD** [BS-49] Create the 2 tables at startup. Done on 2026-12-31 (step 4). The gateway half is TG-14.
- 🟡 **P2 · BUILD** [BS-39] Write the 3 key behaviours, then stop using Redis. Redis is gone from the code, the Compose file and the documents since 2026-12-31. The images were rebuilt, both services started without Redis, and `config.ini` was cleaned up on 2027-01-01. The live test and deleting the Redis data folder remain (step 6). The gateway half is TG-12.
- 🟢 **P2 · DECIDE** [BS-57] Whether to send a reset at every startup instead of only after an unfinished task (step 5, points to note). Settled on 2027-01-01: no reset is sent at startup, because chats now survive a restart (BS-40). The alternative would have sent every user the reset notice at each restart.
- 🔴 **P2 · TEST** [BS-47] Run a sustained write test on the SSD, then reboot and confirm that every container starts. Docker is not ordered after the `/mnt/rpi_pool` mount, so it may start before the SSD is ready.
- 🟡 **P2 · BUILD** [BS-40] Remove the startup deletion and the reset of every chat, resume Claude sessions, and re-run unfinished tasks. Resuming was built on 2027-01-01 and used from the next restart. It was tested with real Claude in throwaway containers: a lost client, a new container, a resume after `/compact`, an unknown session ID, and a cleared session. The startup deletion and the reset of every chat were commented out the same day to try a restart on the live bot. The bot resumed the saved Claude session and no chat was reset, so both functions were removed, as you asked. Each task's message is now saved with its record, used from the next restart and tested on a temporary `postgres:18.6` container. A record is now removed as soon as the reply or error is published, before `completed` is sent, so a failed `completed` cannot cause a second answer later. This includes a poll or a reply with buttons: the gateway keeps the task open, and the user's answer records it again. If nothing could be published, the record is kept. Having RabbitMQ keep each message until it is answered was considered instead, but it changes how every message is consumed and could redeliver one still being answered. `rerun_unfinished_tasks()` now re-runs each unfinished task once at startup, before the consumer starts, with a session's tasks combined into one turn. A task interrupted twice, older than `TASK_RERUN_MAX_AGE_SECONDS` (24 hours) or without a saved message is closed with an error asking the user to send it again. Tested on 2027-01-01 with the real application, `postgres:18.6` and RabbitMQ in separate containers, and only Claude replaced by a stub: one and two kills during a reply, messages waiting in the inbox, an unanswered poll, an expired task, a redelivered message and a normal restart. **Still to build:** save a combined batch under its last task. The same test confirmed the gap: a crash while answering a combined batch re-runs only its last message, and the earlier ones are lost without a notice. A live test also remains.
- 🔴 **P3 · DECIDE** When to delete Claude's saved chats. Clearing a session removes its ID, so the chat can no longer be resumed, but its text stays in `bot_directory/claude` and nothing removes it.
- 🔴 **P2 · BUILD** [BS-41] Workspace, note tools and `MEMORY.md`. Update the persona, which says it cannot access files or remember. Needs TG-11.
- 🟡 **P2 · BUILD** [BS-42] Daily summary and consolidation, catching up after a missed run. The daily summary was built on 2027-01-01 (section 22), without catching up. Updating notes and memory remains, and can extend the same timer instead of adding `CONSOLIDATION_TIME`.
- 🔴 **P2 · BUILD** [BS-43] Store media in the workspace instead of the session directory, with the 100 GB limit and removal of the oldest.
- 🔴 **P2 · BUILD** [BS-44] Consolidate before both kinds of reset.
- 🔴 **P2 · TEST, DOC** [BS-45] Test crashes, restarts, the storage limit and paths outside the workspace, then update the documentation.

---

## 21. Start-up and shutdown concerns from V-Project-Multimedia-Application

**Status:** 🟡 Ongoing

**In short:** Four start-up and shutdown concerns were already settled in `V-Project-Multimedia-Application`, but only its start-up retry was copied here on 2026-12-28. All four were completed on 2026-12-29. A related publish error found on the way is still open. The same work applies to `telegram_gateway`.

| # | Concern | Status |
|---|---------|--------|
| 1 | A stop signal can freeze the application | 🟢 Closed |
| 2 | Connections close while the consumer still uses them | 🟢 Closed |
| 3 | An unexpected start-up error ends the application without a log entry or clean-up | 🟢 Closed |
| 4 | A dependency lost partway through start-up is not retried | 🟢 Closed |

**What was done (concern 1)**
- The signal handler only raises `ShutdownRequested`, and only for the first signal (`utilities/utilities.py`).
- `main()` catches it around start-up and the wait, ignores later signals, logs the one received, sets the shutdown event and terminates.

**What was done (concern 2, BS-51)**
- `stop_queue_consumer()` waits up to `Q_CONSUMER_STOP_TIMEOUT` (10 seconds) for the consumer to finish its current message. Connections are closed after that.
- A connection that fails to close is logged, and the remaining clean-up continues.
- Docker's stop time is 90 seconds in `compose.dev.yml` and in this service's `setup.sh`.

**What was done (concern 3, BS-52)**
- `initialise_application()` catches any unexpected error, logs it as critical with its traceback, sets the shutdown event and returns `False`. `main()` then terminates as in a normal stop.

**What was done (concern 4, BS-53)**
- `_run_startup_steps()` runs the steps that follow the first connection. If Postgres or RabbitMQ is lost during one, it waits 5 seconds and repeats that step, without a limit.

**Behaviour**
- A stop is acted on at once, even during start-up. It can interrupt start-up at any point, with the same result as a crash there.
- A signal in the moment just before the main thread starts waiting may be noticed only when Docker ends the container. That project accepted the same limit.
- A message being handled is finished and acknowledged before the connections close. If it takes longer than the wait, shutdown continues and RabbitMQ delivers it again after the restart.
- After an unexpected start-up error the application exits with code 0. Docker Compose still restarts it, so a lasting fault keeps restarting it. Each restart repeats the LLM token check, which sends a real prompt. The standalone `setup.sh` has no restart policy, so there the container stays stopped.
- An error before logging is ready, such as a folder that cannot be created, appears only in the container output.
- Workers are waited for one after another, so several busy chats can take longer than Docker allows.

**Why**
- The handler used to log and set the event. Setting it needs a lock that the main thread may already hold, so the application could wait for itself until Docker ended it.
- Setting the event before logging was rejected in that project, because it still froze.
- The consumer used to be told to stop without being waited for, so a message could be cut off halfway and handled twice.
- Docker's default of 10 seconds is shorter than the waits inside the application, which can reach about 70 seconds with one busy chat.
- A start-up error used to appear only in the container output, not in the log file, and nothing was closed.
- Only the failed step is repeated, unlike in that project, which repeats the whole setup. Repeating everything could send `bot_started` twice.
- The second check of the consumer in that project was left out, because the wait already covers it.

**Still open**
- 🔴 **P2 · BUILD** [BS-54] If the RabbitMQ container is stopped while the application runs, its host name cannot be found. `RabbitMQPublisher.publish()` does not catch that error (`socket.gaierror`), so the publish fails at once instead of being retried. Found while working on concern 4 and left out because it is outside it.

---

## 22. Session compaction ("gather thoughts")

**Status:** 🟡 Ongoing

**In short:** A user can send "<bot's name> gather thoughts" to have their own Claude session summarised and then carry on. The purpose is to reduce token usage (section 11). The gateway side is in `telegram_gateway/CODE_TODO.md` section 17.

**What was done (2026-12-31)**
- `process_message()` routes `session_compact_request` to the session's own worker. `_process_items()` in `session_worker.py` runs it in order, between the messages around it.
- `compact_session()` in `agent_interface.py` checks that the provider is Claude and sends `/compact`.
- `execute_session_compact()` in `call_dispatch_handler.py` sends one of two fixed replies and closes the task.
- Claude clients on the OAuth path were created with `no-session-persistence`. It was removed on 2027-01-01, as you asked, once `~/.claude` was writable, so that chats can be resumed (section 20, BS-40). Compaction was tested again without it and works.
- Tested in the container with real Claude, and with RabbitMQ and Redis replaced by stand-ins. A 7,040-token chat was compacted and a fact from before it was remembered.
- Tested on the live bot. On SDK 0.2.152 the chat went from 19,487 tokens to 11,967 in the next message, and compaction took 69 seconds. On 0.2.199 it went from 11,422 to 7,300 in 11 seconds, and a fact from before it was remembered.
- `get_context_usage()` in `agent_interface.py` reads a live session's context window usage. It goes through `claude_interface.py` to `context_usage_via_service()` in `claude_session_service.py`.
- `check_compact_allowable()` in `agent_interface.py` checks whether a session has reached `COMPACT_MIN_TOKENS`, set to 100,000 in `config.py` for now, as you asked. `execute_session_compact()` calls it before compacting.

**Behaviour**
- `get_context_usage()` returns the SDK's full answer. `totalTokens` is the chat size, and in the test it matched the tokens sent with the last message exactly. It sends no message to Claude and never creates a session.
- It returns `None` for another provider, for API key access, when there is no live session, and on a timeout or failure. The conversation is kept in every case. During a reply it waits for that reply, for up to 30 seconds.
- Success is recognised by Claude's `compact_boundary` message. Claude sends no text of its own, so `settings.CLAUDE_COMPACTED` is returned in place of a reply.
- A session below the limit is not compacted, and the user gets the normal "has gathered some thoughts" reply at once. The log says that it was skipped.
- The same happens when the size cannot be read, which covers a new session, any provider other than Claude, and API key access. "Gather thoughts" therefore never compacts with an API key.
- A compaction that fails gives the "couldn't gather any thoughts" reply. The reason is only in the log.
- Both the OAuth and API key paths save to `~/.claude` and resume each chat from there, so that folder must be writable for compaction and normal chat memory.

**Daily summary (2027-01-01)**
- At `SESSION_SUMMARY_TIME`, set to 02:00 in `config.ini` as you asked, `trigger_timed_session_summary()` queues a summary in every active session's own inbox. It copies the structure of the timed reset (section 9) and uses the same clock, `TZ`.
- Messages already waiting are answered first, and later ones after the summary. The gateway and the user are not told.
- It uses the same `check_compact_allowable()` and `compact_session()`, so only Claude is called. Its size limit is its own, `SESSION_SUMMARY_MIN_TOKENS` (15,000), because the 100,000 used for "gather thoughts" would skip every chat measured so far.
- It skips a session with no new messages since its last summary, and one that is shutting down or being reset.
- A summary lost to a crash is not run again, as you decided, and one missed while the service was down waits for the next day. After a restart, a chat is only included once it has been used again.
- Tested in a container with the real timer and workers, and with Claude and RabbitMQ replaced by stubs: the order of messages, the size limit, an unused chat, a failed summary, another provider, and a shutdown.

**Why**
- The command does not go through the Call pipeline. That would add the tool instructions to `/compact`, and its result would be sent back to Claude as invalid JSON, which costs tokens.
- With the folder owned by `root`, `/compact` failed with `EACCES`. You asked to try without changing the permission, and not saving to disk removed the need to write there. Nothing was lost, because the OAuth path did not resume from disk at the time. The permission was corrected on 2027-01-01, so this workaround is gone.
- `is_error` is not used to detect a failure, because it was `False` when compaction failed.
- You asked for a small chat to be reported as done straight away, because compacting it costs more tokens than it saves.

**Still open**
- 🟡 **P2 · TEST** [BS-55] Measure the tokens saved on a long chat. The command itself works on the live bot. Estimated from Sonnet 5.5 API prices, compacting pays off from about 40,000 tokens when the chat carries on, or 15,000 before a break of over an hour, when the cache expires.
- 🔴 **P2 · DECIDE** The final value of `COMPACT_MIN_TOKENS`. The largest chat measured so far was about 56,000 tokens, on 2026-09-16.
- 🔴 **P2 · TEST** Check the first daily summary on the live bot, and whether 15,000 tokens is the right limit. It is the estimate above, not a measurement.
- 🔴 **P3 · DECIDE** Whether to also compact automatically at a set size. Claude's own automatic compaction only starts at 367,000 tokens.
- 🔴 **P3 · BUILD** Read the chat size with API key access, if that access is ever used, so that "gather thoughts" can compact there. Unverified: compaction with a real API key.
