"""Todos: short-lived asks on a project, kept as files in its own `.party/todos/` folder.

    <project>/.party/todos/<id>.json     one open todo per file

2026-12-06: "Todos are meant to be temporary and should always be few in number.
Agents are mainly the one using this... I want it to be in the party folder and then
party can detect unfinished todos from there." So THE FILES ARE THE TODOS. Party keeps
no table of them: every list here is read from the project folders, and a todo that is
done is deleted. The one exception is an answered decision, which stays (done, with its
answer) until a run has been told the answer (`mark_delivered`), then goes too.

An agent files one with the `todo` skill's script, which writes the file itself, or by
hand: the least a file needs is {"text": "..."}; its name is its id and everything else
has a default. Writes are atomic (temp file + rename). The folder is gitignored.

A todo is FOR the user (`assignee` "joe": something only they can do or decide) or FOR the agent
(the user leaving work for a run), and says who wrote it (`added_by`). The ask fits one phone
line (TEXT_MAX); the reasoning goes in `detail`, the deciding fact in `why`. A decision
has 2-4 options and may recommend one.

Before 2026-12-06 todos were rows in `project_todos` (Loopland's, then Party's); the
open ones were written out as files once and the table is no longer read.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()
_db = None

FOLDER = os.path.join(".party", "todos")
TEXT_MAX = 120
KINDS = ("decision", "task")
# A drop (drops.py) is a todo too: the user pastes a secret or picks a file. It is written
# by the drop itself, never through the API, and carries only where the value goes.
READ_KINDS = KINDS + ("drop",)
OPTIONS_MAX = 4
ASSIGNEES = ("joe", "agent")
AUTHORS = ("joe", "agent")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def configure(db):
    global _db
    _db = db


def init(conn):
    """Nothing to make: todos are files. The old table is left for its history."""


# --- files ------------------------------------------------------------------------------

def folder(project_path: str) -> Path:
    return Path(project_path) / FOLDER


def _write(path: Path, todo: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ignore = path.parent / ".gitignore"   # temporary: never in the repo's history
    if not ignore.exists():
        ignore.write_text("*\n")
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    tmp.write_text(json.dumps(todo, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path, project: dict) -> dict | None:
    """One todo file, with defaults filled in. None for one that is not a todo."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not str(d.get("text") or "").strip():
        return None
    opts = d.get("options") or []
    try:
        created = float(d.get("created_at") or path.stat().st_mtime)
    except (OSError, TypeError, ValueError):
        created = time.time()
    return {"id": path.stem, "project_id": project["id"], "text": str(d["text"]).strip(),
            "detail": str(d.get("detail") or ""), "chat_id": d.get("chat_id"),
            "done": bool(d.get("done")), "answer": str(d.get("answer") or ""),
            "created_at": created, "done_at": d.get("done_at"),
            "delivered_at": d.get("delivered_at"),
            "kind": d.get("kind") if d.get("kind") in READ_KINDS else "task",
            "drop": d.get("drop") if d.get("kind") == "drop" and isinstance(d.get("drop"), dict) else None,
            "options": [str(o) for o in opts] if isinstance(opts, list) else [],
            "recommend": str(d.get("recommend") or ""), "why": str(d.get("why") or ""),
            "assignee": d.get("assignee") if d.get("assignee") in ASSIGNEES else "joe",
            "added_by": d.get("added_by") if d.get("added_by") in AUTHORS else "agent",
            "marker": str(d.get("marker") or "")}


def _stored(t: dict) -> dict:
    """What goes in the file: the todo without what the file's place already says."""
    return {k: v for k, v in t.items() if k not in ("id", "project_id")}


def _projects(conn, project_id: str | None = None, archived: bool = True) -> list[dict]:
    sql, args = "SELECT * FROM projects", []
    if project_id:
        sql, args = sql + " WHERE id = ?", [project_id]
    rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if not archived:
        rows = [r for r in rows if not r.get("archived") and not r.get("archived_at")]
    return rows


def _project(conn, project_id: str) -> dict:
    rows = _projects(conn, project_id)
    if not rows:
        raise HTTPException(404, "no such project")
    return rows[0]


def in_project(project: dict) -> list[dict]:
    d = folder(project.get("path") or "")
    if not d.is_dir():
        return []
    out = []
    for p in d.glob("*.json"):
        if p.name.startswith(".") or not _ID.match(p.stem):
            continue
        t = _read(p, project)
        if t:
            out.append(t)
    return out


def _find(conn, todo_id: str) -> tuple[dict, Path, dict]:
    if not _ID.match(todo_id or ""):
        raise HTTPException(404, "no such todo")
    for project in _projects(conn):
        p = folder(project.get("path") or "") / (todo_id + ".json")
        if p.is_file():
            t = _read(p, project)
            if t:
                return t, p, project
    raise HTTPException(404, "no such todo")


def public(t: dict) -> dict:
    return {k: v for k, v in t.items() if k != "marker" and not (k == "drop" and v is None)}


def write_drop(project: dict, drop: dict) -> None:
    """A waiting drop, as a todo on its project. Never the value: what to ask for, and where
    it will be written."""
    t = {"text": drop["label"], "detail": drop.get("note") or "", "why": "", "kind": "drop",
         "options": [], "recommend": "", "assignee": "joe", "added_by": "agent",
         "created_at": drop["created_at"], "done": False, "answer": "",
         "drop": {"id": drop["id"], "kind": drop["kind"], "dest": drop["dest"],
                  "hint": drop.get("hint") or "", "overwrite": bool(drop.get("overwrite")),
                  "expires_at": drop["expires_at"], "session_id": drop.get("session_id") or ""}}
    _write(folder(project["path"]) / (drop["id"] + ".json"), t)


def remove(project_path: str, todo_id: str) -> None:
    if _ID.match(todo_id or ""):
        (folder(project_path) / (todo_id + ".json")).unlink(missing_ok=True)


def waiting_drops(conn) -> list[tuple[dict, dict]]:
    """Every drop still on a todo, with its project: what a restarted server picks back up."""
    out = []
    for p in _projects(conn, archived=False):
        for t in in_project(p):
            if t["kind"] == "drop" and t.get("drop"):
                out.append((p, t))
    return out


# --- the shape --------------------------------------------------------------------------

class TodoIn(BaseModel):
    text: str
    detail: str | None = None
    chat_id: str | None = None   # a run's own chat, so the todo points back at it
    kind: str = "task"
    options: list[str] | None = None
    recommend: str | None = None
    why: str | None = None
    assignee: str = "joe"        # who it is FOR
    added_by: str | None = None  # who WROTE it; left out, it follows from `assignee`


class TodoPathIn(TodoIn):
    """A todo for the project whose folder is `project_path`."""
    project_path: str


class TodoPatch(BaseModel):
    done: bool | None = None
    text: str | None = None
    detail: str | None = None
    answer: str | None = None
    kind: str | None = None
    options: list[str] | None = None
    recommend: str | None = None
    why: str | None = None


def _validate(kind: str, text: str, options: list[str] | None,
              recommend: str | None) -> tuple[str, str, list[str], str]:
    """Enforce the shape. The messages are for the MODEL that filed the todo: they are the
    only feedback a run gets, so they teach the shape rather than only refuse it."""
    text = (text or "").strip()
    if not text:
        raise HTTPException(400, "a todo needs text")
    if kind not in KINDS:
        raise HTTPException(
            400, "kind must be 'decision' or 'task'; if nothing is needed from the user it is an "
            "UPDATE, not a todo -- put it in your run's update or NOTES.md")
    if len(text) > TEXT_MAX:
        raise HTTPException(
            400, "the ask must fit in %d characters as a question or an imperative "
            "(got %d) -- the reasoning goes in `detail`, the one number that matters "
            "in `why`" % (TEXT_MAX, len(text)))
    opts = [o.strip() for o in (options or []) if o.strip()]
    if kind == "decision":
        if not (2 <= len(opts) <= OPTIONS_MAX):
            raise HTTPException(400, "a decision needs 2-%d options" % OPTIONS_MAX)
        if any(len(o) > 60 for o in opts):
            raise HTTPException(400, "each option must be 60 characters or under")
    elif opts:
        raise HTTPException(400, "a task takes no options -- if the user needs to pick between "
                                 "choices, file it as a decision")
    rec = (recommend or "").strip()
    if rec and rec not in opts:
        raise HTTPException(400, "recommend must be one of the options")
    return kind, text, opts, rec


def _new(project: dict, body: TodoIn, marker: str = "") -> dict:
    kind, text, opts, rec = _validate(body.kind, body.text, body.options, body.recommend)
    assignee = (body.assignee or "joe").strip()
    if assignee not in ASSIGNEES:
        raise HTTPException(400, "assignee must be 'joe' or 'agent'")
    added_by = (body.added_by or ("joe" if assignee == "agent" else "agent")).strip()
    if added_by not in AUTHORS:
        raise HTTPException(400, "added_by must be 'joe' or 'agent'")
    if assignee == "agent" and kind != "task":
        raise HTTPException(400, "a todo for the agent is a task; decisions are for the user")
    why = (body.why or "").strip()
    if len(why) > 300:
        raise HTTPException(400, "why must fit in 300 characters (got %d)" % len(why))
    t = {"id": uuid.uuid4().hex[:12], "project_id": project["id"], "text": text,
         "detail": (body.detail or "").strip(), "chat_id": body.chat_id, "done": False,
         "answer": "", "created_at": time.time(), "done_at": None, "delivered_at": None,
         "kind": kind, "options": opts, "recommend": rec, "why": why,
         "assignee": assignee, "added_by": added_by, "marker": marker}
    _write(folder(project["path"]) / (t["id"] + ".json"), _stored(t))
    return t


# --- reading ----------------------------------------------------------------------------

def for_project(conn, project_id: str, include_done: bool = True,
                limit: int = 50, assignee: str | None = None) -> list[dict]:
    """Open ones first, newest first within each."""
    rows = [t for t in in_project(_project(conn, project_id))
            if (include_done or not t["done"]) and (not assignee or t["assignee"] == assignee)]
    rows.sort(key=lambda t: (t["done"], -t["created_at"]))
    return [public(t) for t in rows[:limit]]


@router.get("/todos/open")
def open_todos(assignee: str = "joe", limit: int = 200):
    """Every project's open todos in one list, newest first, each with its project."""
    with closing(_db()) as conn:
        projects = _projects(conn)
    rows = []
    for p in projects:
        for t in in_project(p):
            if not t["done"] and t["assignee"] == assignee:
                rows.append({**public(t), "project_name": p.get("name") or "",
                             "project_path": p.get("path") or ""})
    rows.sort(key=lambda t: -t["created_at"])
    return rows[:max(1, min(limit, 500))]


@router.get("/projects/{project_id}/todos")
def list_todos(project_id: str, assignee: str | None = None):
    with closing(_db()) as conn:
        return for_project(conn, project_id, assignee=assignee)


def open_for_agent(conn, project_id: str) -> list[dict]:
    """What the user left FOR the agent, oldest first: the order they wrote them in."""
    rows = [t for t in in_project(_project(conn, project_id))
            if not t["done"] and t["assignee"] == "agent"]
    return [public(t) for t in sorted(rows, key=lambda t: t["created_at"])]


def answered_undelivered(conn, project_id: str) -> list[dict]:
    """The user's answers the runs have not been told yet."""
    rows = [t for t in in_project(_project(conn, project_id)) if _waits(t)]
    return [public(t) for t in sorted(rows, key=lambda t: t["done_at"] or 0)]


def _waits(t: dict) -> bool:
    """A decision the user answered stays until a run has been told the answer."""
    return (t["done"] and t["kind"] == "decision" and t["assignee"] == "joe"
            and bool(t["answer"]) and not t["delivered_at"])


def mark_delivered(conn, project_id: str, before: float | None = None):
    """A run has been told: those todos are finished, and their files go. Called when
    the run ENDS, so one that dies first leaves the answer for the next."""
    project = _project(conn, project_id)
    for t in in_project(project):
        if _waits(t) and (not before or (t["done_at"] or 0) <= before):
            (folder(project["path"]) / (t["id"] + ".json")).unlink(missing_ok=True)


# --- writing ----------------------------------------------------------------------------

@router.post("/projects/{project_id}/todos")
def add_todo(project_id: str, body: TodoIn):
    """Add one: from a run over curl, the app, or anything that cannot write the file."""
    with closing(_db()) as conn:
        project = _project(conn, project_id)
    return public(_new(project, body))


@router.post("/todos")
def add_todo_by_path(body: TodoPathIn):
    """Add one to the project in that folder. 404 when no project here is in it."""
    want = os.path.realpath(os.path.expanduser(body.project_path.strip()))
    with closing(_db()) as conn:
        hit = next((p for p in _projects(conn) if p.get("path")
                    and os.path.realpath(os.path.expanduser(p["path"])) == want), None)
    if not hit:
        raise HTTPException(404, "no project here is in that folder")
    return public(_new(hit, body))


class BroadcastIn(BaseModel):
    text: str
    detail: str | None = None
    project_ids: list[str] | None = None


@router.post("/todos/broadcast")
def broadcast_todo(body: BroadcastIn):
    """One todo for the agent on many projects at once: a file in each."""
    with closing(_db()) as conn:
        if body.project_ids is not None:
            ids = list(dict.fromkeys(body.project_ids))
            if not ids:
                raise HTTPException(400, "project_ids must not be empty")
            projects = [p for p in _projects(conn) if p["id"] in ids]
            missing = [i for i in ids if i not in {p["id"] for p in projects}]
            if missing:
                raise HTTPException(400, "no such project(s): %s" % ", ".join(missing))
            archived = [p["id"] for p in projects if p.get("archived") or p.get("archived_at")]
            if archived:
                raise HTTPException(400, "these projects are archived: %s" % ", ".join(archived))
        else:
            projects = _projects(conn, archived=False)
    made = [_new(p, TodoIn(text=body.text, detail=body.detail, assignee="agent"))["id"]
            for p in projects]
    return {"created": len(made), "todo_ids": made}


def note_once(conn, project_id: str, marker: str, text: str, detail: str = "",
              chat_id: str | None = None) -> bool:
    """A todo the SERVER noticed (a loop failing again and again), at most one open at a
    time: a condition that stays true would otherwise file the same line every run."""
    project = _project(conn, project_id)
    if any(not t["done"] and (t["marker"] == marker or t["text"].startswith(marker))
           for t in in_project(project)):
        return False
    text = text if len(text) <= TEXT_MAX else text[:TEXT_MAX - 1].rstrip() + "…"
    _new(project, TodoIn(text=text, detail=detail, chat_id=chat_id), marker=marker)
    return True


@router.patch("/todos/{todo_id}")
def update_todo(todo_id: str, body: TodoPatch):
    """Close, answer or AMEND one. New information about an open ask patches it rather
    than filing a second. Closing deletes the file, unless it carries an answer a run
    still has to be told."""
    with closing(_db()) as conn:
        t, path, project = _find(conn, todo_id)
    if t["kind"] == "drop":
        if body.done:
            _dismiss_drop(todo_id)
            path.unlink(missing_ok=True)
            return public({**t, "done": True})
        raise HTTPException(400, "a drop is filled in the app, or closed")
    if body.kind is not None or body.text is not None or body.options is not None \
            or body.recommend is not None:
        kind, text, opts, rec = _validate(
            body.kind if body.kind is not None else t["kind"],
            body.text if body.text is not None else t["text"],
            body.options if body.options is not None else t["options"],
            body.recommend if body.recommend is not None else t["recommend"])
        t.update(kind=kind, text=text, options=opts, recommend=rec)
    if body.detail is not None:
        t["detail"] = body.detail.strip()
    if body.why is not None:
        why = body.why.strip()
        if len(why) > 300:
            raise HTTPException(400, "why must fit in 300 characters (got %d)" % len(why))
        t["why"] = why
    if body.answer is not None:
        t["answer"], t["delivered_at"] = body.answer.strip(), None
    if body.done is not None:
        t["done"], t["done_at"] = bool(body.done), (time.time() if body.done else None)
    if t["done"] and not _waits(t):
        path.unlink(missing_ok=True)
        return public(t)
    _write(path, _stored(t))
    return public(t)


def _dismiss_drop(drop_id: str) -> None:
    from . import host
    try:
        host.APP.drops.dismiss(drop_id)
    except Exception:  # noqa: BLE001 -- already closed, or lost: the todo goes either way
        pass


@router.delete("/todos/{todo_id}")
def delete_todo(todo_id: str):
    with closing(_db()) as conn:
        try:
            t, path, _ = _find(conn, todo_id)
        except HTTPException:
            return {"deleted": todo_id}
    if t["kind"] == "drop":
        _dismiss_drop(todo_id)
    path.unlink(missing_ok=True)
    return {"deleted": todo_id}
