"""Tiny GitHub contents-API client for the Shared Brain repo.

Standard library only (urllib), so the plugin installs with no extra
dependencies. Every call is pinned to ONE repository, read from
``SHARED_BRAIN_REPO`` (default ``David473443/shared-brain``). The token is
read from ``SHARED_BRAIN_TOKEN`` at call time and is never logged or
returned to the model.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_REPO = "David473443/shared-brain"
DEFAULT_BRANCH = "main"
API_ROOT = "https://api.github.com"
_TIMEOUT = 20

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class SharedBrainError(Exception):
    """A readable error for the model (never contains the token)."""


class ConflictError(SharedBrainError):
    """The file changed on GitHub between our read and our write."""


def repo_name() -> str:
    repo = (os.environ.get("SHARED_BRAIN_REPO") or DEFAULT_REPO).strip()
    if not _REPO_RE.match(repo):
        raise SharedBrainError("SHARED_BRAIN_REPO must look like owner/repo")
    return repo


def branch_name() -> str:
    return (os.environ.get("SHARED_BRAIN_BRANCH") or DEFAULT_BRANCH).strip() or DEFAULT_BRANCH


def _token() -> str:
    token = (os.environ.get("SHARED_BRAIN_TOKEN") or "").strip()
    if not token:
        raise SharedBrainError(
            "SHARED_BRAIN_TOKEN is not set on this server. Ask David to add the "
            "GitHub key to ~/.hermes/.env and restart Hermes. Never ask for the key in chat."
        )
    return token


def has_token() -> bool:
    return bool((os.environ.get("SHARED_BRAIN_TOKEN") or "").strip())


def clean_path(path: Optional[str], *, allow_root: bool = False) -> str:
    """Normalise a repo-relative path and refuse anything that escapes it."""
    raw = (path or "").strip().replace("\\", "/")
    raw = raw.strip("/")
    if not raw:
        if allow_root:
            return ""
        raise SharedBrainError("path is required")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise SharedBrainError("path may not contain '..'")
    if parts and parts[0] == ".git":
        raise SharedBrainError("path may not point inside .git")
    return "/".join(parts)


def _request(method: str, url: str, body: Optional[dict] = None) -> Tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {_token()}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "hermes-shared-brain-plugin")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8") or "null"
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except Exception:
            payload = {}
        return exc.code, payload
    except urllib.error.URLError as exc:
        raise SharedBrainError(f"Could not reach GitHub: {exc.reason}") from None


def _contents_url(path: str) -> str:
    quoted = urllib.parse.quote(path, safe="/")
    return f"{API_ROOT}/repos/{repo_name()}/contents/{quoted}"


def _explain(status: int, payload: Any, path: str) -> SharedBrainError:
    msg = payload.get("message", "") if isinstance(payload, dict) else ""
    if status == 401:
        return SharedBrainError("GitHub refused the key (401). It may be wrong or expired; David needs to make a new one.")
    if status == 403:
        return SharedBrainError(f"GitHub says the key has no permission for this (403). {msg}".strip())
    if status == 404:
        return SharedBrainError(f"Not found in {repo_name()}: {path or '/'} (404). If the repo itself is missing, the key may not include it.")
    return SharedBrainError(f"GitHub error {status} for {path or '/'}: {msg}".strip())


def get_file(path: str) -> Tuple[str, Optional[str]]:
    """Return (text, sha). Raises SharedBrainError on 404 and other errors."""
    url = _contents_url(path) + "?" + urllib.parse.urlencode({"ref": branch_name()})
    status, payload = _request("GET", url)
    if status != 200:
        raise _explain(status, payload, path)
    if isinstance(payload, list):
        raise SharedBrainError(f"{path} is a folder. Use shared_brain_list for folders.")
    if payload.get("type") != "file":
        raise SharedBrainError(f"{path} is not a normal file")
    encoded = payload.get("content") or ""
    text = base64.b64decode(encoded).decode("utf-8", errors="replace")
    return text, payload.get("sha")


def file_exists(path: str) -> Optional[str]:
    """Return the file's sha if it exists, else None."""
    url = _contents_url(path) + "?" + urllib.parse.urlencode({"ref": branch_name()})
    status, payload = _request("GET", url)
    if status == 404:
        return None
    if status != 200:
        raise _explain(status, payload, path)
    if isinstance(payload, dict) and payload.get("type") == "file":
        return payload.get("sha")
    raise SharedBrainError(f"{path} exists but is not a file")


def list_dir(path: str) -> List[Dict[str, Any]]:
    url = _contents_url(path) if path else f"{API_ROOT}/repos/{repo_name()}/contents"
    url += "?" + urllib.parse.urlencode({"ref": branch_name()})
    status, payload = _request("GET", url)
    if status != 200:
        raise _explain(status, payload, path)
    if not isinstance(payload, list):
        raise SharedBrainError(f"{path} is a file, not a folder. Use shared_brain_read.")
    return [
        {"name": item.get("name"), "path": item.get("path"), "type": item.get("type"), "size": item.get("size")}
        for item in payload
    ]


def put_file(path: str, text: str, message: str, sha: Optional[str]) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
        "branch": branch_name(),
    }
    if sha:
        body["sha"] = sha
    status, payload = _request("PUT", _contents_url(path), body)
    if status in (200, 201):
        commit = (payload or {}).get("commit") or {}
        return {"path": path, "commit": (commit.get("sha") or "")[:7]}
    if status in (409, 422) and sha is not None:
        raise ConflictError("The file changed on GitHub while writing")
    if status == 422 and sha is None:
        raise ConflictError("The file was created by someone else while writing")
    raise _explain(status, payload, path)
