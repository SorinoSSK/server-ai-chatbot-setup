# =============================================================================
# File        : media_download.py
# Description : Downloads user-supplied media from the temporary URLs provided by telegram_gateway into a session's own on-disk directory.
# Author      : SorinoSSK
# Created On  : 2026-10-14
#
# Features    :
#   - Bounded, retried retrieval of a single media item into a session's files directory.
#   - Per-kind extension whitelisting, so only permitted image, video and file types are ever stored.
#   - Description of each retrieved item for hand-off to the LLM providers.
#
# Notes       :
#   - A media URL embeds telegram_gateway's bot token, so it is never logged and never stored.
#   - Failure is reported by returning None and never by raising, leaving the caller to decide how the turn proceeds.
#   - Downloaded content is untrusted, and the recorded MIME type is whatever the remote server claimed.
#   - The whitelist is applied to the file extension only, because the gateway supplies no filename or MIME type, and the content itself is not inspected.
#   - A photo or video sent as a document arrives as a file, so it is checked against the file whitelist.
#   - Files live inside the session's own directory, so the existing session clearing removes them.
#   - See README.md for the media attachment settings.
#
# =============================================================================
# I M P O R T   H E A D E R

import os
import time
import logging
import mimetypes
import http.client
import urllib.error
import urllib.parse
import urllib.request

from dataclasses import dataclass
from pathlib import Path

from ...config import settings
from ..utils_agents.api_retry import RETRYABLE_STATUS_CODES

# =============================================================================
# G L O B A L   V A R I A B L E

logger = logging.getLogger(__name__)

# =============================================================================

@dataclass(frozen=True)
class MediaAttachment:
    """
    One media item successfully downloaded for a session.

    Attributes:
        path (Path):
            Location of the downloaded file inside the session's files directory.

        kind (str):
            Which gateway field the media arrived in - image, video or file.

        mime (str | None):
            Content type claimed by the remote server, if any. Not verified.

        size (int):
            Size of the downloaded file in bytes.

        source_task_id (str):
            task_id of the message the media arrived with.
    """
    path: Path
    kind: str
    mime: str | None
    size: int
    source_task_id: str

class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuses redirects, so a media URL's bot token can never be forwarded to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class _MediaRejected(Exception):
    """Raised internally when a response is permanently unusable, such as exceeding the size cap."""

_opener = urllib.request.build_opener(_NoRedirectHandler)

def _is_permitted_url(url: str) -> bool:
    """
    Determines whether a media URL may be fetched.

    Args:
        url (str):
            The URL supplied by telegram_gateway.

    Returns:
        bool:
            True only for an https URL whose host is listed in settings.MEDIA_ALLOWED_HOSTS.
    """
    parsed = urllib.parse.urlparse(url)
    allowed_hosts = {host.lower() for host in settings.MEDIA_ALLOWED_HOSTS}
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in allowed_hosts

def _resolve_extension(url: str, mime: str | None) -> str:
    """
    Chooses a safe file extension for a downloaded item.

    Args:
        url (str):
            The media URL, used only for its path suffix.

        mime (str | None):
            Content type reported by the server, used when the URL has no usable suffix.

    Returns:
        str:
            A lower-case extension including its dot, or ".bin" if none can be determined safely.
    """
    suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if settings.MEDIA_EXTENSION_PATTERN.match(suffix):
        return suffix
    else:
        guessed = mimetypes.guess_extension(mime) if mime else None
        return guessed if guessed and settings.MEDIA_EXTENSION_PATTERN.match(guessed) else ".bin"

def _fetch_once(url: str, target_dir: Path, stem: str, kind: str) -> dict:
    """
    Makes a single download attempt.

    Args:
        url (str):
            The media URL. Never logged.

        target_dir (Path):
            Existing directory the file is written into.

        stem (str):
            Filename without its extension.

        kind (str):
            One of image, video or file, selecting which extension whitelist applies.

    Returns:
        dict:
            {"path": Path | None, "mime": str | None, "size": int, "retryable": bool}.
            path is None on any failure.

    Notes:
        - Writes to a .part file and renames it on success, so a partial file never looks valid.
        - Rejects an extension outside settings.MEDIA_ALLOWED_EXTENSIONS for the kind before anything is written.
        - Enforces settings.MEDIA_MAX_BYTES both from the declared length and while streaming.
        - Logs only exception types and status codes, never the URL or exception text.
    """
    failure = {"path": None, "mime": None, "size": 0}
    part_path = None
    try:
        with _opener.open(urllib.request.Request(url, method="GET"), timeout=settings.MEDIA_DOWNLOAD_TIMEOUT_SECONDS) as response:
            declared = response.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > settings.MEDIA_MAX_BYTES:
                raise _MediaRejected(f"declared size {declared} exceeds MEDIA_MAX_BYTES")
            else:
                raw_type = response.headers.get("Content-Type")
                mime = raw_type.split(";")[0].strip().lower() if raw_type else None
                extension = _resolve_extension(url, mime)
                if extension not in settings.MEDIA_ALLOWED_EXTENSIONS[kind]:
                    raise _MediaRejected(f"extension {extension!r} is not permitted for kind {kind!r}")
                else:
                    path = target_dir / f"{stem}{extension}"
                    part_path = path.with_name(path.name + ".part")
                    deadline = time.monotonic() + settings.MEDIA_DOWNLOAD_TIMEOUT_SECONDS
                    size = 0
                    with open(part_path, "wb") as handle:
                        while True:
                            chunk = response.read(settings.MEDIA_CHUNK_BYTES)
                            if not chunk:
                                break
                            else:
                                size += len(chunk)
                                if size > settings.MEDIA_MAX_BYTES:
                                    raise _MediaRejected("download exceeds MEDIA_MAX_BYTES")
                                elif time.monotonic() > deadline:
                                    raise TimeoutError("download exceeded MEDIA_DOWNLOAD_TIMEOUT_SECONDS")
                                else:
                                    handle.write(chunk)
                    os.replace(part_path, path)
                    return {"path": path, "mime": mime, "size": size, "retryable": False}
    except urllib.error.HTTPError as error:
        logger.error(f"Media download failed with HTTP {error.code}.")
        return {**failure, "retryable": error.code in RETRYABLE_STATUS_CODES}
    except (urllib.error.URLError, ConnectionError, http.client.IncompleteRead) as error:
        reason = getattr(error, "reason", error)
        logger.error(f"Media download failed at the connection level: {type(reason).__name__}.")
        return {**failure, "retryable": not isinstance(reason, TimeoutError)}
    except TimeoutError:
        logger.error("Media download timed out - not retrying.")
        return {**failure, "retryable": False}
    except _MediaRejected as error:
        logger.error(f"Media download rejected: {error}.")
        return {**failure, "retryable": False}
    except OSError as error:
        logger.error(f"Media download could not be written to disk: {type(error).__name__}.")
        return {**failure, "retryable": False}
    finally:
        if part_path is not None:
            part_path.unlink(missing_ok=True)

def download_media(session_dir: Path, task_id: str, index: int, url: str, kind: str) -> MediaAttachment | None:
    """
    Downloads one media item into the session's files directory.

    Retries transient failures with exponential backoff, and rejects any URL not permitted by settings.MEDIA_ALLOWED_HOSTS.

    Args:
        session_dir (Path):
            The session's own root directory.
            The file is stored in its files subdirectory, created if needed.

        task_id (str):
            task_id of the message the media arrived with.
            Sanitised before use in a filename.

        index (int):
            Position of this item within the turn, keeping filenames unique when several messages are coalesced.

        url (str):
            The temporary media URL supplied by telegram_gateway.

        kind (str):
            One of image, video or file.

    Returns:
        MediaAttachment | None:
            The downloaded item, or None if it could not be retrieved.

    Notes:
        - Never raises.
          Every failure is logged without the URL and reported as None.
        - Blocks the calling thread for the duration, including backoff sleeps, so it is intended for a session's own worker thread.
    """
    try:
        if kind not in settings.MEDIA_ALLOWED_EXTENSIONS:
            logger.error(f"Media download skipped for task_id={task_id}: unrecognised kind {kind!r}.")
            return None
        elif not _is_permitted_url(url):
            logger.error(f"Media download skipped for task_id={task_id}: URL scheme or host is not permitted.")
            return None
        else:
            target_dir = session_dir / settings.SESSION_FILES_DIRNAME
            target_dir.mkdir(parents=True, exist_ok=True)
            stem = f"{settings.MEDIA_UNSAFE_FILENAME_CHARACTERS.sub('_', str(task_id or 'task'))[:64]}_{index}"
            max_attempts = settings.MEDIA_DOWNLOAD_MAX_ATTEMPTS
            for attempt in range(1, max_attempts + 1):
                result = _fetch_once(url, target_dir, stem, kind)
                if result["path"] is not None:
                    logger.info(f"Downloaded {kind} for task_id={task_id}: {result['path'].name} ({result['size']} bytes).")
                    return MediaAttachment(result["path"], kind, result["mime"], result["size"], str(task_id))
                elif not result["retryable"] or attempt >= max_attempts:
                    break
                else:
                    delay = min(settings.MEDIA_DOWNLOAD_RETRY_DELAY_SECONDS * 2 ** (attempt - 1), settings.MEDIA_MAX_BACKOFF_SECONDS)
                    logger.warning(f"Media download for task_id={task_id} failed transiently (attempt {attempt}/{max_attempts}) - retrying in {delay}s.")
                    time.sleep(delay)
            logger.error(f"Media download for task_id={task_id} failed - giving up.")
            return None
    except Exception as error:
        logger.error(f"Media download for task_id={task_id} failed unexpectedly: {type(error).__name__}.")
        return None

# =============================================================================
