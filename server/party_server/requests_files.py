"""Requests: questions an agent asks the user, kept as files in the project's own folder.

    <project>/.party/requests/<id>.json      one file per request
    <project>/.party/requests/.gitignore     "*": requests never land in git (the rest of
                                             .party/ is the project's committed loop files)

THE FILES ARE THE SOURCE OF TRUTH. An agent (`party-ask ask`) creates a request with status
`open`; Party writes the answer or the dismissal into the same file for the app; the agent
(`party-ask wait`) reads the file. Every write is atomic (temp file + rename), so a reader
never sees half a file. The server keeps only a cache keyed by each file's mtime and size,
refreshed by a poller every `POLL_SECONDS` and on every read of a project.

    {"version": 1, "id": "r_<unix seconds>_<6 hex>", "session_id": "" | uuid,
     "title": "...", "intro"?: "markdown", "questions": [question, ...],
     "status": "open" | "answered" | "dismissed", "answers": {qid: value}, "note": "",
     "created_at": 0, "updated_at": 0, "answered_at": null | 0, "by": "who asked",
     "deferred_until"?: null | unix seconds}

DEFERRED (snoozed): an open request whose `deferred_until` is still to come. It stays
`open`, so the agent waiting on it is not told anything, but it is not counted, does not
make its project need you, and is listed apart from the others until that moment. Nothing
has to run when it passes: every read compares it with the clock.

Questions have the shape ask cards had (agents.check_ask). A file that is not valid JSON,
does not match its name, or fails that check is ignored, and logged once per version.
Only projects on this machine are watched; sessions elsewhere ask in their chat.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .state import Party, party

log = logging.getLogger("party.requests")
router = APIRouter()

ID = re.compile(r"^r_\d+_[0-9a-f]{6}$")
STATUSES = ("open", "answered", "dismissed")
POLL_SECONDS = 2.0
RECENT = 7 * 86400
DEFER_DAYS_MAX = 366
FILE_MAX = 512 * 1024


def requests_dir(project_path: str) -> Path:
    return Path(project_path) / ".party" / "requests"


def ensure_dir(project_path: str) -> Path:
    """Make `.party/requests/` and its `.gitignore` (`*`) if missing."""
    d = requests_dir(project_path)
    d.mkdir(parents=True, exist_ok=True)
    ignore = d / ".gitignore"
    if not ignore.exists():
        write_atomic(ignore, "*\n")
    return d


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def parse(path: Path) -> dict:
    """A request file, checked and with its questions normalised; ValueError when bad."""
    from .agents import check_ask
    if path.stat().st_size > FILE_MAX:
        raise ValueError("over 512 KB")
    d = json.loads(path.read_text())
    if not isinstance(d, dict) or d.get("version") != 1:
        raise ValueError("not a version 1 request")
    if d.get("id") != path.stem or not ID.match(path.stem):
        raise ValueError("id does not match the file name")
    if d.get("status") not in STATUSES:
        raise ValueError("bad status")
    try:
        body = check_ask({"intro": d.get("intro", ""), "questions": d.get("questions")})
    except HTTPException as e:
        raise ValueError(e.detail) from None
    answers = d.get("answers") if isinstance(d.get("answers"), dict) else {}
    now = path.stat().st_mtime
    return {"version": 1, "id": d["id"], "session_id": str(d.get("session_id") or ""),
            "title": str(d.get("title") or "A question")[:200], "intro": body["intro"],
            "questions": body["questions"], "status": d["status"], "answers": answers,
            "note": str(d.get("note") or ""),
            "created_at": float(d.get("created_at") or now),
            "updated_at": float(d.get("updated_at") or now),
            "answered_at": d.get("answered_at"), "by": str(d.get("by") or ""),
            "deferred_until": _seconds(d.get("deferred_until"))}


def _seconds(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def is_deferred(r: dict, now: Optional[float] = None) -> bool:
    return r["status"] == "open" and (r.get("deferred_until") or 0) > (now or time.time())


class RequestStore:
    """Cache of every watched project's requests, by file mtime and size."""

    def __init__(self, app: Party):
        self.app = app
        self._lock = threading.Lock()
        self._files: dict[str, tuple[int, int, Optional[dict]]] = {}   # path -> (mtime, size, request)
        self._by_project: dict[str, dict[str, dict]] = {}
        self._warned: set[tuple[str, int]] = set()
        self._stop = threading.Event()

    def _watched(self, project_id: Optional[str] = None) -> list[tuple[str, str]]:
        with self.app.conn() as conn:
            sql = "SELECT id, path, machine FROM projects WHERE archived = 0"
            args: tuple = ()
            if project_id:
                sql, args = "SELECT id, path, machine FROM projects WHERE id = ?", (project_id,)
            rows = conn.execute(sql, args).fetchall()
        return [(r["id"], r["path"]) for r in rows if r["machine"] == self.app.config.machine]

    def refresh(self, project_id: Optional[str] = None) -> None:
        for pid, path in self._watched(project_id):
            self._refresh_one(pid, path)
        if project_id is None:
            live = {pid for pid, _ in self._watched()}
            with self._lock:
                for pid in list(self._by_project):
                    if pid not in live:
                        self._by_project.pop(pid)

    def _refresh_one(self, pid: str, project_path: str) -> None:
        d = requests_dir(project_path)
        found: dict[str, dict] = {}
        try:
            entries = list(os.scandir(d))
        except OSError:
            entries = []
        for e in entries:
            if not e.name.endswith(".json") or not ID.match(e.name[:-5]):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            with self._lock:
                hit = self._files.get(e.path)
            if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
                req = hit[2]
            else:
                try:
                    req = parse(Path(e.path))
                except (OSError, ValueError) as err:
                    req = None
                    if (e.path, st.st_mtime_ns) not in self._warned:
                        self._warned.add((e.path, st.st_mtime_ns))
                        log.warning("ignoring request file %s: %s", e.path, err)
                with self._lock:
                    self._files[e.path] = (st.st_mtime_ns, st.st_size, req)
            if req is not None:
                found[req["id"]] = {**req, "project_id": pid}
        with self._lock:
            self._by_project[pid] = found

    def for_project(self, project_id: str, refresh: bool = True) -> list[dict]:
        """Open first (oldest first), then answered or dismissed in the last 7 days (newest first).
        Without the deferred ones: see `deferred`."""
        if refresh:
            self.refresh(project_id)
        with self._lock:
            reqs = list(self._by_project.get(project_id, {}).values())
        now = time.time()
        cutoff = now - RECENT
        open_ = sorted((r for r in reqs if r["status"] == "open" and not is_deferred(r, now)), key=lambda r: r["created_at"])
        closed = sorted((r for r in reqs if r["status"] != "open" and r["updated_at"] >= cutoff),
                        key=lambda r: -r["updated_at"])
        return open_ + closed

    def deferred(self, project_id: str) -> list[dict]:
        """The deferred ones, the first to come back first. As of the last refresh."""
        now = time.time()
        with self._lock:
            reqs = list(self._by_project.get(project_id, {}).values())
        return sorted((r for r in reqs if is_deferred(r, now)), key=lambda r: r["deferred_until"])

    def open_counts(self) -> dict[str, int]:
        """Open requests by project, without the deferred ones."""
        self.refresh()
        now = time.time()
        with self._lock:
            return {pid: sum(r["status"] == "open" and not is_deferred(r, now) for r in reqs.values())
                    for pid, reqs in self._by_project.items()}

    def deferred_counts(self) -> dict[str, int]:
        now = time.time()
        with self._lock:
            return {pid: sum(is_deferred(r, now) for r in reqs.values())
                    for pid, reqs in self._by_project.items()}

    def last_change(self) -> dict[str, float]:
        with self._lock:
            return {pid: max((r["updated_at"] for r in reqs.values()), default=0)
                    for pid, reqs in self._by_project.items()}

    def start(self) -> None:
        def loop():
            while not self._stop.wait(POLL_SECONDS):
                try:
                    self.refresh()
                except Exception:  # noqa: BLE001 -- the poller must not die
                    log.exception("request poll failed")

        threading.Thread(target=loop, daemon=True, name="request-poller").start()

    def shutdown(self) -> None:
        self._stop.set()


# --- Endpoints -----------------------------------------------------------------------

def _locate(app: Party, project_id: str, rid: str) -> tuple[Path, dict]:
    with app.conn() as conn:
        r = conn.execute("SELECT path FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such project")
    if not ID.match(rid):
        raise HTTPException(404, "no such request")
    path = requests_dir(r["path"]) / f"{rid}.json"
    try:
        req = parse(path)
    except FileNotFoundError:
        raise HTTPException(404, "no such request")
    except (OSError, ValueError) as e:
        raise HTTPException(409, f"the request file is unreadable: {e}")
    if req["status"] != "open":
        raise HTTPException(409, f"this request is already {req['status']}")
    return path, req


def _write(app: Party, project_id: str, path: Path, req: dict) -> dict:
    ensure_dir(str(path.parent.parent.parent))
    write_atomic(path, json.dumps({k: v for k, v in req.items() if k != "project_id"}, indent=1) + "\n")
    app.requests.refresh(project_id)
    return {**req, "project_id": project_id}


class AnswerIn(BaseModel):
    answers: dict = {}
    note: str = ""


@router.post("/projects/{project_id}/requests/{rid}/answer")
def answer(project_id: str, rid: str, body: AnswerIn, app: Party = Depends(party)):
    from .agents import TEXT_MAX, check_answers
    path, req = _locate(app, project_id, rid)
    now = time.time()
    req.update(status="answered", answers=check_answers(req, body.answers),
               note=body.note.strip()[:TEXT_MAX], answered_at=now, updated_at=now, deferred_until=None)
    return _write(app, project_id, path, req)


@router.post("/projects/{project_id}/requests/{rid}/dismiss")
def dismiss(project_id: str, rid: str, app: Party = Depends(party)):
    path, req = _locate(app, project_id, rid)
    req.update(status="dismissed", updated_at=time.time(), deferred_until=None)
    return _write(app, project_id, path, req)


class DeferIn(BaseModel):
    until: date


@router.post("/projects/{project_id}/requests/{rid}/defer")
def defer(project_id: str, rid: str, body: DeferIn, app: Party = Depends(party)):
    """Hide it until the start of that day, in this machine's time zone. `updated_at` stays:
    putting a question off is not activity in the project."""
    path, req = _locate(app, project_id, rid)
    today = date.today()
    if not today < body.until <= today + timedelta(days=DEFER_DAYS_MAX):
        raise HTTPException(422, f"until: a day after today ({today}), at most a year ahead")
    req["deferred_until"] = datetime(body.until.year, body.until.month, body.until.day).timestamp()
    return _write(app, project_id, path, req)


@router.post("/projects/{project_id}/requests/{rid}/undefer")
def undefer(project_id: str, rid: str, app: Party = Depends(party)):
    """Show it again now. One that is not deferred stays as it is."""
    path, req = _locate(app, project_id, rid)
    req["deferred_until"] = None
    return _write(app, project_id, path, req)
