"""Server configuration: `~/.config/party/server.toml`, overridden by environment variables.

| Key (toml)          | Env                       | Default                              |
|---------------------|---------------------------|--------------------------------------|
| host                | PARTY_HOST                | 127.0.0.1                            |
| port                | PARTY_PORT                | 8140                                 |
| token               | PARTY_TOKEN               | generated once, saved to `token`     |
| db                  | PARTY_DB                  | ~/.local/share/party/party.db        |
| claude_bin          | PARTY_CLAUDE_BIN          | claude                               |
| skip_permissions    | PARTY_SKIP_PERMISSIONS    | false                                |
| permission_mode     | PARTY_PERMISSION_MODE     | acceptEdits                          |
| name                | PARTY_NAME                | this machine's hostname (display)    |
| machine             | PARTY_MACHINE             | this machine's short hostname: new projects' `machine`, matched against `party-hook`'s |
| turn_timeout        | PARTY_TURN_TIMEOUT        | 21600 (6 h; a stuck-process backstop, not a deadline) |
| repeat_at           | PARTY_REPEAT_AT           | 5 repeated steps before a watcher interruption |
| silence_after       | PARTY_SILENCE_AFTER       | 2700 (45 minutes without activity or a low-diversity loop) |
| roots               | PARTY_ROOTS (`:`-separated) | none: folders to watch, added once on start |
| allowed_paths       | PARTY_ALLOWED_PATHS (`:`-separated) | none: browsable besides your home |
| scan_interval       | PARTY_SCAN_INTERVAL       | 300 (seconds between root rescans; 0 = never) |
| claude_dir          | PARTY_CLAUDE_DIR          | $CLAUDE_CONFIG_DIR, else ~/.claude (transcripts, for the first levels) |
| gateway             | PARTY_GATEWAY             | none: an LLM gateway whose local models are offered and which is told what turns used (gateway.py) |
| todos               | PARTY_TODOS               | none: retired with the move of todos into Party (loops/todos.py); ignored |
| dictation           | PARTY_DICTATION           | none: a realtime transcriber's WebSocket for the mic in the chat's text box (`dictation_url` in GET /settings) |
| loops               | PARTY_LOOPS               | false: run the loops' clocks here (the scheduler, mail, check scripts). One server only, or every loop runs twice |
| trust_local         | PARTY_TRUST_LOCAL         | false: requests from this machine need no token (a loop's run calls the API with plain curl) |
| owner_email         | PARTY_OWNER_EMAIL         | none: your address; loops mail you here, and only your replies count as answers |
| new_app_skill       | PARTY_NEW_APP_SKILL       | none: the instructions (a SKILL.md) a new app asked for from the home screen is built by; without it `POST /new-app` is off |
| new_app_dir         | PARTY_NEW_APP_DIR         | ~/projects: the folder new apps' folders go in |
| new_app_namer       | PARTY_NEW_APP_NAMER       | none: a gateway model id that names a new app; else its name comes from the request's words |
| [[mailbox]]         | (file only)               | none: mailboxes a project's inbox reads: id, name, address, policy (open/filtered), cred_key (a variable in mail.env) |

`PARTY_CONFIG` points at another config file (the token file then sits beside it).
"""
from __future__ import annotations

import os
import secrets
import socket
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PERMISSION_MODES = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions")

# The two watcher limits live here, and nowhere else. server.toml and the matching
# PARTY_* environment variables can change them without a code edit.
REPEAT_AT = 5
SILENCE_AFTER = 45 * 60


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8140
    token: str = ""
    db: str = ""
    claude_bin: str = "claude"
    skip_permissions: bool = False
    permission_mode: str = "acceptEdits"
    name: str = ""
    machine: str = ""
    turn_timeout: float = 21600.0
    repeat_at: int = REPEAT_AT
    silence_after: float = SILENCE_AFTER
    roots: list = field(default_factory=list)
    allowed_paths: list = field(default_factory=list)
    scan_interval: float = 300.0
    # Where Claude Code keeps its transcripts, for the first levels (xp.py). Empty:
    # $CLAUDE_CONFIG_DIR, else ~/.claude.
    claude_dir: str = ""
    # An LLM gateway (gateway.py), or '' for none.
    gateway: str = ""
    # A todos server (todos.py), or '' for none.
    todos: str = ""
    # A realtime transcriber's WebSocket (ws://host:port/realtime, OpenAI's realtime
    # transcription events) for the mic in the chat's text box, or '' for no mic. The apps
    # read it from GET /settings as `dictation_url`.
    dictation: str = ""
    loops: bool = False
    trust_local: bool = False
    owner_email: str = ""
    mailboxes: list = field(default_factory=list)
    # New apps from one sentence (new_app.py).
    new_app_skill: str = ""
    new_app_dir: str = ""
    new_app_namer: str = ""
    config_path: str = ""
    token_path: str = ""
    # The token apps send with a screenshot report (reports.py), apart from the owner's: it
    # can only file a report. '' turns /reports off.
    reports_token: str = ""


def hostname() -> str:
    """This machine's short hostname: what `party-hook` sends as `machine`."""
    return socket.gethostname().split(".")[0]


def _paths(env_value, file_value) -> list:
    if env_value:
        items = env_value.split(os.pathsep)
    elif isinstance(file_value, list):
        items = file_value
    elif isinstance(file_value, str):
        items = [file_value]
    else:
        items = []
    return [os.path.abspath(os.path.expanduser(str(i).strip())) for i in items if str(i).strip()]


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def config_path() -> Path:
    if os.environ.get("PARTY_CONFIG"):
        return Path(os.environ["PARTY_CONFIG"]).expanduser()
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "party" / "server.toml"


def default_db() -> str:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return str(base / "party" / "party.db")


def _stderr(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def load(generate_token: bool = True, announce=_stderr) -> Config:
    """Read the file, then the environment. With no token anywhere, make one and save it
    (mode 600) beside the config file, and say where."""
    path = config_path()
    data: dict = {}
    if path.exists():
        with open(path, "rb") as f:
            data = tomllib.load(f)
    env = os.environ

    def pick(key, cast=str, default=None):
        v = env.get("PARTY_" + key.upper())
        if v is None or v == "":
            v = data.get(key, default)
        return cast(v) if v is not None else v

    cfg = Config(
        host=pick("host", str, "127.0.0.1"),
        port=pick("port", int, 8140),
        token=pick("token", str, "") or "",
        db=os.path.expanduser(pick("db", str, "") or default_db()),
        claude_bin=os.path.expanduser(pick("claude_bin", str, "claude")),
        skip_permissions=pick("skip_permissions", _bool, False),
        permission_mode=pick("permission_mode", str, "acceptEdits"),
        name=pick("name", str, "") or hostname(),
        machine=pick("machine", str, "") or hostname(),
        turn_timeout=pick("turn_timeout", float, 21600.0),
        repeat_at=pick("repeat_at", int, REPEAT_AT),
        silence_after=pick("silence_after", float, SILENCE_AFTER),
        roots=_paths(env.get("PARTY_ROOTS"), data.get("roots")),
        allowed_paths=_paths(env.get("PARTY_ALLOWED_PATHS"), data.get("allowed_paths")),
        scan_interval=pick("scan_interval", float, 300.0),
        claude_dir=os.path.expanduser(pick("claude_dir", str, "")),
        gateway=(pick("gateway", str, "") or "").rstrip("/"),
        todos=(pick("todos", str, "") or "").rstrip("/"),
        dictation=(pick("dictation", str, "") or "").strip(),
        loops=pick("loops", _bool, False),
        trust_local=pick("trust_local", _bool, False),
        owner_email=(pick("owner_email", str, "") or "").strip(),
        mailboxes=[m for m in data.get("mailbox", []) if isinstance(m, dict) and m.get("id")],
        new_app_skill=os.path.expanduser((pick("new_app_skill", str, "") or "").strip()),
        new_app_dir=os.path.expanduser(pick("new_app_dir", str, "") or "~/projects"),
        new_app_namer=(pick("new_app_namer", str, "") or "").strip(),
        config_path=str(path),
        token_path=str(path.parent / "token"),
        reports_token=(pick("reports_token", str, "") or "").strip(),
    )
    if cfg.permission_mode not in PERMISSION_MODES:
        raise SystemExit(f"permission_mode must be one of {', '.join(PERMISSION_MODES)}")
    if cfg.repeat_at < 1 or cfg.silence_after <= 0:
        raise SystemExit("repeat_at must be at least 1 and silence_after must be positive")
    if not cfg.token:
        tp = Path(cfg.token_path)
        if tp.exists():
            cfg.token = tp.read_text().strip()
        elif generate_token:
            tp.parent.mkdir(parents=True, exist_ok=True)
            cfg.token = secrets.token_urlsafe(32)
            fd = os.open(tp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(cfg.token + "\n")
            announce(f"party: generated an API token and saved it to {tp}")
    return cfg
