"""Todos: what a project's agents left you to do or decide, and your own, on each project.

They live in Party's own database (`project_todos`, loops/todos.py, moved in from
Loopland on 2026-12-06): a loop's run files one with the `todo` skill's script, and the
app shows them on their project. This module adds the app's side: one list across
projects with each todo's Party project, your own todos (`added_by` "joe"), and handing
one to an agent.

HANDED TO AN AGENT (2026-12-05, the user; Dodo's swipe-right, which this replaces): `POST
/todos/{id}/agent` starts a chat in the todo's project with the todo as its first turn.
`todo_agents` keeps which chat and how it went; a watcher settles it when the turn ends,
from the reply's last line (`TODO: done — ...` or `TODO: needs you — ...`). Done closes the
todo with the summary as its answer; needs you leaves it open with the summary on it, and
handing it over again carries on in the same chat.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from . import chats as chatmod
from .loops import todos as store
from .projects import all_projects, get_project
from .state import Party, party

router = APIRouter()


def _open() -> list[dict]:
    return store.open_todos()


@router.get("/todos")
def list_todos(project_id: Optional[str] = None, app: Party = Depends(party)):
    rows = _open()
    with app.conn() as conn:
        names = {p["id"]: p["name"] for p in all_projects(conn, archived=False)}
    settle(app)
    with app.conn() as conn:
        handed = {r["todo_id"]: r for r in conn.execute("SELECT * FROM todo_agents")}
    out = []
    for t in rows:
        pid = t.get("project_id") if t.get("project_id") in names else None
        item = {**t, "source_project_id": t.get("project_id"), "project_id": pid}
        if pid:
            item["project_name"] = names[pid]
        item["added_by"] = t.get("added_by") or "agent"
        h = handed.get(t.get("id"))
        if h:
            item["agent"] = {"status": h["status"], "summary": h["summary"], "chat_id": h["chat_id"],
                             "started_at": h["started_at"], "ended_at": h["ended_at"]}
        if project_id is None or item["project_id"] == project_id:
            out.append(item)
    return {"enabled": True, "error": "", "todos": out}


class TodoIn(store.TodoIn):
    project_id: Optional[str] = None
    project_path: Optional[str] = None


@router.post("/todos")
def add_todo(body: TodoIn, app: Party = Depends(party)):
    """One on a project, by its id (the app: yours, `added_by` "joe") or by its folder (a
    script that knows only where it stands)."""
    fields = body.model_dump(exclude={"project_id", "project_path"})
    if body.project_id:
        with app.conn() as conn:
            project = get_project(app, conn, body.project_id)
        fields["added_by"] = body.added_by or "joe"
        got = store.add_todo(project["id"], store.TodoIn(**fields))
        return {**got, "project_id": project["id"], "project_name": project["name"]}
    if body.project_path:
        return store.add_todo_by_path(store.TodoPathIn(**fields, project_path=body.project_path))
    raise HTTPException(400, "say which project: project_id or project_path")


# --- Handed to an agent ---------------------------------------------------------------

SUMMARY_MAX = 160
OUTCOME = re.compile(r"^\s*TODO:\s*(done|needs you)\s*[—–:-]*\s*(.*)$", re.I)


def prompt(todo: dict, project_name: str) -> str:
    lines = [f'A todo from the "{project_name}" project, handed to you to do:', "", f"Todo: {todo.get('text', '')}"]
    if todo.get("detail"):
        lines.append(f"Detail: {todo['detail']}")
    if todo.get("why"):
        lines.append(f"Why: {todo['why']}")
    return "\n".join(lines + [
        "",
        "Do it here, in this project. Nobody is watching this chat, so do not stop to ask",
        "small questions: make the sensible choice and say what you chose.",
        "",
        "End your reply with exactly one last line, in one of these forms:",
        "TODO: done — <what you did, in a few words>",
        "TODO: needs you — <what has to be done or decided by a person, in a few words>",
    ])


def follow_up(todo: dict) -> str:
    lines = [f'"{todo.get("text", "")}" was handed back to you. Carry on from where you stopped.']
    if todo.get("detail"):
        lines.append(f"Its detail now says: {todo['detail']}")
    return "\n".join(lines + ["End with the same TODO: line as before."])


def outcome(reply: str) -> tuple[str, str]:
    """The reply's last `TODO:` line, as (status, summary). None there: done, with its first line."""
    lines = [l.strip() for l in (reply or "").split("\n") if l.strip()]
    for line in reversed(lines):
        m = OUTCOME.match(line)
        if m:
            return ("done" if m.group(1).lower() == "done" else "needs_you"), m.group(2)[:SUMMARY_MAX]
    return "done", (lines[0] if lines else "")[:SUMMARY_MAX]


@router.post("/todos/{todo_id}/agent")
def hand_to_agent(todo_id: str, app: Party = Depends(party)):
    """Start (or, after needs you or failed, continue) a chat that does the todo."""
    todo = next((t for t in _open() if t.get("id") == todo_id), None)
    if not todo:
        raise HTTPException(404, "no such open todo")
    if todo.get("kind") == "decision":
        raise HTTPException(409, "a decision is yours to make; answer it instead")
    with app.conn() as conn:
        project = next((p for p in all_projects(conn, archived=False)
                        if p["id"] == todo.get("project_id")), None)
        if not project:
            raise HTTPException(409, "the todo's project is archived or gone")
        had = conn.execute("SELECT * FROM todo_agents WHERE todo_id = ?", (todo_id,)).fetchone()
    if had and had["status"] == "working":
        return _agent_row(had)
    again = had and had["status"] in ("needs_you", "failed")
    if again:
        try:
            chatmod.send_message(had["chat_id"], chatmod.MessageIn(text=follow_up(todo)), app)
            chat_id = had["chat_id"]
        except HTTPException as e:
            if e.status_code != 404:
                raise
            again = False  # the chat was deleted: start a fresh one
    if not again:
        chat_id = chatmod.create_chat(chatmod.ChatIn(project_id=project["id"], text=prompt(todo, project["name"])),
                                      app)["id"]
    now = time.time()
    with app.conn() as conn:
        conn.execute("INSERT INTO todo_agents (todo_id, chat_id, project_id, status, summary, started_at)"
                     " VALUES (?, ?, ?, 'working', '', ?) ON CONFLICT(todo_id) DO UPDATE SET"
                     " chat_id = excluded.chat_id, status = 'working', summary = '', started_at = excluded.started_at,"
                     " ended_at = NULL", (todo_id, chat_id, project["id"], now))
        conn.commit()
        return _agent_row(conn.execute("SELECT * FROM todo_agents WHERE todo_id = ?", (todo_id,)).fetchone())


def _agent_row(r) -> dict:
    return {"todo_id": r["todo_id"], "status": r["status"], "summary": r["summary"], "chat_id": r["chat_id"],
            "started_at": r["started_at"], "ended_at": r["ended_at"]}


def settle(app: Party) -> None:
    """Every working todo whose turn has ended: done, needs you or failed. Never raises."""
    try:
        with app.conn() as conn:
            working = conn.execute("SELECT * FROM todo_agents WHERE status = 'working'").fetchall()
        for w in working:
            _settle_one(app, w)
    except Exception:  # noqa: BLE001 -- the next pass tries again
        pass


def _settle_one(app: Party, w) -> None:
    chat_id = w["chat_id"]
    with app.conn() as conn:
        chat = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if chat and app.runner.is_busy(chat_id):
            last = conn.execute("SELECT summary FROM steps WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
                                (chat_id,)).fetchone()
            if last and last["summary"]:
                conn.execute("UPDATE todo_agents SET summary = ? WHERE todo_id = ?",
                             (last["summary"][:SUMMARY_MAX], w["todo_id"]))
                conn.commit()
            return
        if not chat:
            status, summary = "failed", "the chat is gone"
        elif chat["error"]:
            status, summary = "failed", chat["error"][:SUMMARY_MAX]
        else:
            reply = conn.execute("SELECT text FROM messages WHERE chat_id = ? AND role = 'assistant'"
                                 " ORDER BY id DESC LIMIT 1", (chat_id,)).fetchone()
            status, summary = outcome(reply["text"] if reply else "")
    if status == "done":
        try:
            store.update_todo(w["todo_id"], store.TodoPatch(done=True, answer=summary or "Done by an agent"))
        except HTTPException:
            pass  # deleted meanwhile: nothing to close
    with app.conn() as conn:
        conn.execute("UPDATE todo_agents SET status = ?, summary = ?, ended_at = ? WHERE todo_id = ?",
                     (status, summary, time.time(), w["todo_id"]))
        conn.commit()


class Watcher:
    """Settles handed-over todos every few seconds, so one finished while nobody has the
    app open is still closed."""

    def __init__(self, app: Party, every: float = 5):
        self.app, self.every = app, every
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="todo-agents", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.every):
            settle(self.app)

    def shutdown(self) -> None:
        self._stop.set()
