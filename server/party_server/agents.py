"""Agents and cards.

AN AGENT IS A CLAUDE CODE SESSION, keyed by its session id. `party-hook` registers it from
Claude Code's hooks (`POST /agents/hook`), so a session shows up whether or not it ever
uses Party on purpose. The hooks keep its status: `working` from a prompt until the turn
stops, `idle` after, `needs_you` when Claude Code waits on a permission or on input,
`ended` when the session closes.

A CARD SHOWS THE USER A SECRET (a new password, an API key). It belongs to the project
the session works in (the deepest project containing its cwd), and the project page shows
it. Questions are not cards any more: since 2026-12-02 they are request files in the
project's folder (requests_files.py). `check_ask` and `check_answers` validate those, and
old ask card rows keep working for answer and revise.

A SECRET'S VALUES ARE NEVER WRITTEN DOWN. The card row holds the title, the note and the
field names; the values sit in this process's memory (`SecretStore`), are handed out only
by `GET /cards/{id}/secret`, and are dropped when the card is done or dismissed, when its
`ttl` runs out, and when the server stops. A secret card left open by a restart is closed
on start, since what it held is gone.
"""
from __future__ import annotations

import json
import threading
import os
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import xp
from .projects import all_projects, locator, project_of
from .state import Party, party

router = APIRouter()

STATUSES = ("working", "idle", "needs_you", "ended")
EVENT_STATUS = {"SessionStart": "idle", "UserPromptSubmit": "working", "Stop": "idle",
                "Notification": "needs_you", "SessionEnd": "ended"}
# Notifications that ask nothing of the user (a login's "Claude Code login successful").
NOT_ASKING_TYPES = ("auth_success",)
NOT_ASKING_MESSAGES = ("login successful",)
QUESTION_TYPES = ("text", "long", "choice", "multi", "yes_no", "number")
QUESTIONS_MAX = 20
OPTIONS_MAX = 20
SECRET_FIELDS_MAX = 10
SECRET_TTL_DEFAULT = 3600
SECRET_TTL_MAX = 7 * 86400
LINKS_MAX = 20
TEXT_MAX = 20_000
# A session not heard from in this long drops off the list unless it has a card open
# (a session killed without SessionEnd would otherwise be listed for ever).
STALE_AFTER = 3 * 86400


class Unprocessable(HTTPException):
    def __init__(self, detail: str):
        super().__init__(422, detail)


# --- Secrets, in memory only ---------------------------------------------------------

class SecretStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._held: dict[int, tuple[dict, float]] = {}

    def put(self, card_id: int, values: dict, expires_at: float) -> None:
        with self._lock:
            self._held[card_id] = (dict(values), expires_at)

    def get(self, card_id: int) -> Optional[dict]:
        with self._lock:
            item = self._held.get(card_id)
            if item and item[1] > time.time():
                return dict(item[0])
            self._held.pop(card_id, None)
            return None

    def drop(self, card_id: int) -> None:
        with self._lock:
            self._held.pop(card_id, None)

    def __contains__(self, card_id: int) -> bool:
        return self.get(card_id) is not None


def expire_secrets(app: Party, conn) -> None:
    """Close every open secret card whose values are gone (expired, or lost to a restart)."""
    now = time.time()
    for r in conn.execute("SELECT id FROM cards WHERE kind = 'secret' AND status = 'open'").fetchall():
        if r["id"] not in app.secrets:
            conn.execute("UPDATE cards SET status = 'done', done_at = ?, updated_at = ? WHERE id = ?",
                         (now, now, r["id"]))
    conn.commit()


# --- Rows ----------------------------------------------------------------------------

def _folder(cwd: str) -> str:
    return cwd.rstrip("/").rsplit("/", 1)[-1] or cwd


def _interactive(r) -> bool:
    """A session someone works in, not a headless `claude -p` run (Party's own chats are
    those). The entrypoint alone cannot say, since a Remote Control session started from
    the phone is `sdk-cli` too: `attended` (a Remote Control link) settles it."""
    ep = r["entrypoint"] or ""
    return bool(r["attended"] or not ep or not ep.startswith("sdk"))


def agent_row(r, projects: list[dict], where=None) -> dict:
    """`where`: a `locator` of the projects, for a caller with many rows."""
    p = (where or locator(projects))(r["cwd"], r["machine"])
    return {"session_id": r["session_id"], "machine": r["machine"], "cwd": r["cwd"],
            "project_id": p["id"] if p else None, "branch": r["branch"],
            "title": r["title"] or r["name"] or _folder(r["cwd"]) or r["session_id"][:8],
            "name": r["name"], "status": r["status"], "status_text": r["status_text"],
            "links": json.loads(r["links"]),
            "url": f"https://claude.ai/code/{r['bridge']}" if r["bridge"] else "",
            "entrypoint": r["entrypoint"],
            "started_at": r["started_at"], "seen_at": r["seen_at"], "ended_at": r["ended_at"],
            "cards": []}


def card_row(r) -> dict:
    return {"id": r["id"], "session_id": r["session_id"], "kind": r["kind"], "title": r["title"],
            "body": json.loads(r["body"]), "status": r["status"], "reply": json.loads(r["reply"]),
            "created_at": r["created_at"], "updated_at": r["updated_at"], "done_at": r["done_at"],
            "project_id": r["project_id"]}


def _ensure(conn, session_id: str, machine: str, cwd: str = "") -> None:
    """Make the agent row if it is missing, so a card is never orphaned."""
    now = time.time()
    conn.execute("INSERT OR IGNORE INTO agents (session_id, machine, cwd, started_at, seen_at)"
                 " VALUES (?, ?, ?, ?, ?)", (session_id, machine, cwd, now, now))


def _merge_links(old: list, new: list) -> list:
    """Newest last, each url once, at most LINKS_MAX."""
    seen: dict = {}
    for link in old + new:
        if not isinstance(link, dict):
            continue
        url = str(link.get("url", "")).strip()
        if url.startswith(("http://", "https://")):
            seen.pop(url, None)
            seen[url] = {"url": url, "label": str(link.get("label", ""))[:80]}
    return list(seen.values())[-LINKS_MAX:]


def set_identity(conn, session_id: str, name: str, source: str, attended: bool,
                 bridge: str = "") -> None:
    """Keep what a session says about itself. A name Claude Code derived never replaces
    one the user gave or the AI wrote, and `attended` is never taken back."""
    if bridge.startswith("session_"):
        conn.execute("UPDATE agents SET bridge = ? WHERE session_id = ?", (bridge, session_id))
    if name:
        conn.execute("UPDATE agents SET name = ?, name_source = ? WHERE session_id = ?"
                     " AND (? != 'derived' OR name_source IN ('', 'derived'))",
                     (name.strip()[:120], source, session_id, source))
    if attended:
        conn.execute("UPDATE agents SET attended = 1 WHERE session_id = ?", (session_id,))


def _get_agent(conn, session_id: str, projects=None) -> dict:
    r = conn.execute("SELECT * FROM agents WHERE session_id = ?", (session_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such agent")
    a = agent_row(r, projects if projects is not None else all_projects(conn))
    a["cards"] = [card_row(c) for c in conn.execute(
        "SELECT * FROM cards WHERE session_id = ? AND status = 'open' ORDER BY id", (session_id,))]
    return a


GONE_AFTER = 120  # seconds of silence before a session on this machine is checked


def _alive_here(claude_dir: str) -> Optional[set]:
    """The ids of the Claude Code sessions with a living process on THIS machine, from
    `<claude_dir>/sessions/<pid>.json`. None when that folder is not there (another
    machine's sessions, or a Claude Code that keeps no such files): then nothing is known."""
    folder = Path(claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "sessions"
    if not folder.is_dir():
        return None
    alive = set()
    for f in folder.glob("*.json"):
        try:
            if f.stem.isdigit() and Path("/proc", f.stem).exists():
                alive.add(json.loads(f.read_text()).get("sessionId"))
        except (OSError, ValueError):
            continue
    return alive


ARCHIVED_MARK = "archived from another device or app"
_archived_seen: dict[str, tuple[float, bool]] = {}  # transcript path -> (mtime, archived)


def _archived(claude_dir: str, cwd: str, session_id: str) -> bool:
    """Whether a Remote Control session was archived in the Claude app and nothing has
    happened in it since. Archiving does not stop the process on this machine, so it still
    counts as alive (2026-12-07: "the chat that says it's waiting on me has been archived");
    its transcript, though, ends with "Remote Control disconnected — this session was ended
    or archived from another device or app (code 4090)"."""
    if not cwd:
        return False
    slug = "".join(ch if ch.isalnum() else "-" for ch in cwd)
    path = Path(claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "projects" / slug / f"{session_id}.jsonl"
    try:
        mtime = path.stat().st_mtime
        if (cached := _archived_seen.get(str(path))) and cached[0] == mtime:
            return cached[1]
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return False
    archived = False
    # The last message in the conversation decides; bookkeeping lines don't count.
    for line in reversed(tail):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") in ("user", "assistant", "system"):
            archived = entry.get("type") == "system" and ARCHIVED_MARK in str(entry.get("content", ""))
            break
    _archived_seen[str(path)] = (mtime, archived)
    return archived


def end_gone(app: Party, conn, rows: list, now: float) -> set:
    """Mark as ended the sessions on this machine whose process is gone. A session killed,
    or closed from the Claude app, sends no SessionEnd hook, so it stayed listed for three
    days (2026-12-03: "a bunch of sessions, but all these sessions are archived"). A
    session archived in the Claude app whose process lives on is ended too. A hook from
    it later brings it back, as for any ended session."""
    alive = _alive_here(app.config.claude_dir)
    if alive is None:
        return set()
    gone = {r["session_id"] for r in rows
            if r["status"] != "ended" and r["machine"] == app.config.machine
            and now - r["seen_at"] > GONE_AFTER
            and (r["session_id"] not in alive or _archived(app.config.claude_dir, r["cwd"], r["session_id"]))}
    for sid in gone:
        conn.execute("UPDATE agents SET status = 'ended', ended_at = ? WHERE session_id = ?", (now, sid))
    return gone


def list_agents_for(app: Party, project_id: Optional[str] = None, include_all: bool = False) -> list[dict]:
    """Sessions worth showing, each with its open cards: not ended (and heard from lately),
    or with a card open. Headless runs only while they have a card open. Sessions with
    an open ask first, then those waiting on a permission, then by `seen_at`."""
    now = time.time()
    with app.conn() as conn:
        expire_secrets(app, conn)
        projects = all_projects(conn)
        rows = conn.execute("SELECT * FROM agents ORDER BY seen_at DESC LIMIT 500").fetchall()
        if end_gone(app, conn, rows, now):
            rows = conn.execute("SELECT * FROM agents ORDER BY seen_at DESC LIMIT 500").fetchall()
        # A chat's own session, opened in the Claude app, is that chat: not a second line.
        chat_sessions = {r["session_id"] for r in conn.execute(
            "SELECT session_id FROM chats WHERE session_id IS NOT NULL")}
        cards: dict[str, list] = {}
        for c in conn.execute("SELECT * FROM cards WHERE status = 'open' ORDER BY id"):
            cards.setdefault(c["session_id"], []).append(card_row(c))
    out = []
    where = locator(projects)
    for r in rows:
        a = agent_row(r, projects, where)
        a["cards"] = cards.get(r["session_id"], [])
        live = (r["status"] != "ended" and now - r["seen_at"] < STALE_AFTER and _interactive(r)
                and r["session_id"] not in chat_sessions)
        if not (include_all or a["cards"] or live):
            continue
        if project_id and a["project_id"] != project_id:
            continue
        out.append(a)
    out.sort(key=lambda a: (not a["cards"],
                            a["status"] != "needs_you", -a["seen_at"]))
    return out


# --- Hooks ---------------------------------------------------------------------------

class HookIn(BaseModel):
    session_id: str
    hook_event_name: str
    cwd: str = ""
    machine: str = ""
    branch: str = ""
    message: str = ""
    notification_type: str = ""
    last_text: str = ""
    links: list[dict] = []
    name: str = ""
    name_source: str = ""
    attended: bool = False
    bridge: str = ""
    entrypoint: str = ""


@router.post("/agents/hook")
def hook(body: HookIn, app: Party = Depends(party)):
    status = EVENT_STATUS.get(body.hook_event_name)
    sid = body.session_id.strip()
    if not sid:
        raise HTTPException(400, "session_id is empty")
    if not status:
        raise HTTPException(400, f"unknown hook event {body.hook_event_name!r}")
    if body.hook_event_name == "Notification" and (
            body.notification_type in NOT_ASKING_TYPES
            or any(m in body.message.lower() for m in NOT_ASKING_MESSAGES)):
        status = None  # heard from; the status stays what it was
    machine = body.machine.strip() or app.config.machine
    now = time.time()
    with app.conn() as conn:
        _ensure(conn, sid, machine, body.cwd)
        r = conn.execute("SELECT * FROM agents WHERE session_id = ?", (sid,)).fetchone()
        sets: dict[str, Any] = {"status": status or r["status"], "seen_at": now, "machine": machine}
        if body.cwd:
            sets["cwd"] = body.cwd
        if body.branch:
            sets["branch"] = body.branch[:200]
        if body.entrypoint:
            sets["entrypoint"] = body.entrypoint[:40]
        if body.hook_event_name == "Notification" and body.message and status:
            sets["status_text"] = body.message[:300]
        if body.last_text:
            sets["status_text"] = body.last_text[:300]
        if body.links:
            sets["links"] = json.dumps(_merge_links(json.loads(r["links"]), body.links))
        # Levels: a turn is paid for when it stops, or when the next prompt or the
        # session's end shows it never did (xp.py).
        if body.hook_event_name in ("UserPromptSubmit", "Stop", "SessionEnd"):
            xp.settle(conn, r, now, all_projects(conn))
            if body.hook_event_name == "UserPromptSubmit":
                sets["turn_started"] = now
        if status == "ended":
            sets["ended_at"] = now
        elif r["ended_at"]:
            sets["ended_at"] = None  # resumed
        conn.execute(f"UPDATE agents SET {', '.join(k + ' = ?' for k in sets)} WHERE session_id = ?",
                     (*sets.values(), sid))
        set_identity(conn, sid, body.name, body.name_source, body.attended, body.bridge)
        conn.commit()
        return _get_agent(conn, sid)


@router.get("/agents")
def list_agents(project_id: str = "", all: int = 0, app: Party = Depends(party)):
    return {"agents": list_agents_for(app, project_id=project_id or None, include_all=bool(all))}


class AgentPatch(BaseModel):
    title: Optional[str] = None
    links: Optional[list[dict]] = None   # added to the agent's links, not a replacement
    machine: str = ""
    cwd: str = ""


@router.patch("/agents/{session_id}")
def patch_agent(session_id: str, body: AgentPatch, app: Party = Depends(party)):
    """A session names itself (`party-ask title`) or pins links (`party-ask links`)."""
    with app.conn() as conn:
        _ensure(conn, session_id, body.machine.strip() or app.config.machine, body.cwd)
        r = conn.execute("SELECT * FROM agents WHERE session_id = ?", (session_id,)).fetchone()
        if body.title is not None:
            conn.execute("UPDATE agents SET title = ? WHERE session_id = ?",
                         (body.title.strip()[:120], session_id))
        if body.links:
            conn.execute("UPDATE agents SET links = ? WHERE session_id = ?",
                         (json.dumps(_merge_links(json.loads(r["links"]), body.links)), session_id))
        conn.commit()
        return _get_agent(conn, session_id)


@router.delete("/agents/{session_id}", status_code=204)
def forget_agent(session_id: str, app: Party = Depends(party)):
    """Forget the session: the row, and its cards (open secrets are dropped)."""
    with app.conn() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM cards WHERE session_id = ?", (session_id,))]
        cur = conn.execute("DELETE FROM agents WHERE session_id = ?", (session_id,))
        if not cur.rowcount:
            raise HTTPException(404, "no such agent")
        conn.execute("DELETE FROM cards WHERE session_id = ?", (session_id,))
        conn.commit()
    for i in ids:
        app.secrets.drop(i)
    return Response(status_code=204)


# --- Cards ---------------------------------------------------------------------------

def _text(value, limit: int = TEXT_MAX) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _url(value, what: str) -> str:
    url = _text(value, 2000)
    if url and not url.startswith(("http://", "https://")):
        raise HTTPException(400, f"{what} must start with http:// or https://")
    return url


def check_ask(body: dict) -> dict:
    """An ask card's body, cleaned, or a 400 that says what shape was expected."""
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be an object")
    questions = body.get("questions")
    if not isinstance(questions, list) or not 1 <= len(questions) <= QUESTIONS_MAX:
        raise HTTPException(400, f"questions: a list of 1 to {QUESTIONS_MAX} questions")
    clean, ids = [], set()
    for i, q in enumerate(questions, 1):
        if isinstance(q, str):
            q = {"label": q}
        if not isinstance(q, dict) or not _text(q.get("label")):
            raise HTTPException(400, f"question {i} has no label")
        qid = _text(q.get("id"), 60) or f"q{i}"
        if qid in ids:
            raise HTTPException(400, f"question {i}: id {qid!r} is used twice")
        ids.add(qid)
        qtype = _text(q.get("type")) or "text"
        if qtype not in QUESTION_TYPES:
            raise HTTPException(400, f"question {i}: type must be one of {', '.join(QUESTION_TYPES)}")
        out = {"id": qid, "label": _text(q["label"], 500), "type": qtype,
               "optional": bool(q.get("optional"))}
        if qtype in ("choice", "multi"):
            options = q.get("options")
            if (not isinstance(options, list) or not 1 <= len(options) <= OPTIONS_MAX
                    or not all(_text(o) for o in options)):
                raise HTTPException(400, f"question {i}: a {qtype} needs 1 to {OPTIONS_MAX} options")
            out["options"] = list(dict.fromkeys(_text(o, 200) for o in options))
        for key, limit in (("placeholder", 200), ("help", 500)):
            if _text(q.get(key)):
                out[key] = _text(q.get(key), limit)
        if q.get("link"):
            out["link"] = _url(q["link"], f"question {i}'s link")
        if q.get("default") is not None:
            out["default"] = q["default"]
        clean.append(out)
    return {"intro": _text(body.get("intro")), "questions": clean}


def check_answers(body: dict, answers: dict) -> dict:
    """One answer per question (null for an optional one left blank), or a 422."""
    if not isinstance(answers, dict):
        raise Unprocessable("answers must be an object")
    out = {}
    for q in body["questions"]:
        v = answers.get(q["id"])
        if isinstance(v, str):
            v = v.strip()[:TEXT_MAX]
        if v in (None, "", []):
            if not q.get("optional"):
                raise Unprocessable(f"answer needed: {q['label']}")
            out[q["id"]] = None
            continue
        t = q["type"]
        if t in ("text", "long", "choice") and not isinstance(v, str):
            raise Unprocessable(f"{q['label']}: expected text")
        if t == "choice" and v not in q["options"]:
            raise Unprocessable(f"{q['label']}: not one of the options")
        if t == "multi" and (not isinstance(v, list) or not all(
                isinstance(x, str) and x in q["options"] for x in v)):
            raise Unprocessable(f"{q['label']}: expected a list of the options")
        if t == "yes_no" and not isinstance(v, bool):
            raise Unprocessable(f"{q['label']}: expected true or false")
        if t == "number" and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise Unprocessable(f"{q['label']}: expected a number")
        out[q["id"]] = v
    return out


def _check_secret(body: dict) -> tuple[dict, str]:
    values = body.get("values") if isinstance(body, dict) else None
    if (not isinstance(values, dict) or not 1 <= len(values) <= SECRET_FIELDS_MAX
            or not all(isinstance(k, str) and k.strip() for k in values)
            or not all(isinstance(v, str) and v and len(v) <= TEXT_MAX for v in values.values())):
        raise HTTPException(400, f"a secret body is {{\"values\": {{name: value}}}} with 1 to"
                                 f" {SECRET_FIELDS_MAX} non-empty string values")
    return {k.strip()[:80]: v for k, v in values.items()}, _text(body.get("note"))


class CardIn(BaseModel):
    session_id: str = ""
    kind: str = "ask"
    title: str
    body: dict = {}
    ttl: Optional[int] = None    # secret: seconds the values are held (also accepted in body)
    machine: str = ""
    cwd: str = ""
    project_id: str = ""   # else the deepest project containing cwd


def project_secrets(app: Party, project_id: str) -> list[dict]:
    """The project's open secret cards (names and note only, never values)."""
    with app.conn() as conn:
        expire_secrets(app, conn)
        return [card_row(r) for r in conn.execute(
            "SELECT * FROM cards WHERE kind = 'secret' AND status = 'open' AND project_id = ?"
            " ORDER BY id", (project_id,))]


def _card(conn, card_id: int) -> dict:
    r = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such card")
    return card_row(r)


def _save(conn, card_id: int, **sets) -> dict:
    sets["updated_at"] = time.time()
    if sets.get("status") in ("done", "dismissed"):
        sets["done_at"] = sets["updated_at"]
    for k in ("body", "reply"):
        if k in sets:
            sets[k] = json.dumps(sets[k])
    conn.execute(f"UPDATE cards SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
                 (*sets.values(), card_id))
    conn.commit()
    return _card(conn, card_id)


@router.post("/cards")
def post_card(card: CardIn, app: Party = Depends(party)):
    title = card.title.strip()[:200]
    if not title:
        raise HTTPException(400, "title is empty")
    if card.kind == "ask":
        raise HTTPException(400, "ask cards are gone: use a request file (party-ask ask)")
    if card.kind != "secret":
        raise HTTPException(400, "kind must be 'secret'")
    machine = card.machine.strip() or app.config.machine
    session = card.session_id.strip() or f"{machine}:{card.cwd or '~'}"
    now = time.time()
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    if card.project_id:
        project = next((p for p in projects if p["id"] == card.project_id), None)
        if project is None:
            raise HTTPException(404, "no such project")
    else:
        project = project_of(card.cwd, machine, projects)
        if project is None:
            raise HTTPException(400, f"no project contains {card.cwd or 'that folder'}:"
                                     " add the folder as a project, or send project_id")
    values, note = _check_secret(card.body)
    ttl = card.ttl if card.ttl is not None else card.body.get("ttl", SECRET_TTL_DEFAULT)
    try:
        ttl = max(60, min(int(ttl), SECRET_TTL_MAX))
    except (TypeError, ValueError):
        raise HTTPException(400, "ttl must be a number of seconds")
    body = {"names": list(values), "note": note, "expires_at": now + ttl}
    with app.conn() as conn:
        _ensure(conn, session, machine, card.cwd)
        cur = conn.execute("INSERT INTO cards (session_id, project_id, kind, title, body, created_at,"
                           " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (session, project["id"], card.kind, title, json.dumps(body), now, now))
        card_id = cur.lastrowid
        app.secrets.put(card_id, values, body["expires_at"])
        conn.commit()
        return _card(conn, card_id)


@router.get("/cards/{card_id}")
def get_card(card_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        expire_secrets(app, conn)
        return _card(conn, card_id)


@router.get("/cards/{card_id}/secret")
def reveal_secret(card_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        expire_secrets(app, conn)
        c = _card(conn, card_id)
    if c["kind"] != "secret":
        raise HTTPException(404, "not a secret card")
    values = app.secrets.get(card_id) if c["status"] == "open" else None
    if values is None:
        raise HTTPException(410, "this secret is gone: the card was closed or expired")
    return JSONResponse({"values": values}, headers={"Cache-Control": "no-store"})


class AnswerIn(BaseModel):
    answers: dict = {}
    note: str = ""


@router.post("/cards/{card_id}/answer")
def answer(card_id: int, body: AnswerIn, app: Party = Depends(party)):
    with app.conn() as conn:
        c = _card(conn, card_id)
        if c["kind"] != "ask":
            raise HTTPException(409, "not an ask card")
        if c["status"] != "open":
            raise HTTPException(409, f"this card is already {c['status']}")
        reply: dict = {"answers": check_answers(c["body"], body.answers)}
        if body.note.strip():
            reply["note"] = body.note.strip()[:TEXT_MAX]
        return _save(conn, card_id, status="done", reply=reply)


@router.post("/cards/{card_id}/dismiss")
def dismiss(card_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        c = _card(conn, card_id)
        if c["status"] != "open":
            raise HTTPException(409, f"this card is already {c['status']}")
        app.secrets.drop(card_id)
        return _save(conn, card_id, status="dismissed")


@router.post("/cards/{card_id}/done")
def finish(card_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        c = _card(conn, card_id)
        if c["kind"] != "secret":
            raise HTTPException(409, "an ask card is finished by answering it (/answer)")
        if c["status"] != "open":
            raise HTTPException(409, f"this card is already {c['status']}")
        app.secrets.drop(card_id)
        return _save(conn, card_id, status="done")


class CardPatch(BaseModel):
    title: Optional[str] = None
    body: dict


@router.put("/cards/{card_id}")
def revise(card_id: int, patch: CardPatch, app: Party = Depends(party)):
    """Replace an ask card's questions (and title). It reopens, unanswered."""
    with app.conn() as conn:
        c = _card(conn, card_id)
        if c["kind"] != "ask":
            raise HTTPException(409, f"a {c['kind']} card cannot be revised: post a new one")
        if c["status"] == "dismissed":
            raise HTTPException(409, "this card was dismissed")
        sets: dict = {"status": "open", "reply": {}, "body": check_ask(patch.body), "done_at": None}
        if patch.title is not None and patch.title.strip():
            sets["title"] = patch.title.strip()[:200]
        return _save(conn, card_id, **sets)

