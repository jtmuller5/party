"""Where the Party server is, how to reach it, and which Claude Code session this is.

Config: `~/.config/party/client.toml` (`url = "http://host:8140"`, `token = "..."`), or the
environment: `PARTY_URL`, `PARTY_TOKEN` (`PARTY_CLIENT_CONFIG` names another file). With
no token configured, the server's own token file on this machine
(`~/.config/party/token`) is used, so a server and its sessions on one box need no setup.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8140"


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "party"


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "party"


def load() -> tuple[str, str]:
    path = Path(os.environ.get("PARTY_CLIENT_CONFIG") or config_dir() / "client.toml").expanduser()
    data: dict = {}
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        pass
    url = os.environ.get("PARTY_URL") or data.get("url") or DEFAULT_URL
    token = os.environ.get("PARTY_TOKEN") or data.get("token") or ""
    if not token:
        try:
            token = (config_dir() / "token").read_text().strip()
        except OSError:
            pass
    return str(url).rstrip("/"), str(token)


def machine() -> str:
    return socket.gethostname().split(".")[0]


class ServerError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def call(method: str, path: str, body=None, timeout: float = 30):
    url, token = load()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:  # noqa: BLE001
            detail = ""
        raise ServerError(f"{method} {path} failed ({e.code}): {detail}", e.code) from None
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise ServerError(f"the Party server at {url} did not answer: {reason}") from None


# --- Which session is this? ----------------------------------------------------------

def _parent(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=2)
        return int(out.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def _ancestors() -> list[int]:
    out, pid = [], os.getpid()
    for _ in range(40):
        pid = _parent(pid)
        if pid <= 1:
            break
        out.append(pid)
    return out


def claude_sessions_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"


def session_file(session_id: str) -> dict:
    """Claude Code's own record of a session (`~/.claude/sessions/<pid>.json`)."""
    for path in glob.glob(str(claude_sessions_dir() / "*.json")):
        try:
            with open(path) as f:
                s = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(s, dict) and s.get("sessionId") == session_id:
            return s
    return {}


def _cwd_key(cwd: str) -> str:
    return hashlib.sha1(cwd.encode()).hexdigest()[:16]


def remember(session_id: str, cwd: str) -> None:
    """party-hook notes the latest session seen in each folder."""
    d = state_dir() / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{_cwd_key(cwd)}.json").write_text(json.dumps(
        {"session_id": session_id, "cwd": cwd, "t": time.time()}))


def current_session() -> str:
    """This session's id, found the first way that works:

    1. `CLAUDE_CODE_SESSION_ID`, which Claude Code sets in every Bash command it runs.
    2. Claude Code's `~/.claude/sessions/<pid>.json` for a `claude` process that is an
       ancestor of this one.
    3. What `party-hook` last saw in this folder (or the nearest parent folder)."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if sid:
        return sid
    d = claude_sessions_dir()
    for pid in _ancestors():
        try:
            with open(d / f"{pid}.json") as f:
                s = json.load(f)
            if s.get("sessionId"):
                return s["sessionId"]
        except (OSError, ValueError, AttributeError):
            continue
    cwd = os.getcwd()
    while True:
        try:
            s = json.loads((state_dir() / "sessions" / f"{_cwd_key(cwd)}.json").read_text())
            if s.get("session_id"):
                return s["session_id"]
        except (OSError, ValueError):
            pass
        parent = os.path.dirname(cwd)
        if parent == cwd:
            return ""
        cwd = parent


def die(message: str, code: int = 1) -> None:
    print(message, file=sys.stderr)
    sys.exit(code)
