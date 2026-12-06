"""A chat turned into a loop — "Loop this" on any conversation.

    POST   /chats/{id}/loop   put this chat on a schedule
    DELETE /chats/{id}/loop   take it off again; the chat and its history stay

2026-09-28: a loop is just a chat that keeps going on its own. A PERSISTENT loop
already is exactly that — one chat, a turn per tick, which the user can talk to between ticks
(docs/loops.md "Persistent sessions") — so this module does not add a second kind of
loop. It creates an ordinary persistent loop and hands it THIS chat as its session.
From then on the scheduler, the guards, the refresh and the updates treat it like any
other session chat, because it is one.

What adopting changes on the chat:
- `source` becomes 'loop' (or 'job', with no project), `loop_id` and `loop_session` are
  set. Every "is this turn a run" test in the server keys on those, and a session chat
  that kept `source = 'user'` would have its ticks never counted as runs.
- Nothing else. It keeps its machine, directory, model and Claude session — a chat never
  moves, so the loop takes them from the chat rather than the other way round.

The first tick resumes a Claude session that has never seen the loop's instructions,
so the loop is created with `prime_due` set and that tick gets the full prompt
(`loops._prepare_checkin`, `primed`). Without a pull: the conversation's tree is its own.

Refreshing works as for any persistent loop — when the session fills up it is wrapped up
and a new session chat takes over. The user accepted that (2026-09-28): turning a chat into
a loop means taking the loop's rules with it.

Its own file because loops.py is far past the size cap.
"""

from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import loops

router = APIRouter()


class ChatLoopIn(BaseModel):
    hours: int | None = None
    # The loop's focus -- what each check-in should do. Blank means "your usual check".
    prompt: str | None = None
    # Defaults to the chat's title.
    name: str | None = None
    # Switched on at once unless told otherwise: "loop this" means loop it.
    enabled: bool = True


def _chat_or_404(conn, chat_id: str):
    c = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
    if not c:
        raise HTTPException(404, "no such chat")
    return c


@router.post("/chats/{chat_id}/loop")
def loop_chat(chat_id: str, body: ChatLoopIn):
    with closing(loops._db()) as conn:
        c = _chat_or_404(conn, chat_id)
        if c["loop_id"]:
            raise HTTPException(409, "this chat already belongs to a loop")
        # A command is a fresh run by design (docs/commands.md) and never resumes, so
        # it is not a conversation a schedule could continue.
        if c["source"] not in ("user", "assistant"):
            raise HTTPException(409, "only a chat you started can be turned into a loop")
        project = None
        if c["project_id"]:
            project = conn.execute("SELECT * FROM projects WHERE id = ?",
                                   (c["project_id"],)).fetchone()
            if project and project["archived_at"]:
                raise HTTPException(409, "project is archived")
    # WHERE IT RUNS IS WHERE THE CHAT IS. A project loop stands in the project's folder
    # unless it overrides the directory, so a chat somewhere else in it (a worktree)
    # becomes that override; a chat with no project becomes a job on its own machine.
    wd = (c["workdir"] or "").strip()
    if project:
        workdir = "" if wd in ("", project["path"]) else wd
        machine_id = None
    else:
        workdir, machine_id = wd, c["machine_id"]
    name = (body.name or "").strip() or (c["title"] or "Loop")[:40]
    loop = loops.create_loop(
        loops.LoopIn(name=name, hours=body.hours, prompt=body.prompt,
                     model=c["model"] or "claude", machine_id=machine_id,
                     workdir=workdir, session="persistent"),
        c["project_id"])
    lid = loop["id"]
    with closing(loops._db()) as conn:
        conn.execute("UPDATE loops SET session_chat_id = ?, prime_due = 1, "
                     "  model = ? WHERE id = ?", (chat_id, c["model"] or "", lid))
        conn.execute("UPDATE chats SET loop_id = ?, loop_session = 1, source = ?, "
                     "  archived_at = NULL WHERE id = ?",
                     (lid, "loop" if c["project_id"] else "job", chat_id))
        conn.commit()
    if body.enabled:
        return loops.set_loop(lid, loops.LoopIn(enabled=True))
    return loops.get_loop_by_id(lid)


@router.delete("/chats/{chat_id}/loop")
def unloop_chat(chat_id: str):
    """Take the chat off its schedule. The loop row goes; the chat stays, as a chat.

    `loops.delete_loop` already gives every chat of the loop back to the Chats list
    (`source = 'user'`), which is what should happen to this one and to any older
    session a refresh rotated away from.
    """
    with closing(loops._db()) as conn:
        c = _chat_or_404(conn, chat_id)
        lid = c["loop_id"]
        loop = conn.execute("SELECT * FROM loops WHERE id = ?", (lid,)).fetchone() \
            if lid else None
        if not loop or loop["session_chat_id"] != chat_id:
            raise HTTPException(409, "this chat is not a loop's session")
        # A tick still running would finish into a loop that no longer exists.
        if c["tick_run"] is not None:
            raise HTTPException(409, "a check-in is running; stop looping when it ends")
    out = loops.delete_loop(lid)
    with closing(loops._db()) as conn:
        conn.execute("UPDATE chats SET loop_session = 0 WHERE loop_session = 1 "
                     "AND id = ?", (chat_id,))
        conn.commit()
    return out
