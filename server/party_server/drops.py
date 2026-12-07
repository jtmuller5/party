"""Drops: a session needs a secret or a file FROM its user, written on this machine.

A Claude Code session asks (`party-ask drop LABEL --dest PATH`, which is `POST /drops`):
"I need the OpenAI key at ~/.config/foo/key". The drop is a TODO on its project
(`.party/todos/<id>.json`, kind "drop", 2026-12-06): it shows on the project and in For you,
where the user pastes the text or picks a file (`POST /drops/{id}/deliver`); the server
writes it to `dest`; the session, waiting on `GET /drops/{id}`, carries on. A drop from a
folder that is no project goes to the default project, and is refused without one.

THE TWO HALVES HAVE DIFFERENT TRUST, and the split is the whole design:

- **Where a drop is written is decided on this machine only.** `POST /drops` is refused
  (403) unless the request comes from one of this machine's own addresses. The phone holds
  the same token, and without this rule it (or anyone with the token) could ask for a write
  to `~/.ssh/authorized_keys`.
- **What is written comes from the user**, from anywhere with the token. A delivery can
  only complete a drop that is already waiting, to the path the drop already holds.

THE VALUE IS NEVER WRITTEN ANYWHERE BUT `dest`. Drops live in this process's memory only
(not the database), the value is never logged or echoed, a file upload is parsed in memory
(never spooled to a temp file), and `dest` is written with mode 600 through a temp file
beside it (also 600) and a rename. Folders it makes are 700. `dest` must be under the server
user's home or `allowed_paths` (checked on the real path, so a symlink out is a 403). An
existing file is refused (409) unless the drop allows overwriting; then the old one is kept
as `<dest>.bak` (600).

THE TODO FILE HOLDS WHAT TO ASK FOR, NEVER THE VALUE, so a restarted server picks waiting
drops back up from them (`restore`). A waiting drop expires after `ttl` (default 24 h);
closing it, however it closes, removes its todo.
"""
from __future__ import annotations

import ipaddress
import os
import secrets
import shutil
import socket
import threading
import time
from functools import lru_cache
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .projects import all_projects, project_of
from .roots import is_allowed
from .state import Party, party

router = APIRouter()

KINDS = ("text", "file")
STATUSES = ("waiting", "delivered", "dismissed", "expired")
TTL_DEFAULT = 86400
TTL_MIN = 60
TTL_MAX = 7 * 86400
FILE_MAX = 25 * 1024 * 1024
TEXT_MAX = 1024 * 1024
KEEP_CLOSED = 86400       # closed drops stay listed this long, then are forgotten


class DropStore:
    """Every drop, in memory. Nothing here is ever a value: only what the card shows."""

    def __init__(self):
        self._lock = threading.Lock()
        self._drops: dict[str, dict] = {}
        self._writing: set[str] = set()
        # Told of every drop that closes (delivered, dismissed, expired): its todo goes.
        self.on_close = lambda drop: None

    def _closed(self, d: dict) -> None:
        try:
            self.on_close(dict(d))
        except Exception:  # noqa: BLE001 -- a stale todo is cleaned up on the next start
            pass

    def _sweep(self, now: float) -> None:
        for d_id, d in list(self._drops.items()):
            if d["status"] == "waiting" and d["expires_at"] <= now:
                d["status"] = "expired"
                d["closed_at"] = d["expires_at"]
                self._closed(d)
            if d["status"] != "waiting" and now - (d.get("closed_at") or now) > KEEP_CLOSED:
                del self._drops[d_id]

    def add(self, drop: dict) -> dict:
        with self._lock:
            self._sweep(time.time())
            self._drops[drop["id"]] = drop
            return dict(drop)

    def get(self, drop_id: str) -> Optional[dict]:
        with self._lock:
            self._sweep(time.time())
            d = self._drops.get(drop_id)
            return dict(d) if d else None

    def list(self, status: str = "", project_id: Optional[str] = None) -> list[dict]:
        with self._lock:
            self._sweep(time.time())
            out = [dict(d) for d in self._drops.values()
                   if (not status or d["status"] == status)
                   and (project_id is None or d["project_id"] == project_id)]
        # Waiting first, oldest first; then closed ones, newest first.
        waiting = sorted((d for d in out if d["status"] == "waiting"), key=lambda d: d["created_at"])
        closed = sorted((d for d in out if d["status"] != "waiting"),
                        key=lambda d: -(d.get("closed_at") or d["created_at"]))
        return waiting + closed

    def waiting_counts(self) -> dict[Optional[str], int]:
        with self._lock:
            self._sweep(time.time())
            out: dict[Optional[str], int] = {}
            for d in self._drops.values():
                if d["status"] == "waiting":
                    out[d["project_id"]] = out.get(d["project_id"], 0) + 1
            return out

    def last_change(self) -> dict[Optional[str], float]:
        with self._lock:
            out: dict[Optional[str], float] = {}
            for d in self._drops.values():
                t = max(d["created_at"], d.get("closed_at") or 0)
                out[d["project_id"]] = max(out.get(d["project_id"], 0), t)
            return out

    def begin_write(self, drop_id: str) -> dict:
        """Claim a waiting drop for one delivery (a second one at the same time is a 409)."""
        with self._lock:
            self._sweep(time.time())
            d = self._drops.get(drop_id)
            if d is None:
                raise HTTPException(404, "no such drop (drops are lost when the server restarts)")
            if d["status"] != "waiting":
                raise HTTPException(410 if d["status"] == "expired" else 409,
                                    f"this drop is {d['status']}")
            if drop_id in self._writing:
                raise HTTPException(409, "this drop is being delivered")
            self._writing.add(drop_id)
            return dict(d)

    def end_write(self, drop_id: str, size: Optional[int] = None) -> dict:
        with self._lock:
            self._writing.discard(drop_id)
            d = self._drops[drop_id]
            if size is not None:
                now = time.time()
                d.update(status="delivered", delivered_at=now, closed_at=now, size=size)
                self._closed(d)
            return dict(d)

    def dismiss(self, drop_id: str) -> dict:
        with self._lock:
            self._sweep(time.time())
            d = self._drops.get(drop_id)
            if d is None:
                raise HTTPException(404, "no such drop")
            if d["status"] != "waiting" or drop_id in self._writing:
                raise HTTPException(409, f"this drop is {d['status']}")
            d.update(status="dismissed", closed_at=time.time())
            self._closed(d)
            return dict(d)


# --- Who may ask --------------------------------------------------------------------

@lru_cache(maxsize=64)
def _local_address(host: str) -> bool:
    """True for loopback and for any address of this machine (one we could bind to)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.bind((host, 0))
        return True
    except OSError:
        return False


def require_local(request: Request) -> None:
    host = request.client.host if request.client else ""
    if not _local_address(host):
        raise HTTPException(403, "drops can only be asked for from the server's own machine")


# --- Where it goes ------------------------------------------------------------------

def check_dest(app: Party, dest: str, cwd: str = "") -> str:
    """An absolute, normalised path the server may write; raises 400/403."""
    dest = os.path.expanduser((dest or "").strip())
    if not dest:
        raise HTTPException(400, "dest is empty")
    if not os.path.isabs(dest):
        if not cwd or not os.path.isabs(cwd):
            raise HTTPException(400, "dest must be an absolute path (or send cwd)")
        dest = os.path.join(cwd, dest)
    dest = os.path.normpath(dest)
    if dest.endswith("/") or os.path.basename(dest) in ("", ".", ".."):
        raise HTTPException(400, "dest must name a file")
    if not is_allowed(app, dest):
        raise HTTPException(403, "dest is outside the server user's home and allowed_paths")
    if os.path.isdir(dest):
        raise HTTPException(400, "dest is a folder: name the file")
    return dest


def _makedirs(folder: str) -> None:
    """Make missing folders with mode 700 (an existing one is left as it is)."""
    if os.path.isdir(folder):
        return
    _makedirs(os.path.dirname(folder))
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    os.chmod(folder, 0o700)


def write_dest(app: Party, drop: dict, data: bytes) -> None:
    dest = drop["dest"]
    # Checked again at write time: a symlink may have appeared since the drop was made.
    if not is_allowed(app, dest):
        raise HTTPException(403, "dest is outside the server user's home and allowed_paths")
    if os.path.isdir(dest):
        raise HTTPException(409, f"{dest} is a folder")
    exists = os.path.lexists(dest)
    if exists and not drop["overwrite"]:
        raise HTTPException(409, f"{dest} already exists and this drop may not replace it")
    folder = os.path.dirname(dest)
    _makedirs(folder)
    tmp = os.path.join(folder, f".{os.path.basename(dest)}.drop-{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if exists:
            bak = dest + ".bak"
            bfd = os.open(bak + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(bfd, "wb") as b, open(dest, "rb") as old:
                shutil.copyfileobj(old, b)
            os.chmod(bak + ".tmp", 0o600)
            os.replace(bak + ".tmp", bak)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- Reading a delivery without spooling it to disk -----------------------------------

async def _body(request: Request, limit: int) -> bytes:
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"too big: the limit is {limit // (1024 * 1024)} MB")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise HTTPException(413, f"too big: the limit is {limit // (1024 * 1024)} MB")
    return bytes(buf)


def _multipart_file(content_type: str, body: bytes) -> tuple[bytes, str]:
    """The `file` part of a multipart body, parsed in memory: (content, filename)."""
    from python_multipart.multipart import MultipartParser, parse_options_header
    _, params = parse_options_header(content_type)
    boundary = params.get(b"boundary")
    if not boundary:
        raise HTTPException(400, "multipart body without a boundary")
    parts: list[dict] = []
    cur: dict = {}
    field = bytearray()
    value = bytearray()

    def on_part_begin():
        cur.clear()
        cur.update(headers={}, data=bytearray())

    def on_header_field(data, start, end):
        field.extend(data[start:end])

    def on_header_value(data, start, end):
        value.extend(data[start:end])

    def on_header_end():
        cur["headers"][bytes(field).lower()] = bytes(value)
        field.clear()
        value.clear()

    def on_part_data(data, start, end):
        cur["data"].extend(data[start:end])

    def on_part_end():
        parts.append(dict(cur))

    parser = MultipartParser(boundary, {
        "on_part_begin": on_part_begin, "on_header_field": on_header_field,
        "on_header_value": on_header_value, "on_header_end": on_header_end,
        "on_part_data": on_part_data, "on_part_end": on_part_end})
    try:
        parser.write(body)
        parser.finalize()
    except Exception:  # noqa: BLE001 -- a malformed body is the sender's problem
        raise HTTPException(400, "could not read the multipart body") from None
    for p in parts:
        _, opts = parse_options_header(p["headers"].get(b"content-disposition", b""))
        if opts.get(b"name") == b"file":
            return bytes(p["data"]), (opts.get(b"filename") or b"").decode(errors="replace")
    raise HTTPException(422, "file: send the file as the multipart field `file`")


# --- Routes --------------------------------------------------------------------------

class DropIn(BaseModel):
    label: str
    kind: str = "text"
    dest: str
    note: str = ""
    hint: str = ""
    overwrite: bool = False
    ttl: Optional[int] = None
    cwd: str = ""
    project_id: str = ""
    session_id: str = ""


@router.post("/drops", dependencies=[Depends(require_local)])
def ask(body: DropIn, app: Party = Depends(party)):
    label = body.label.strip()[:200]
    if not label:
        raise HTTPException(400, "label is empty")
    if body.kind not in KINDS:
        raise HTTPException(400, "kind must be text or file")
    dest = check_dest(app, body.dest, body.cwd)
    if os.path.lexists(dest) and not body.overwrite:
        raise HTTPException(409, f"{dest} already exists: pass overwrite to replace it")
    try:
        ttl = max(TTL_MIN, min(int(body.ttl if body.ttl is not None else TTL_DEFAULT), TTL_MAX))
    except (TypeError, ValueError):
        raise HTTPException(400, "ttl must be a number of seconds")
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    if body.project_id:
        project = next((p for p in projects if p["id"] == body.project_id), None)
        if project is None:
            raise HTTPException(404, "no such project")
    else:
        project = project_of(body.cwd, app.config.machine, projects) if body.cwd else None
    if project is None:
        # No project holds the folder: the default project takes it, so it is still a todo.
        with app.conn() as conn:
            from .projects import get_settings
            default = get_settings(conn).get("default_project") or ""
        project = next((p for p in projects if p["id"] == default), None)
    if project is None:
        raise HTTPException(409, "no project holds this folder and there is no default project: "
                                 "ask your user in the chat instead")
    now = time.time()
    drop = {"id": "d_" + secrets.token_hex(6), "project_id": project["id"] if project else None,
            "session_id": body.session_id.strip(), "label": label, "kind": body.kind,
            "dest": dest, "note": body.note.strip()[:2000], "hint": body.hint.strip()[:200],
            "overwrite": bool(body.overwrite), "status": "waiting", "created_at": now,
            "expires_at": now + ttl, "delivered_at": None, "closed_at": None, "size": None}
    from .loops import todos
    todos.write_drop(project, drop)
    return app.drops.add(drop)


def attach(app: Party) -> None:
    """Drops and their todos: a closed drop's todo goes, and a restart picks waiting ones
    back up from their todos (only what to ask for; a value was never kept)."""
    from .loops import todos

    def close(drop: dict) -> None:
        with app.conn() as conn:
            row = conn.execute("SELECT path FROM projects WHERE id = ?", (drop["project_id"],)).fetchone()
        if row:
            todos.remove(row["path"], drop["id"])
    app.drops.on_close = close
    now = time.time()
    with app.conn() as conn:
        found = todos.waiting_drops(conn)
    for project, t in found:
        d = t["drop"]
        if (d.get("expires_at") or 0) <= now:
            todos.remove(project["path"], t["id"])
            continue
        app.drops.add({"id": t["id"], "project_id": project["id"], "session_id": d.get("session_id") or "",
                       "label": t["text"], "kind": d.get("kind") or "text", "dest": d["dest"],
                       "note": t["detail"], "hint": d.get("hint") or "", "overwrite": bool(d.get("overwrite")),
                       "status": "waiting", "created_at": t["created_at"], "expires_at": d["expires_at"],
                       "delivered_at": None, "closed_at": None, "size": None})


@router.get("/drops")
def list_drops(status: str = "", project_id: str = "", loose: int = 0,
               app: Party = Depends(party)):
    if status and status not in STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(STATUSES)}")
    out = app.drops.list(status)
    if loose:
        return [d for d in out if d["project_id"] is None]
    if project_id:
        return [d for d in out if d["project_id"] == project_id]
    return out


@router.get("/drops/{drop_id}")
def get_drop(drop_id: str, app: Party = Depends(party)):
    d = app.drops.get(drop_id)
    if d is None:
        raise HTTPException(404, "no such drop (drops are lost when the server restarts)")
    return d


class TextIn(BaseModel):
    value: str


@router.post("/drops/{drop_id}/deliver")
async def deliver(drop_id: str, request: Request, app: Party = Depends(party)):
    drop = app.drops.begin_write(drop_id)
    size = None
    try:
        ctype = request.headers.get("content-type", "")
        if drop["kind"] == "file":
            if not ctype.lower().startswith("multipart/form-data"):
                raise HTTPException(415, "a file drop takes multipart/form-data with a `file` field")
            data, _ = _multipart_file(ctype, await _body(request, FILE_MAX + 64 * 1024))
            if len(data) > FILE_MAX:
                raise HTTPException(413, f"too big: the limit is {FILE_MAX // (1024 * 1024)} MB")
            if not data:
                raise HTTPException(422, "the file is empty")
        else:
            raw = await _body(request, TEXT_MAX + 1024)
            try:
                text = TextIn.model_validate_json(raw).value
            except Exception:  # noqa: BLE001 -- never echo what was sent
                raise HTTPException(422, "value: send {\"value\": \"...\"}") from None
            text = text.strip()
            if not text:
                raise HTTPException(422, "value is empty")
            data = text.encode()
        write_dest(app, drop, data)
        size = len(data)
    finally:
        out = app.drops.end_write(drop_id, size)
    return out


@router.post("/drops/{drop_id}/dismiss")
def dismiss(drop_id: str, app: Party = Depends(party)):
    return app.drops.dismiss(drop_id)
