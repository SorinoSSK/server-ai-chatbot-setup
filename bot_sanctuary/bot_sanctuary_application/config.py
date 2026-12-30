# =============================================================================
# File        : config.py
# Description : Configuration file containing all settings required to run the application.
# Author      : SorinoSSK
# Created On  : 2026-09-06
#
# Features    :
#   - Environment-driven application configuration, with sensible defaults for every setting.
#
# Notes       :
#   - A single settings instance is constructed once and imported wherever configuration is needed.
#
# =============================================================================
# I M P O R T   H E A D E R

import os
import re

from pathlib import Path
from datetime import time
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# =============================================================================

@dataclass
class AgentPersona:
    """
    One agent's fully-parsed configuration, loaded from its own libraries/<llm_type>/<call_name>.json file.

    Shared across every LLM provider rather than defined per-provider, so a caller can detect a changed agent definition with a plain equality check.

    Attributes:
        body (str):
            The fully-resolved system prompt text, ready to hand to a provider's own "system prompt" mechanism.

        tools (list[str] | None):
            The agent definition's own declared tool list, if any.

        model (str | None):
            The agent definition's own declared model name, if any.

        persona (dict):
            The raw parsed JSON object the other fields were derived from.
    """
    body: str
    tools: "list[str] | None"
    model: "str | None"
    persona: dict

class Settings:
    """
    Loads and holds every environment-driven setting the application depends on.

    Each setting falls back to a sensible default when its environment variable is unset or invalid.
    A single instance (settings, below) is constructed once and imported everywhere else as the application's sole source of configuration.
    """

    def __init__(self):
        # Application Common
        self.DATA_DIR = Path("/bot_sanctuary/bot_sanctuary_application/data")

        # Application Logging
        DEFAULT_LOG_LEVEL                                       = "INFO"
        DEFAULT_LOG_RETENTION_DAYS                              = 30
        DEFAULT_LOG_MAX_SIZE_MB                                 = 100
        self.LOG_DIR                                            = self.DATA_DIR / "logs"
        self.LOG_FILE                                           = self.LOG_DIR / "bot_sanctuary.log"
        self.LOG_LEVEL                                          = os.getenv("LOG_LEVEL") or DEFAULT_LOG_LEVEL
        self.LOG_MAX_SIZE_MB                                    = get_env_int("LOG_MAX_SIZE_MB", DEFAULT_LOG_MAX_SIZE_MB)
        self.LOG_RETENTION_DAYS                                 = get_env_int("LOG_RETENTION_DAYS", DEFAULT_LOG_RETENTION_DAYS)

        # Timezone (see get_env_timezone(), utilities/logging_setup.py)
        # Every wall-clock timing decision this application makes, and its own log timestamps, are anchored to this value rather than the container's OS-level local time directly.
        # Deliberately reads the standard "TZ" name, not a project-prefixed one, since that's also what the container's own OS layer already expects.
        DEFAULT_TZ                                              = "UTC"
        self.TZ                                                 = get_env_timezone("TZ", DEFAULT_TZ)

        # LLM Provider - fixed identifiers, not environment-driven. Named here once so every interface module
        # (agent_interface.py, each utils_agents/interfaces/<provider>_interface.py, claude_session_service.py)
        # references the same constant rather than typing its own copy of the same literal string.
        self.LLM_TYPE_CLAUDE                                    = "claude"
        self.LLM_TYPE_CODEX                                     = "codex"
        self.LLM_TYPE_DEEPSEEK                                  = "deepseek"
        self.LLM_TYPE_QWEN                                      = "qwen"
        self.KNOWN_LLM_TYPES                                    = (self.LLM_TYPE_CLAUDE, self.LLM_TYPE_CODEX, self.LLM_TYPE_DEEPSEEK, self.LLM_TYPE_QWEN)

        # LLM Provider - each named Call resolves its own LLM_<CALL>_TYPE, falling back to LLM_CHAT_TYPE.
        DEFAULT_LLM_CHAT_TYPE                                   = ""
        self.LLM_CHAT_TYPE                                      = os.getenv("LLM_CHAT_TYPE") or DEFAULT_LLM_CHAT_TYPE

        self.LLM_ARCHITECT_TYPE                                 = os.getenv("LLM_ARCHITECT_TYPE") or self.LLM_CHAT_TYPE
        self.LLM_CODER_TYPE                                     = os.getenv("LLM_CODER_TYPE") or self.LLM_CHAT_TYPE
        self.LLM_REVIEW_TYPE                                    = os.getenv("LLM_REVIEW_TYPE") or self.LLM_CHAT_TYPE
        self.LLM_DOCUMENTATION_TYPE                             = os.getenv("LLM_DOCUMENTATION_TYPE") or self.LLM_CHAT_TYPE

        # Call Names - fixed identifiers, not environment-driven. CALL_NAME_CHAT is named here once so every
        # module needing the Chat Call's own name (chat_call.py, call_dispatch_handler.py,
        # claude_session_service.py) references the same constant rather than typing its own copy of the same
        # literal string - same "fixed identifiers" reasoning as LLM_TYPE_CLAUDE/CODEX/DEEPSEEK/QWEN above.
        # The other four Calls' own names ("architect"/"coder"/"review"/"documentation") remain each Call's
        # own local CALL_NAME constant for now - not brought in here, out of scope for this pass.
        self.CALL_NAME_CHAT                                     = "chat"

        # Agent Call Pipeline (see utils_calls/call_dispatch_handler.py)
        # Bounds a single turn's dispatch_queue-driven hop count (each handoff and each corrective retry both
        # consume one hop) - so a misbehaving/looping Call chain can never run indefinitely.
        DEFAULT_CALL_MAX_HOPS                                   = 5
        self.CALL_MAX_HOPS                                      = get_env_int("CALL_MAX_HOPS", DEFAULT_CALL_MAX_HOPS)

        DEFAULT_LLM_CLAUDE_ACCESS_TYPE                          = ""
        DEFAULT_LLM_CLAUDE_TOKEN                                = ""
        # Codex is API-key-only - see codex_interface.py's own header Notes on why OAuth was marked not
        # developed (2026-09-23) rather than finished, mirroring DEFAULT_LLM_DEEPSEEK_ACCESS_TYPE/
        # DEFAULT_LLM_QWEN_ACCESS_TYPE's own "API" default below instead of Claude's blank one.
        DEFAULT_LLM_CODEX_ACCESS_TYPE                           = "API"
        DEFAULT_LLM_CODEX_TOKEN                                 = ""
        DEFAULT_LLM_DEEPSEEK_ACCESS_TYPE                        = "API"
        DEFAULT_LLM_DEEPSEEK_TOKEN                              = ""
        DEFAULT_LLM_QWEN_ACCESS_TYPE                            = "API"
        DEFAULT_LLM_QWEN_TOKEN                                  = ""
        self.LLM_CLAUDE_ACCESS_TYPE                             = os.getenv("LLM_CLAUDE_ACCESS_TYPE") or DEFAULT_LLM_CLAUDE_ACCESS_TYPE
        self.LLM_CLAUDE_TOKEN                                   = os.getenv("LLM_CLAUDE_TOKEN") or DEFAULT_LLM_CLAUDE_TOKEN
        self.LLM_CODEX_ACCESS_TYPE                              = os.getenv("LLM_CODEX_ACCESS_TYPE") or DEFAULT_LLM_CODEX_ACCESS_TYPE
        self.LLM_CODEX_TOKEN                                    = os.getenv("LLM_CODEX_TOKEN") or DEFAULT_LLM_CODEX_TOKEN
        self.LLM_DEEPSEEK_ACCESS_TYPE                           = os.getenv("LLM_DEEPSEEK_ACCESS_TYPE") or DEFAULT_LLM_DEEPSEEK_ACCESS_TYPE
        self.LLM_DEEPSEEK_TOKEN                                 = os.getenv("LLM_DEEPSEEK_TOKEN") or DEFAULT_LLM_DEEPSEEK_TOKEN
        self.LLM_QWEN_ACCESS_TYPE                               = os.getenv("LLM_QWEN_ACCESS_TYPE") or DEFAULT_LLM_QWEN_ACCESS_TYPE
        self.LLM_QWEN_TOKEN                                     = os.getenv("LLM_QWEN_TOKEN") or DEFAULT_LLM_QWEN_TOKEN

        # Qwen Session (see utils_agents/interfaces/qwen_interface.py)
        # Qwen's own previous_response_id marker is trusted for at most QWEN_SESSION_TTL_DAYS from its own
        # creation, deliberately shorter than DashScope's own 7-day server-side context TTL - once past this
        # cutoff it is treated as expired and a fresh conversation is started, without waiting for DashScope
        # to reject it. The cutoff is a plain day count from the marker's own creation and is not aligned to SESSION_RESET_TIME - the scheduled reset already removes the whole session directory, marker included, so this TTL is only a backstop for when no reset is configured, one is skipped, or its clearing fails. Alignment was removed 2026-09-20.
        DEFAULT_QWEN_SESSION_TTL_DAYS                           = 2
        self.QWEN_SESSION_TTL_DAYS                              = get_env_int("QWEN_SESSION_TTL_DAYS", DEFAULT_QWEN_SESSION_TTL_DAYS)

        # Codex Session (see utils_agents/interfaces/codex_interface.py)
        # Same shape as QWEN_SESSION_TTL_DAYS above - OpenAI's own Responses API previous_response_id is a
        # server-side conversation handle, not a local transcript, so this is this application's own, stricter
        # local trust cutoff, not OpenAI's own retention window (which this application does not rely on being
        # any particular length - unconfirmed, see CODE_TODO.md). A plain day count from the marker's own
        # creation, not aligned to SESSION_RESET_TIME - same reasoning as QWEN_SESSION_TTL_DAYS/
        # DEEPSEEK_SESSION_TTL_DAYS above.
        DEFAULT_CODEX_SESSION_TTL_DAYS                          = 2
        self.CODEX_SESSION_TTL_DAYS                             = get_env_int("CODEX_SESSION_TTL_DAYS", DEFAULT_CODEX_SESSION_TTL_DAYS)

        # DeepSeek Session (see utils_agents/interfaces/deepseek_interface.py)
        # DeepSeek's own /chat/completions endpoint is genuinely stateless - unlike Claude/Qwen, there is no
        # server-side conversation handle at all, so continuity here means this application storing and
        # replaying the growing conversation itself (a local transcript file), not a small marker/pointer.
        # DEEPSEEK_TRANSCRIPT_MAX_BYTES is a size safety net on that file - once the persisted transcript's own
        # serialized size exceeds this many bytes, the oldest complete turns are dropped until back under the
        # cap, never trimming below the single most-recently-appended turn.
        # DEEPSEEK_SESSION_TTL_DAYS is the time-based counterpart, mirroring QWEN_SESSION_TTL_DAYS: the transcript
        # is discarded once it is this many days old, measured from its own original creation (an absolute age,
        # not reset by activity). It is a plain day count and is not aligned to SESSION_RESET_TIME (see Session Reset below) - that reset already wipes the transcript, so this TTL is only a backstop. Alignment was removed 2026-09-20.
        DEFAULT_DEEPSEEK_TRANSCRIPT_MAX_BYTES                   = 200000
        DEFAULT_DEEPSEEK_SESSION_TTL_DAYS                       = 2
        self.DEEPSEEK_TRANSCRIPT_MAX_BYTES                      = get_env_int("DEEPSEEK_TRANSCRIPT_MAX_BYTES", DEFAULT_DEEPSEEK_TRANSCRIPT_MAX_BYTES)
        self.DEEPSEEK_SESSION_TTL_DAYS                          = get_env_int("DEEPSEEK_SESSION_TTL_DAYS", DEFAULT_DEEPSEEK_SESSION_TTL_DAYS)

        # Agent Session Platform (see utils_agents/services/claude_session_service.py)
        # Global, provider-agnostic timeouts for any always-on, persistent-connection agent session platform -
        # not specific to Claude, even though it's the only provider with one implemented today.
        # AGENT_QUERY_TIMEOUT_SECONDS is also the one shared per-query timeout for every one-shot provider path:
        # claude_interface.py's own API path, and qwen_interface.py's/deepseek_interface.py's HTTP calls (each
        # adds a 10s margin for its own outer bound) - one value across all providers, not one per provider.
        DEFAULT_AGENT_QUERY_TIMEOUT_SECONDS                     = 900
        DEFAULT_AGENT_SHUTDOWN_TIMEOUT_SECONDS                  = 30
        self.AGENT_QUERY_TIMEOUT_SECONDS                        = get_env_int("AGENT_QUERY_TIMEOUT_SECONDS", DEFAULT_AGENT_QUERY_TIMEOUT_SECONDS)
        self.AGENT_SHUTDOWN_TIMEOUT_SECONDS                     = get_env_int("AGENT_SHUTDOWN_TIMEOUT_SECONDS", DEFAULT_AGENT_SHUTDOWN_TIMEOUT_SECONDS)

        # API Retry (see utils_agents/api_retry.py)
        # One shared value across every one-shot HTTP LLM provider (deepseek_interface.py, qwen_interface.py), same convention as AGENT_QUERY_TIMEOUT_SECONDS above - not one per provider.
        # API_RETRY_MAX_ATTEMPTS is the total number of attempts including the first, so 3 means one initial try plus up to two retries. 1 disables retrying.
        # API_RETRY_BASE_DELAY_SECONDS is the first backoff delay in seconds - each further retry doubles it, plus jitter, capped at 30s.
        # Only transient failures (HTTP 429/500/502/503/504 and connection-level errors) are retried - a timeout or any other 4xx never is.
        # API_RETRY_TOTAL_BUDGET_SECONDS bounds when a new attempt may start - a retry is skipped once the time already spent plus its backoff would reach it. It never cancels an attempt in flight, so the worst case is this value plus one attempt's own timeout (AGENT_QUERY_TIMEOUT_SECONDS + 10). The default matches AGENT_QUERY_TIMEOUT_SECONDS's own default rather than following it, so raising that timeout does not raise this budget with it.
        DEFAULT_API_RETRY_MAX_ATTEMPTS                          = 3
        DEFAULT_API_RETRY_BASE_DELAY_SECONDS                    = 2
        DEFAULT_API_RETRY_TOTAL_BUDGET_SECONDS                  = 120
        self.API_RETRY_MAX_ATTEMPTS                             = get_env_int("API_RETRY_MAX_ATTEMPTS", DEFAULT_API_RETRY_MAX_ATTEMPTS)
        self.API_RETRY_BASE_DELAY_SECONDS                       = get_env_int("API_RETRY_BASE_DELAY_SECONDS", DEFAULT_API_RETRY_BASE_DELAY_SECONDS)
        self.API_RETRY_TOTAL_BUDGET_SECONDS                     = get_env_int("API_RETRY_TOTAL_BUDGET_SECONDS", DEFAULT_API_RETRY_TOTAL_BUDGET_SECONDS)

        # Agent Library Files - fixed filesystem layout and placeholder tokens, not environment-driven.
        # LIBRARIES_DIR is computed once here, relative to this file's own location, rather than each of the
        # several files that need it independently re-deriving the same absolute path via its own .parent
        # chain (previously done in agent_interface.py and claude_session_service.py, at two different relative
        # depths, both resolving to this same directory - a duplication risk if either file ever moved).
        self.LIBRARIES_DIR                                      = Path(__file__).resolve().parent / "libraries"
        # Shared, provider-agnostic persona/character-text root (libraries/persona/<call_name>.md) - see
        # utils_agents/agent_persona.py::load_persona_text(). Deliberately not nested under any single
        # <llm_type>/ folder, since this text is meant to be referenced identically from any provider's own
        # library file via PERSONA_PLACEHOLDER, not owned by one provider.
        self.PERSONA_DIR                                        = self.LIBRARIES_DIR / "persona"
        # Placeholder tokens a library file's own persona/system-prompt text may use, substituted at load time.
        self.BOT_NAME_PLACEHOLDER                               = "{{BOT_NAME}}"
        self.PERSONA_PLACEHOLDER                                = "{{PERSONA}}"

        # Bot Identity
        DEFAULT_TELEGRAM_BOT_NAME                               = ""
        self.TELEGRAM_BOT_NAME                                  = os.getenv("TELEGRAM_BOT_NAME") or DEFAULT_TELEGRAM_BOT_NAME

        # Queue Connection
        DEFAULT_Q_HOST                                          = "chatbot-rabbitmq"
        DEFAULT_Q_USER                                          = ""
        DEFAULT_Q_PASSWORD                                      = ""
        DEFAULT_Q_PORT                                          = 5672
        DEFAULT_Q_VHOST                                         = "chatbot_vhost"
        DEFAULT_Q_CHANNEL_IN                                    = "telegram_gateway_outbound_queue"
        DEFAULT_Q_CHANNEL_OUT                                   = "telegram_gateway_inbound_queue"
        DEFAULT_Q_PUSH_MAX_ATTEMPTS                             = 30
        DEFAULT_Q_PUSH_RETRY_DELAY                              = 1
        DEFAULT_Q_HEARTBEAT                                     = 600
        DEFAULT_Q_BLOCKED_CONNECTION_TIMEOUT                    = 300
        DEFAULT_Q_CONSUME_RETRY_DELAY                           = 1
        DEFAULT_Q_CONSUME_MAX_ATTEMPTS                          = 5
        DEFAULT_Q_CONSUMER_STOP_TIMEOUT                         = 10
        DEFAULT_Q_CONNECT_RETRY_DELAY_SECONDS                   = 5
        self.Q_HOST                                             = os.getenv("Q_HOST") or DEFAULT_Q_HOST
        self.Q_USER                                             = os.getenv("Q_USER") or DEFAULT_Q_USER
        self.Q_PASSWORD                                         = os.getenv("Q_PASSWORD") or DEFAULT_Q_PASSWORD
        self.Q_PORT                                             = get_env_int("Q_PORT", DEFAULT_Q_PORT)
        self.Q_VHOST                                            = os.getenv("Q_VHOST") or DEFAULT_Q_VHOST
        self.Q_CHANNEL_IN                                       = os.getenv("Q_CHANNEL_IN") or DEFAULT_Q_CHANNEL_IN
        self.Q_CHANNEL_OUT                                      = os.getenv("Q_CHANNEL_OUT") or DEFAULT_Q_CHANNEL_OUT
        self.Q_PUSH_MAX_ATTEMPTS                                = get_env_int("Q_PUSH_MAX_ATTEMPTS", DEFAULT_Q_PUSH_MAX_ATTEMPTS)
        self.Q_PUSH_RETRY_DELAY                                 = get_env_int("Q_PUSH_RETRY_DELAY", DEFAULT_Q_PUSH_RETRY_DELAY)
        self.Q_HEARTBEAT                                        = get_env_int("Q_HEARTBEAT", DEFAULT_Q_HEARTBEAT)
        self.Q_BLOCKED_CONNECTION_TIMEOUT                       = get_env_int("Q_BLOCKED_CONNECTION_TIMEOUT", DEFAULT_Q_BLOCKED_CONNECTION_TIMEOUT)
        self.Q_CONSUME_RETRY_DELAY                              = get_env_int("Q_CONSUME_RETRY_DELAY", DEFAULT_Q_CONSUME_RETRY_DELAY)
        self.Q_CONSUME_MAX_ATTEMPTS                             = get_env_int("Q_CONSUME_MAX_ATTEMPTS", DEFAULT_Q_CONSUME_MAX_ATTEMPTS)
        self.Q_CONSUMER_STOP_TIMEOUT                            = get_env_int("Q_CONSUMER_STOP_TIMEOUT", DEFAULT_Q_CONSUMER_STOP_TIMEOUT)
        self.Q_CONNECT_RETRY_DELAY_SECONDS                      = get_env_int("Q_CONNECT_RETRY_DELAY_SECONDS", DEFAULT_Q_CONNECT_RETRY_DELAY_SECONDS)

        # SMTP / Mailer
        DEFAULT_SMTP_ENABLE_MAILER                              = False
        DEFAULT_SMTP_FORCE_SSL                                  = False
        DEFAULT_SMTP_AUTH_TYPE                                  = "LOGIN"
        DEFAULT_SMTP_SKIP_TLS                                   = False
        DEFAULT_SMTP_HOST                                       = ""
        DEFAULT_SMTP_PORT                                       = 587
        DEFAULT_SMTP_FROM_EMAIL                                 = ""
        DEFAULT_SMTP_TO_EMAIL                                   = ""
        DEFAULT_SMTP_USERNAME                                   = ""
        DEFAULT_SMTP_PASSWORD                                   = ""
        self.SMTP_ENABLE_MAILER                                 = get_env_bool("SMTP_ENABLE_MAILER", DEFAULT_SMTP_ENABLE_MAILER)
        self.SMTP_FORCE_SSL                                     = get_env_bool("SMTP_FORCE_SSL", DEFAULT_SMTP_FORCE_SSL)
        self.SMTP_AUTH_TYPE                                     = os.getenv("SMTP_AUTH_TYPE") or DEFAULT_SMTP_AUTH_TYPE
        self.SMTP_SKIP_TLS                                      = get_env_bool("SMTP_SKIP_TLS", DEFAULT_SMTP_SKIP_TLS)
        self.SMTP_HOST                                          = os.getenv("SMTP_HOST") or DEFAULT_SMTP_HOST
        self.SMTP_PORT                                          = get_env_int("SMTP_PORT", DEFAULT_SMTP_PORT)
        self.SMTP_FROM_EMAIL                                    = os.getenv("SMTP_FROM_EMAIL") or DEFAULT_SMTP_FROM_EMAIL
        self.SMTP_TO_EMAIL                                      = os.getenv("SMTP_TO_EMAIL") or DEFAULT_SMTP_TO_EMAIL
        self.SMTP_USERNAME                                      = os.getenv("SMTP_USERNAME") or DEFAULT_SMTP_USERNAME
        self.SMTP_PASSWORD                                      = os.getenv("SMTP_PASSWORD") or DEFAULT_SMTP_PASSWORD

        # gateway_alert Throttle
        DEFAULT_GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS           = 86400
        self.GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS              = get_env_int("GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS", DEFAULT_GATEWAY_ALERT_NOTIFY_COOLDOWN_SECONDS)

        # Redis Retry
        DEFAULT_REDIS_TASK_MAX_ATTEMPTS                         = 5
        DEFAULT_REDIS_TASK_RETRY_DELAY                          = 1
        self.REDIS_TASK_MAX_ATTEMPTS                            = get_env_int("REDIS_TASK_MAX_ATTEMPTS", DEFAULT_REDIS_TASK_MAX_ATTEMPTS)
        self.REDIS_TASK_RETRY_DELAY                             = get_env_int("REDIS_TASK_RETRY_DELAY", DEFAULT_REDIS_TASK_RETRY_DELAY)

        # Session Routing
        DEFAULT_SESSION_INBOX_MAX_SIZE                          = 100
        self.SESSION_INBOX_MAX_SIZE                             = get_env_int("SESSION_INBOX_MAX_SIZE", DEFAULT_SESSION_INBOX_MAX_SIZE)
        self.SESSION_DIR                                        = self.DATA_DIR / "sessions"

        # Media Attachments (see utils_session/media_download.py, §19 "Media attachments", CODE_TODO.md)
        # Downloaded attachments live in <SESSION_DIR>/<session_id>/<SESSION_FILES_DIRNAME>/, a sibling of the per-Call chat directories, so clear_session_directory() and the startup sweep remove them with the session. Fixed layout, not environment-driven.
        # MEDIA_MAX_BYTES defaults to Telegram's own 20 MB bot download limit.
        # MEDIA_DOWNLOAD_TIMEOUT_SECONDS bounds both a single network read and one attempt's total time.
        # MEDIA_DOWNLOAD_MAX_ATTEMPTS is the total number of attempts including the first. 1 disables retrying. Only transient failures are retried, never a timeout.
        # MEDIA_ALLOWED_HOSTS limits where a media URL may point, because the URL embeds telegram_gateway's bot token. Add the host of telegram_gateway's TELEGRAM_API_BASE_URL if it is not Telegram's own.
        self.SESSION_FILES_DIRNAME                              = "files"
        DEFAULT_MEDIA_MAX_BYTES                                 = 20 * 1024 * 1024
        DEFAULT_MEDIA_DOWNLOAD_TIMEOUT_SECONDS                  = 60
        DEFAULT_MEDIA_DOWNLOAD_MAX_ATTEMPTS                     = 3
        DEFAULT_MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS              = 2
        DEFAULT_MEDIA_ALLOWED_HOSTS                             = "api.telegram.org"
        self.MEDIA_MAX_BYTES                                    = get_env_int("MEDIA_MAX_BYTES", DEFAULT_MEDIA_MAX_BYTES)
        self.MEDIA_DOWNLOAD_TIMEOUT_SECONDS                     = get_env_int("MEDIA_DOWNLOAD_TIMEOUT_SECONDS", DEFAULT_MEDIA_DOWNLOAD_TIMEOUT_SECONDS)
        self.MEDIA_DOWNLOAD_MAX_ATTEMPTS                        = get_env_int("MEDIA_DOWNLOAD_MAX_ATTEMPTS", DEFAULT_MEDIA_DOWNLOAD_MAX_ATTEMPTS)
        self.MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS                 = get_env_int("MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS", DEFAULT_MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS)
        self.MEDIA_ALLOWED_HOSTS                                = get_env_list("MEDIA_ALLOWED_HOSTS", DEFAULT_MEDIA_ALLOWED_HOSTS)

        # Media Attachments - fixed download internals, not environment-driven.
        # MEDIA_CHUNK_BYTES is how much of a response is read at a time, MEDIA_MAX_BACKOFF_SECONDS caps any single wait between download attempts.
        # MEDIA_EXTENSION_PATTERN is the only shape of file extension a download may be stored under, and MEDIA_UNSAFE_FILENAME_CHARACTERS matches every character replaced when a task_id is used in a filename.
        self.MEDIA_CHUNK_BYTES                                  = 64 * 1024
        self.MEDIA_MAX_BACKOFF_SECONDS                          = 30
        self.MEDIA_EXTENSION_PATTERN                            = re.compile(r"^\.[a-z0-9]{1,8}$")
        self.MEDIA_UNSAFE_FILENAME_CHARACTERS                   = re.compile(r"[^A-Za-z0-9_-]")

        # Media Attachment Whitelists (see utils_session/media_download.py)
        # The file extensions a download may be stored under, one list per kind telegram_gateway can send: image_url, video_url and file_url. An extension not listed for its kind is rejected before anything is written.
        # The gateway classifies purely by Telegram message field and supplies no filename or MIME type, so this is the only type check, and it looks at the extension alone. It does not inspect the content.
        # A photo or video sent as a document arrives as a file, so it is checked against the file list, not the image or video list. Add its extensions to MEDIA_ALLOWED_FILE_EXTENSIONS to accept it.
        # Deliberately excluded: archives (zip, rar, 7z, tar, gz), executables and installers (exe, msi, apk, bat, cmd, sh, dll, so, jar) and Office macro formats (docm, xlsm, pptm).
        # Image defaults follow OpenAI's documented image input formats (PNG, JPEG, WEBP, GIF). Qwen's accepted formats are unconfirmed (BS-32).
        # Each value is a comma-separated list. A leading dot is optional and case is ignored.
        DEFAULT_MEDIA_ALLOWED_IMAGE_EXTENSIONS                  = ".jpg,.jpeg,.png,.webp,.gif"
        DEFAULT_MEDIA_ALLOWED_VIDEO_EXTENSIONS                  = ".mp4,.mov,.m4v,.webm,.mkv"
        DEFAULT_MEDIA_ALLOWED_FILE_EXTENSIONS                   = ".pdf,.txt,.md,.csv,.tsv,.json,.xml,.yaml,.yml,.log,.html,.rtf,.docx,.xlsx,.pptx,.py,.js,.ts,.java,.c,.cpp,.h,.go,.rs,.sql"
        self.MEDIA_ALLOWED_EXTENSIONS                           = {
            "image": get_env_extensions("MEDIA_ALLOWED_IMAGE_EXTENSIONS", DEFAULT_MEDIA_ALLOWED_IMAGE_EXTENSIONS),
            "video": get_env_extensions("MEDIA_ALLOWED_VIDEO_EXTENSIONS", DEFAULT_MEDIA_ALLOWED_VIDEO_EXTENSIONS),
            "file": get_env_extensions("MEDIA_ALLOWED_FILE_EXTENSIONS", DEFAULT_MEDIA_ALLOWED_FILE_EXTENSIONS)
        }

        # Repository Workspace (see §6 "Workspace / repository access", CODE_TODO.md - Phase 1, 2026-09-23)
        # A persistent, per-repository git workspace, deliberately a sibling of SESSION_DIR under DATA_DIR, not
        # nested inside it - shared by every LLM provider/Call (not per-provider, unlike bot_directory), one
        # subdirectory per repository, named after the repository it was pulled from (Phase 2, not yet built).
        # Lifetime is the application's own - the entire lifetime of the deployment until an admin destroys it
        # directly on the host, never wiped by clear_all_session_directories() or any other startup/reset sweep
        # the way SESSION_DIR's own children are - see main.py's own WORKSPACE_DIR.mkdir() call and
        # utils_session/session_worker.py's own header Notes for the explicit exemption.
        # In dev, this already persists on the host for free, since compose.dev.yml bind-mounts the whole
        # bot_sanctuary_application directory (data/ included) - no separate mount was added for this path.
        # Prod has no equivalent bind mount at all yet (no compose.prod.yml exists in this repository), so
        # WORKSPACE_DIR does not yet survive a prod container recreation - a known, accepted gap for now, to be
        # closed whenever prod's own deployment/volume mechanism is actually built.
        self.WORKSPACE_DIR                                      = self.DATA_DIR / "repositories"

        # Git Hosts (see §6 "Workspace / repository access", CODE_TODO.md - Phase 2, 2026-09-24)
        # GIT_HOSTS is the authoritative, comma-separated list of git host domains this application may pull
        # from/push to (e.g. "gitea.example.com,github.com") - every other Phase 2 git setting is derived from
        # these exact domains, not independently discovered, so a typo here simply leaves that domain
        # unresolvable rather than silently inventing one.
        # Plain domains only - no scheme, no port. A non-standard SSH port is never configured here: it is read
        # from the clone URL a user actually sends (ssh://git@gitea.example.com:2222/owner/repo.git), the same
        # way a plain `git clone` would - see utils_workspace/repository_pull.py.
        # GIT_SSH_DIR is a sibling of WORKSPACE_DIR/SESSION_DIR under DATA_DIR, not a second Docker mount - see
        # utils_workspace/git_hosts.py's own header Notes for the full generation/sync design. Its ssh_config
        # file and the deploy keypair each Host block references are generated automatically by this
        # application's own startup routine (utils_workspace/git_hosts.py::sync_git_hosts(), called from
        # initialise.py) - one generated "<uuid>-pull"/"<uuid>-push" Host alias pair per GIT_HOSTS domain,
        # sharing one keypair. This is deliberately still not something the LLM-facing Call pipeline/agents can
        # reach - it is plain deterministic application code, entirely separate from anything an LLM prompt or
        # tool call can trigger, keeping the "bots must not have access to credentials" constraint intact while
        # still automating generation, and keeping this application's own git filesystem access confined to one
        # directory tree (WORKSPACE_DIR) the same way SESSION_DIR/WORKSPACE_DIR themselves already are.
        DEFAULT_GIT_HOSTS                                       = ""
        self.GIT_HOSTS                                          = get_env_list("GIT_HOSTS", DEFAULT_GIT_HOSTS)
        self.GIT_SSH_DIR                                        = self.DATA_DIR / "git_ssh"

        DEFAULT_SESSION_SHUTDOWN_TIMEOUT_SECONDS                = 30
        self.SESSION_SHUTDOWN_TIMEOUT_SECONDS                   = get_env_int("SESSION_SHUTDOWN_TIMEOUT_SECONDS", DEFAULT_SESSION_SHUTDOWN_TIMEOUT_SECONDS, minimum=0)

        # Session Reset (see utils_session/session_worker.py::trigger_timed_session_reset())
        # Optional daily timed global session reset - this application decides and fires it itself, on its own schedule.
        # Empty (the default) means no timed reset at all.
        # Accepts either a 24-hour ("13:00") or a 12-hour ("1:00pm") clock value - see get_env_time() for the exact parsing rules.
        # Interpreted as a wall-clock time in settings.TZ (see above), not whatever zone the host/container happens to be running in.
        # No LLM provider's own session-expiry logic aligns to this any more - qwen_interface.py's and deepseek_interface.py's local TTL cutoffs are plain day counts (alignment removed 2026-09-20), since this reset already clears their marker/transcript along with the whole session directory.
        DEFAULT_SESSION_RESET_TIME                              = ""
        self.SESSION_RESET_TIME                                 = get_env_time("SESSION_RESET_TIME", DEFAULT_SESSION_RESET_TIME)

        # Redis Connection
        DEFAULT_REDIS_HOST                                      = "chatbot-redis"
        DEFAULT_REDIS_PORT                                      = 6379
        DEFAULT_REDIS_USERNAME                                  = ""
        DEFAULT_REDIS_PASSWORD                                  = ""
        DEFAULT_REDIS_DB                                        = 1
        DEFAULT_REDIS_SOCKET_CONNECT_TIMEOUT                    = 5
        DEFAULT_REDIS_SOCKET_TIMEOUT                            = 5
        DEFAULT_REDIS_SOCKET_KEEPALIVE                          = True
        DEFAULT_REDIS_HEALTH_CHECK_INTERVAL                     = 30
        self.REDIS_HOST                                         = os.getenv("REDIS_HOST") or DEFAULT_REDIS_HOST
        self.REDIS_PORT                                         = get_env_int("REDIS_PORT", DEFAULT_REDIS_PORT)
        self.REDIS_USERNAME                                     = os.getenv("REDIS_USERNAME") or DEFAULT_REDIS_USERNAME
        self.REDIS_PASSWORD                                     = os.getenv("REDIS_PASSWORD") or DEFAULT_REDIS_PASSWORD
        self.REDIS_DB                                           = get_env_int("REDIS_DB", DEFAULT_REDIS_DB, minimum=0)
        self.REDIS_SOCKET_CONNECT_TIMEOUT                       = get_env_int("REDIS_SOCKET_CONNECT_TIMEOUT", DEFAULT_REDIS_SOCKET_CONNECT_TIMEOUT)
        self.REDIS_SOCKET_TIMEOUT                               = get_env_int("REDIS_SOCKET_TIMEOUT", DEFAULT_REDIS_SOCKET_TIMEOUT)
        self.REDIS_SOCKET_KEEPALIVE                             = get_env_bool("REDIS_SOCKET_KEEPALIVE", DEFAULT_REDIS_SOCKET_KEEPALIVE)
        self.REDIS_HEALTH_CHECK_INTERVAL                        = get_env_int("REDIS_HEALTH_CHECK_INTERVAL", DEFAULT_REDIS_HEALTH_CHECK_INTERVAL)

        # Postgres Connection
        DEFAULT_DB_HOST                                         = "chatbot-postgres"
        DEFAULT_DB_PORT                                         = 5432
        DEFAULT_DB_DATABASE                                     = "chatbot_db"
        DEFAULT_DB_USER                                         = ""
        DEFAULT_DB_PASSWORD                                     = ""
        DEFAULT_DB_POOL_MIN_CONN                                = 5
        DEFAULT_DB_POOL_MAX_CONN                                = 20
        DEFAULT_DB_POOL_MAX_RETRY                               = 5
        DEFAULT_DB_QUEUE_TIMEOUT_SECONDS                        = 30
        DEFAULT_DB_QUEUE_DRAIN_SECONDS                          = 5
        DEFAULT_DB_CONNECT_TIMEOUT_SECONDS                      = 10
        DEFAULT_DB_CONNECT_RETRY_DELAY_SECONDS                  = 5
        self.DB_HOST                                            = os.getenv("DB_HOST") or DEFAULT_DB_HOST
        self.DB_PORT                                            = get_env_int("DB_PORT", DEFAULT_DB_PORT)
        self.DB_DATABASE                                        = os.getenv("DB_DATABASE") or DEFAULT_DB_DATABASE
        self.DB_USER                                            = os.getenv("DB_USER") or DEFAULT_DB_USER
        self.DB_PASSWORD                                        = os.getenv("DB_PASSWORD") or DEFAULT_DB_PASSWORD
        self.DB_POOL_MIN_CONN                                   = get_env_int("DB_POOL_MIN_CONN", DEFAULT_DB_POOL_MIN_CONN)
        self.DB_POOL_MAX_CONN                                   = get_env_int("DB_POOL_MAX_CONN", DEFAULT_DB_POOL_MAX_CONN)
        self.DB_POOL_MAX_RETRY                                  = get_env_int("DB_POOL_MAX_RETRY", DEFAULT_DB_POOL_MAX_RETRY)
        self.DB_QUEUE_TIMEOUT_SECONDS                           = get_env_int("DB_QUEUE_TIMEOUT_SECONDS", DEFAULT_DB_QUEUE_TIMEOUT_SECONDS)
        self.DB_QUEUE_DRAIN_SECONDS                             = get_env_int("DB_QUEUE_DRAIN_SECONDS", DEFAULT_DB_QUEUE_DRAIN_SECONDS)
        self.DB_CONNECT_TIMEOUT_SECONDS                         = get_env_int("DB_CONNECT_TIMEOUT_SECONDS", DEFAULT_DB_CONNECT_TIMEOUT_SECONDS)
        self.DB_CONNECT_RETRY_DELAY_SECONDS                     = get_env_int("DB_CONNECT_RETRY_DELAY_SECONDS", DEFAULT_DB_CONNECT_RETRY_DELAY_SECONDS)

def get_env_int(name: str, default: int, minimum: int = 1) -> int:
        """
        Reads an integer environment variable, falling back to default if unset or invalid, clamped to minimum.

        Args:
            name (str):
                Environment variable name.

            default (int):
                Fallback if unset or invalid.

            minimum (int, optional):
                Lowest allowed value. Defaults to 1.

        Returns:
            int:
                Parsed value, clamped to minimum.
        """
        try:
            value = int(os.getenv(name) or default)
            return max(minimum, value)
        except ValueError:
            return max(minimum, default)

def get_env_bool(name: str, default: bool) -> bool:
        """
        Reads a boolean environment variable, falling back to default if unset.

        Args:
            name (str):
                Environment variable name.

            default (bool):
                Fallback if unset.

        Returns:
            bool:
                True only if the env var is set and equals "true" (case-insensitive); otherwise default.
        """
        value = os.getenv(name)
        return default if value is None else value.strip().lower() == "true"

def get_env_list(name: str, default: str = "") -> "tuple[str, ...]":
        """
        Reads a comma-separated environment variable into a tuple of trimmed, non-empty values.

        Args:
            name (str):
                Environment variable name.

            default (str, optional):
                Fallback raw comma-separated value if unset. Defaults to "" (an empty tuple).

        Returns:
            tuple[str, ...]:
                Each comma-separated entry, trimmed of surrounding whitespace, with empty entries dropped -
                preserves the given order, does not deduplicate.
        """
        raw_value = os.getenv(name) or default
        return tuple(entry.strip() for entry in raw_value.split(",") if entry.strip())

def get_env_extensions(name: str, default: str = "") -> "frozenset[str]":
        """
        Reads a comma-separated environment variable of file extensions into a normalised set.

        Args:
            name (str):
                Environment variable name.

            default (str, optional):
                Fallback raw comma-separated value if unset. Defaults to "" (an empty set).

        Returns:
            frozenset[str]:
                Each entry lower-cased with exactly one leading dot, so "PNG", ".png" and "..png" all become ".png".
        """
        return frozenset("." + entry.lstrip(".").lower() for entry in get_env_list(name, default) if entry.lstrip("."))

def get_env_timezone(name: str, default: str) -> ZoneInfo:
        """
        Reads an IANA timezone name environment variable, falling back to default if unset or unrecognised.

        Args:
            name (str):
                Environment variable name.

            default (str):
                Fallback IANA timezone name if unset or invalid - must itself be a valid zone (e.g. "UTC").

        Returns:
            ZoneInfo:
                The resolved timezone.

        Notes:
            - Falls back to default, silently, on an unrecognised zone name - same "disable/fall back rather than crash" convention as get_env_int()/get_env_bool() in this file.
            - Requires the tzdata PyPI package on a base image with no system IANA timezone database (e.g. python:3.12.4-slim) - zoneinfo falls back to it automatically.
            - Catches ZoneInfoNotFoundError, ValueError, and OSError, not just ZoneInfoNotFoundError - a malformed key (e.g. an absolute path, or a tzdata directory rather than a leaf zone such as "America" instead of "America/New_York") can raise any of the three.
        """
        raw_value = os.getenv(name) or default
        try:
            return ZoneInfo(raw_value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return ZoneInfo(default)

# Matches "H:MM"/"HH:MM", optionally followed by "am"/"pm" (case-insensitive, with or without a space).
# The am/pm group is what distinguishes a 24-hour value from a 12-hour one - see get_env_time().
_TIME_PATTERN = re.compile(r"^(\d{1,2}):(\d{2})\s*([AaPp][Mm])?$")

def get_env_time(name: str, default: str = "") -> time | None:
        """
        Reads a wall-clock time environment variable, accepting either a 24-hour or a 12-hour clock value.

        Args:
            name (str):
                Environment variable name.

            default (str, optional):
                Fallback raw value if unset. Defaults to "" (no timed value at all).

        Returns:
            time | None:
                The parsed time, or None if unset/blank/unparsable.

        Notes:
            - No am/pm suffix is always read as a 24-hour hour (0-23) - e.g. "13:00" is 1pm, "09:00" is 9am.
            - An am/pm suffix is read as a 12-hour hour (1-12) and converted the usual way, with one deliberate exception: an hour of 12 - "12:00am" as much as "12:00pm" - is always taken to mean noon, never midnight. Midnight can only be expressed via the 24-hour form ("00:00").
            - Returns a plain time with no tzinfo of its own - the caller is responsible for interpreting it against settings.TZ, not the container's raw local time.
            - Falls back to None (not default re-parsed) on anything unparsable - an invalid value disables the timed feature it configures rather than risking a silently-wrong time.
        """
        raw_value = (os.getenv(name) or default).strip()
        if not raw_value:
            return None

        match = _TIME_PATTERN.match(raw_value)
        if not match:
            return None

        hour, minute, meridiem = int(match.group(1)), int(match.group(2)), match.group(3)
        if not (0 <= minute <= 59):
            return None
        elif meridiem is None:
            if not (0 <= hour <= 23):
                return None
            else:
                return time(hour, minute)
        else:
            if not (1 <= hour <= 12):
                return None
            elif hour == 12:
                # Both "12:00am" and "12:00pm" mean noon here - see this function's own docstring Notes.
                return time(12, minute)
            elif meridiem.lower() == "pm":
                return time(hour + 12, minute)
            else:
                return time(hour, minute)

settings = Settings()
