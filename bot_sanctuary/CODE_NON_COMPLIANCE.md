# Non-Compliance Report — Bot Sanctuary Application

**Status legend:** 🟢 Fixed · 🟠 Open — Deferred · 🔴 Open · 🔵 Under Review · ⚪ Accepted Risk or Rejected

**At a glance:** 🔴 12 Open · 🟢 0 Fixed

Finding numbers are shared with `telegram_gateway/CODE_NON_COMPLIANCE.md`, so they stay unique across both registers. Gateway and cross-service findings (CCR-026 to CCR-031) are recorded there.

## Review Metadata

| Field | Value |
|---------|---------|
| Scope | `bot_sanctuary/`: storage, queue, session, dispatch, resume and repository-pull code, with Dockerfiles, Compose, setup scripts and documents as context. Covers commits `5ba0854` to `696ab5f` |
| Review Type | Static, review-only |
| Reviewer | Claude Code (Code Compliance Reviewer) |
| Review Date | 2027-01-01 |
| Restructure & Re-validation Date | Not applicable (first issue) |
| Review Depth | Repeated passes (read, cross-service and concurrency analysis, evidence check) until a pass produced nothing new. The current code was reviewed, not the commit diffs, and no code was run |

## Review Summary

### Files Reviewed

- `main.py`, `config.py`, `utilities/initialise.py`, `utilities/utilities.py`
- `utils_postgres/database.py`, `active_task.py`, `alert_throttle.py`
- `utils_queue/queue.py`, `message_handler.py`
- `utils_session/session_worker.py`
- `utils_calls/call_dispatch_handler.py`
- `utils_agents/agent_interface.py`, `agent_tools.py`, `interfaces/claude_interface.py`, `services/claude_session_service.py`, `interfaces/codex_interface.py`, `interfaces/qwen_interface.py`, `libraries/claude/chat.json`
- `utils_workspace/repository_pull.py`, `git_hosts.py`
- `Dockerfile.dev`, `Dockerfile.prod`, `requirements.txt`, `setup.sh`, `.gitignore`, `compose.dev.yml`, `config_sample.ini`, `CODE_TODO.md`

Not reviewed: the DeepSeek interface, `api_retry.py`, `media_download.py`, `smtp_handler.py`, the other Call modules and the cloned repositories under `data/repositories/`.

### Standards Evaluated

PEP 8, PEP 257, OWASP Top 10, CWE mappings, Bandit-style secure coding guidance and general reliability practice.

### Overall Assessment

- **Strengths:** SQL is fully parameterised; the connection queue and transaction handling are sound; git arguments are rebuilt from parsed parts; Claude is limited to `WebSearch` and `WebFetch`.
- **Main risks:** a single publish error can stop a session worker for good (CCR-032), and restart recovery has several gaps (CCR-033 to CCR-036).

### Total Findings

12: 1 High, 2 Medium, 7 Low, 2 Informational.

### Remediation Summary

Nothing has been remediated. Start with CCR-032, then CCR-038 before any production image is built.

### Re-validation Note

Not applicable.

### Compliance Verdict

**Partially Compliant**: one High and two Medium findings are open.

## Findings

### High Priority — For Future Implementation

| ID | Severity | Title | Status |
|----|----------|-------|--------|
| CCR-032 | High | An unhandled publish error kills a session worker or wedges the global reset | 🔴 Open |
| CCR-033 | Medium | A crash during a combined turn loses the earlier messages | 🔴 Open |
| CCR-038 | Medium | No `.dockerignore`: runtime data and deploy keys can enter images | 🔴 Open |

### Standard Priority — Progressive Resolution

| ID | Severity | Title | Status |
|----|----------|-------|--------|
| CCR-034 | Low | Restart recovery relies on writes whose failure is ignored | 🔴 Open |
| CCR-035 | Low | JSON containment can discard a new message from the saved record | 🔴 Open |
| CCR-036 | Low | `bot_started` is sent before unfinished tasks are re-run | 🔴 Open |
| CCR-037 | Low | Raw payloads, including token-bearing media URLs, are logged | 🔴 Open |
| CCR-039 | Low | Cleared conversations can remain on disk | 🔴 Open |
| CCR-040 | Low | "Gather thoughts" reports success without compacting after a restart | 🔴 Open |
| CCR-041 | Low | Claude resume handling is inconsistent on failure | 🔴 Open |
| CCR-042 | Informational | No automated tests | 🔴 Open |
| CCR-043 | Informational | Stale comments and references | 🔴 Open |

---

### CCR-032 — An Unhandled Publish Error Kills a Session Worker or Wedges the Global Reset

**Severity:** High

**Location:** `utils_queue/queue.py::RabbitMQPublisher.publish` (lines 371–401); `utils_session/session_worker.py::_run` (line 809), `handle_session_clear_request` (lines 356–365)

**Violated Standard:**
- CWE-755: Improper Handling of Exceptional Conditions
- CWE-248: Uncaught Exception

**Description:**
- `publish()` catches only pika exceptions. A stopped RabbitMQ container raises `socket.gaierror`, which `CODE_TODO.md` BS-54 already records. The consequences below are not recorded there.
- `_run()` calls `_process_items()` without any `try`. An escaping exception ends the worker thread while the worker stays in `_sessions`.
- `handle_session_clear_request()` fills `_pending_retirements` before it publishes. If the publish raises, no worker is told to retire.

**Evidence:**
- `execute_tool()`, `execute_completed()` and the publish in `execute_session_compact()` reach `publish()` with no surrounding handler on the worker thread.
- `get_or_create_session_worker()` returns any registered worker without checking that its thread is alive.

**Impact:**
- Later messages for that chat are queued and never answered until the application restarts.
- A dead worker never reports retirement, so every later admin or timed global reset is rejected or skipped.
- The same unhandled error in the gateway's `queue_push_task()` (TG-20) ends a poll timer thread and loses its answer.

**Recommended Remediation:**
- Treat `OSError` as a retryable publish failure in both services.
- Keep the worker loop alive by catching and logging errors around each batch.
- Signal workers to retire even if the acceptance publish fails.

**Confidence:** High for the code path. The trigger needs RabbitMQ to be unresolvable while a message is being published.

**Status / Decision:** 🔴 Open

---

### CCR-033 — A Crash During a Combined Turn Loses the Earlier Messages

**Severity:** Medium

**Location:** `utils_session/session_worker.py::_process_batch` (lines 873–881), `_close_intermediate_task_ids`

**Violated Standard:**
- CWE-459: Incomplete Cleanup (closest)
- Reliability: data must not be discarded before the work that uses it has finished

**Description:**
- Every task except the last is closed, and its saved message deleted, before the model is called.

**Evidence:**
- The closer thread calls `mark_task_complete()` while `execute_dispatch_call()` is still running. `README.md` line 160 and `CODE_TODO.md` BS-40 both state the gap.

**Impact:**
- After a crash only the last message is re-run. The user is not told that the others were lost.

**Recommended Remediation:**
- Save the combined messages under the last task before closing the others.

**Confidence:** High

**Status / Decision:** 🔴 Open. Acknowledged by the maintainer as still to build.

---

### CCR-038 — No `.dockerignore`: Runtime Data and Deploy Keys Can Enter Images

**Severity:** Medium

**Location:** `bot_sanctuary/Dockerfile.prod` line 17; `telegram_gateway/Dockerfile.prod` line 14. Predates the reviewed commits

**Violated Standard:**
- CWE-538: Insertion of Sensitive Information into Externally-Accessible File or Directory

**Description:**
- The production Dockerfiles copy the whole application folder, including `data/`. The repository has no `.dockerignore`.

**Evidence:**
- A search for `.dockerignore` returned nothing. `.gitignore` excludes `data/git_ssh/`, `data/sessions/`, `data/repositories/` and `data/logs/`, but Docker does not read `.gitignore`. Cloned repositories are present under `data/repositories/` in the working tree.

**Impact:**
- A production image built on this host would carry any deploy private keys, conversations, cloned source and logs present. Anyone holding the image could read them.

**Recommended Remediation:**
- Add a `.dockerignore` for each build context that excludes `data/` and `__pycache__/`.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-034 — Restart Recovery Relies on Writes Whose Failure Is Ignored

**Severity:** Low

**Location:** `utils_postgres/active_task.py::mark_task_active`, `mark_task_rerun`; `session_worker.py` lines 191–195 and 691–710

**Violated Standard:**
- CWE-252: Unchecked Return Value

**Description:**
- Both functions log an error and return `None`, the same value as success, so callers continue.

**Evidence:**
- `submit()` queues and acknowledges the message even if it was not recorded.
- `rerun_unfinished_tasks()` re-runs a task even if `attempts` could not be raised.

**Impact:**
- A message accepted during a database fault is lost by a later crash.
- A message that crashes the application can be re-run at every restart until it expires, despite the "once only" rule.

**Recommended Remediation:**
- Return a success flag. Do not acknowledge an unrecorded message, and do not re-run a task whose attempt could not be counted.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-035 — JSON Containment Can Discard a New Message From the Saved Record

**Severity:** Low

**Location:** `utils_postgres/active_task.py::mark_task_active` (lines 82–85)

**Violated Standard:**
- CWE-697: Incorrect Comparison

**Description:**
- `task.payload @> EXCLUDED.payload` tests containment, not equality. A new message whose values are a subset of a saved one counts as already held.

**Evidence:**
- For the same task, `{"poll_answer": [1]}` is contained in a saved `{"poll_answer": [0, 1]}`, and an empty button `payload` is contained in a fuller one.

**Impact:**
- The dropped message is missing from a re-run after a crash.

**Recommended Remediation:**
- Compare each saved element for equality.

**Confidence:** High for the behaviour; such pairs under one task should be rare.

**Status / Decision:** 🔴 Open

---

### CCR-036 — `bot_started` Is Sent Before Unfinished Tasks Are Re-run

**Severity:** Low

**Location:** `utilities/initialise.py` lines 152–158; gateway `session_reset_handler.py::resolve_pending_resets_on_bot_started`

**Violated Standard:**
- Cross-service contract (no applicable external rule)

**Description:**
- On `bot_started` the gateway applies every waiting reset at once, on the basis that nothing more is coming. Since the re-run feature that is no longer true.

**Evidence:**
- `_push_bot_started` is listed before `rerun_unfinished_tasks`.

**Impact:**
- If a reset was waiting at restart, the session is deleted and the re-run reply is dropped. Tokens are spent and the user gets only the reset notice.

**Recommended Remediation:**
- Decide which should win. Either re-run before announcing the start, or close those tasks with an error instead of re-running them.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-037 — Raw Payloads, Including Token-Bearing Media URLs, Are Logged

**Severity:** Low

**Location:** `utils_queue/message_handler.py` lines 148, 175, 199, 220, 242, 246; `session_worker.py` line 871

**Violated Standard:**
- CWE-532: Insertion of Sensitive Information into Log File

**Description:**
- Malformed messages are logged whole. Inbound media URLs contain the Telegram bot token.

**Evidence:**
- Each line interpolates `{data}`, `{payload}` or `{batch}` without `redact_media_urls()`.

**Impact:**
- The token reaches log files. This needs a malformed message, so it is unlikely.

**Recommended Remediation:**
- Redact before logging, or log identifiers only.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-039 — Cleared Conversations Can Remain on Disk

**Severity:** Low

**Location:** `session_worker.py::_begin_session_clear_sweep` (lines 306–308); gateway `session_reset_handler.py::_apply_session_reset` (line 173)

**Violated Standard:**
- CWE-459: Incomplete Cleanup
- Data retention (governance)

**Description:**
- A global sweep clears only sessions with a worker in memory. Since directories now survive a restart, idle ones depend on the gateway's `session_cleared` event, and the gateway ignores a failure to send it.
- Claude's saved chats under `~/.claude` are never removed (noted in `CODE_TODO.md` as a P3 decision).

**Evidence:**
- The return value of `_push_session_cleared()` is unused, and the session row is deleted straight after.

**Impact:**
- Conversation text can outlive the "fresh start" notice with no route to remove it.
- `telegram_gateway/CODE_TODO.md` section 1 proposes removing `session_cleared` because the sanctuary already clears itself. After a restart that is no longer true, so removing it would leave idle directories permanently.

**Recommended Remediation:**
- Keep `session_cleared` and make it reliable, or have the sweep also clear every directory on disk. Decide a retention period for saved chats.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-040 — "Gather Thoughts" Reports Success Without Compacting After a Restart

**Severity:** Low

**Location:** `utils_calls/call_dispatch_handler.py::execute_session_compact` (lines 252–263); `claude_session_service.py::_read_context_usage`

**Violated Standard:**
- CWE-393: Return of Wrong Status Code (closest)

**Description:**
- Usage is read only from a live client. After a restart or a timeout there is none, although the conversation will be resumed and may be large.

**Evidence:**
- `check_compact_allowable()` returns `False` when usage is unavailable, and the caller then sets `succeeded = True`.

**Impact:**
- The user is told the command worked and token use is not reduced.

**Recommended Remediation:**
- Resume the saved session before reading usage, or use a different reply when the size is unknown.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-041 — Claude Resume Handling Is Inconsistent on Failure

**Severity:** Low

**Location:** `claude_interface.py::_run_query` (lines 254–263); `claude_session_service.py::_get_or_create_entry` (lines 212–220)

**Violated Standard:**
- CWE-755: Improper Handling of Exceptional Conditions

**Description:**
- The API path saves the session ID even when the result has `is_error`. `_write_resume_id()` says it is only called after success, and the OAuth path checks this.
- Any connect error while resuming starts a fresh chat, and the next success overwrites the saved ID.

**Evidence:**
- `_collect_claude_response()` returns `session_id` without `is_error`. The resume fallback uses `except Exception`.

**Impact:**
- A passing fault can silently lose a conversation.

**Recommended Remediation:**
- Check `is_error` on both paths, and fall back only when the session is unknown.

**Confidence:** Medium

**Status / Decision:** 🔴 Open

---

### CCR-042 — No Automated Tests

**Severity:** Informational

**Location:** Both applications

**Violated Standard:**
- Engineering best practice

**Description:**
- The repository holds no test files. `CODE_TODO.md` records one-off manual tests.

**Evidence:**
- A search for `*test*.py` returned nothing.

**Impact:**
- Restart and concurrency behaviour (CCR-027, CCR-033, CCR-035) cannot be checked for regressions.

**Recommended Remediation:**
- Keep the manual scenarios as repeatable tests.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

### CCR-043 — Stale Comments and References

**Severity:** Informational

**Location:** Gateway `poll_response_handler.py` lines 16 and 100; `gateway_inbound.py` line 131

**Violated Standard:**
- PEP 257 (comment accuracy)

**Description:**
- The first two lines still name the Redis key `session_tasks:<chat_id>`. The third names `NON_COMPLIANCE_REPORT.md`, which is now `CODE_NON_COMPLIANCE.md`.

**Evidence:**
- The text is present at those lines.

**Impact:**
- Readers are misled.

**Recommended Remediation:**
- Correct the references.

**Confidence:** High

**Status / Decision:** 🔴 Open

---

## Findings Summary Table

| ID | Severity | Category | Location | Standard | Status |
|----|----------|----------|----------|----------|--------|
| CCR-032 | High | Reliability | `queue.py`, `session_worker.py` | CWE-755, CWE-248 | 🔴 Open |
| CCR-033 | Medium | Reliability | `session_worker.py::_process_batch` | CWE-459 (closest) | 🔴 Open |
| CCR-034 | Low | Reliability | `active_task.py`, `session_worker.py` | CWE-252 | 🔴 Open |
| CCR-035 | Low | Correctness | `active_task.py` | CWE-697 | 🔴 Open |
| CCR-036 | Low | Reliability | `initialise.py` | Service contract | 🔴 Open |
| CCR-037 | Low | Security / Logging | `message_handler.py`, `session_worker.py` | CWE-532 | 🔴 Open |
| CCR-038 | Medium | Security / Build | `Dockerfile.prod` (both) | CWE-538 | 🔴 Open |
| CCR-039 | Low | Governance | `session_worker.py` | CWE-459 | 🔴 Open |
| CCR-040 | Low | Correctness | `call_dispatch_handler.py` | CWE-393 (closest) | 🔴 Open |
| CCR-041 | Low | Reliability | `claude_interface.py`, `claude_session_service.py` | CWE-755 | 🔴 Open |
| CCR-042 | Informational | Governance | Both applications | Best practice | 🔴 Open |
| CCR-043 | Informational | Maintainability | Gateway comments | PEP 257 | 🔴 Open |

## Compliance Verdict

### Verdict

**Partially Compliant**

### Rationale

No injection or authentication-bypass defect was found. Reliability and build-hygiene defects remain, one of them High.

### Remaining Blockers to Compliance

CCR-032, CCR-033 and CCR-038.

### Accepted Risks

None recorded.

- **Mandatory compliance issue:** none, as no mandatory standard (such as MISRA) applies to this Python code.
- **Security concern:** CCR-037, CCR-038.
- **Safety concern:** none.
- **Governance concern:** CCR-039, CCR-042.
- **Best-practice recommendation:** CCR-043.

## Change Log

| Date | Change |
|------|--------|
| 2027-01-01 | Register created from a review of commits `5ba0854` to `696ab5f`. Added CCR-032 to CCR-043. No source code changed. |
