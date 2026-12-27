"""The check of an agent's finished work by a second model.

ONE CHECK, OF THE WORK AS IT IS NOW. An agent's turn ends with its report: the coordinator
has that at once and the agent's place is free, while its checker reads the work. A new
check replaces the one before it, and an agent that goes back to work ends its check
(`drop`): a verdict on work that has changed since is worth nothing, and until 2026-12-27
such checks piled up behind each other until the model servers were full.

A CHECK IS SHORT. After `SECONDS` or `STEPS` it is stopped, and the same session is asked
for its verdict on what it has seen (`hurry`). If none comes then either, the work counts as
not checked.

What became of a check is in its message's `kind`: `check` (or `last`, the question for the
verdict) while it counts, `cut` once it was hurried, `late` when the verdict did not come in
time, `dropped` when nobody wants it any more.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from . import memory, prompts, roster, store, workspace

if TYPE_CHECKING:
    from .engine import Engine

ROUNDS = 2                 # how often a checker sends one task back before the coordinator decides
SECONDS, STEPS = 600.0, 40            # a check...
LAST_SECONDS, LAST_STEPS = 300.0, 10  # ...and the verdict it is then asked for
STEPS_SHOWN, STEP_CHARS = 120, 300
CHECK, LAST, CUT, LATE, DROPPED = "check", "last", "cut", "late", "dropped"
LIVE = (CHECK, LAST, LATE, "midcheck")   # (midcheck: of a server before 2026-12-27)


def folder(eng: "Engine", member_id: str) -> Path:
    """Where a checker finds the whole of a long history."""
    return Path(eng.app.config.db).parent / "party-checks" / member_id


def forget(eng: "Engine", member_id: str) -> None:
    shutil.rmtree(folder(eng, member_id), ignore_errors=True)


def _history(eng: "Engine", member_id: str, rows) -> tuple[list[str], str]:
    """The steps for the message, and the file with all of them when they do not fit."""
    name = lambda r: f"[{r['kind']}{' ' + r['name'] if r['name'] else ''}]"   # noqa: E731
    steps = [f"{name(r)} {store.one_line(r['summary'], STEP_CHARS)}" for r in rows]
    if len(steps) <= STEPS_SHOWN:
        return steps, ""
    where = folder(eng, member_id)
    where.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = where / "steps.txt"
    path.write_text("\n".join(f"{n}. {name(r)} {' '.join(r['summary'].split())}" for n, r in enumerate(rows, 1)) + "\n", encoding="utf-8")
    half = STEPS_SHOWN // 2
    return steps[:half] + [f"... {len(steps) - STEPS_SHOWN} steps left out here ..."] + steps[-half:], str(path)


def start(eng: "Engine", member_id: str) -> None:
    """Put an agent's work before its checker."""
    with eng.app.conn() as conn:
        m = store.get_member(conn, member_id)
        if not m:
            return
        p = store.get_party(conn, m["party_id"])
        rows = conn.execute("SELECT id, kind, name, summary FROM steps WHERE chat_id = ? AND id > ? ORDER BY id",
                            (m["chat_id"], m["checked_step"])).fetchall()
        earlier = [f"{c['author']}: {c['body']}" for c in store.comments(conn, m["thread_id"]) if c["kind"] in ("flag", "check", "result")]
    steps, file = _history(eng, member_id, rows)
    # A shared folder's changes are only this agent's if it is the one engineer in it.
    changed = workspace.changes(m["workdir"], m["base"]) if m["role"] == "engineer" else ""
    # The report itself is given apart: what is left of the thread is the history.
    text = prompts.check_request(p, m, steps, changed, earlier[:-1], file)
    with eng._tx() as tx:
        now = store.get_member(tx.conn, member_id)
        if not now or now["status"] != "checking" or now["report"] != m["report"]:
            return   # it went back to work, or was stopped, meanwhile
        chat = now["checker_chat"]
        if not chat:
            model = json.loads(store.get_party(tx.conn, p["id"])["models"])["checker"]
            chat = eng._new_chat(tx, p["project_id"], f"Checker of {m['name']}", model, m["workdir"])
            store.update(tx.conn, "party_members", member_id, checker_chat=chat)
        drop(tx, chat)
        eng._say(tx, chat, text, kind=CHECK)


def drop(tx, chat_id: str) -> None:
    """End whatever check this chat has, running or waiting. What the user asked there stays."""
    if not chat_id:
        return
    waiting = tx.conn.execute("SELECT id, kind FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1 ORDER BY id",
                              (chat_id,)).fetchall()
    old = [r["id"] for r in waiting if r["kind"] in LIVE]
    for n in old:
        tx.conn.execute("UPDATE messages SET pending = 0, kind = ? WHERE id = ?", (DROPPED, n))
    if old and old[0] == waiting[0]["id"]:   # the first is the one that runs
        tx.stops.append(chat_id)


# --- its limits ------------------------------------------------------------------------------

def _kind(conn, chat_id: str, turn: int) -> str:
    r = conn.execute("SELECT kind FROM messages WHERE chat_id = ? AND role = 'user' AND turn = ?", (chat_id, turn)).fetchone()
    return (r["kind"] or "") if r else ""


def is_last(conn, chat_id: str) -> bool:
    """Is the turn that starts now the question for the verdict?"""
    r = conn.execute("SELECT kind FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1 ORDER BY id LIMIT 1", (chat_id,)).fetchone()
    return bool(r) and r["kind"] == LAST


def too_many(conn, chat_id: str, turn: int, event: dict) -> bool:
    """Is it about to do more than it may? Only a tool call is: an answer is never cut off."""
    message = event.get("message") if event.get("type") == "assistant" else None
    content = message.get("content") if isinstance(message, dict) else None
    if not any(isinstance(b, dict) and b.get("type") == "tool_use" for b in (content if isinstance(content, list) else [])):
        return False
    n = conn.execute("SELECT COUNT(*) FROM steps WHERE chat_id = ? AND turn = ?", (chat_id, turn)).fetchone()[0]
    return n >= (LAST_STEPS if _kind(conn, chat_id, turn) == LAST else STEPS)


def hurry(eng: "Engine", chat_id: str, turn: int) -> None:
    """Its time is up: stop it, and ask for the verdict once."""
    with eng._tx() as tx:
        _, _, checker = eng._whose(tx.conn, chat_id)
        kind = _kind(tx.conn, chat_id, turn)
        # No database write before `halt`: the runner holds its own lock while it writes.
        if not checker or kind not in (CHECK, LAST) or not eng.app.runner.halt(chat_id, turn):
            return
        tx.conn.execute("UPDATE messages SET kind = ? WHERE chat_id = ? AND role = 'user' AND turn = ?",
                        (CUT if kind == CHECK else LATE, chat_id, turn))
        if kind == CHECK:
            eng._say(tx, chat_id, prompts.TIME_UP, kind=LAST)


def tick(eng: "Engine", now: float) -> None:
    for chat_id, (turn, began) in list(eng.checks_since.items()):
        if eng.app.runner.running_turn(chat_id) != turn:
            eng.checks_since.pop(chat_id, None)
            continue
        with eng.app.conn() as conn:
            limit = LAST_SECONDS if _kind(conn, chat_id, turn) == LAST else SECONDS
        if now - began >= limit:
            hurry(eng, chat_id, turn)


# --- its verdict -----------------------------------------------------------------------------

def counts(conn, chat_id: str, turn: int) -> bool:
    """Is this turn of a checker's still wanted, or the user's own question to it?"""
    return _kind(conn, chat_id, turn) not in (CUT, DROPPED)


def ended(eng: "Engine", tx, m, turn: int, reply: Optional[str], error: str) -> None:
    kind = _kind(tx.conn, m["checker_chat"], turn)
    if kind not in (CHECK, LAST, LATE) or m["status"] != "checking":
        return   # the user wrote to the checker: an answer, not a check. Or nobody waits for it now
    if reply is None:
        state, more = "unclear", ""
        line = "It ran out of time" if kind == LATE else f"The check did not run: {error or 'it was stopped'}"
    else:
        state, line, more = prompts.verdict(reply)
    said = "\n\n".join(x for x in (line, more) if x)
    store.update(tx.conn, "party_members", m["id"], check_state=state, check_note=line)
    if state != "unclear":   # what it has seen, the next check need not show again
        newest = tx.conn.execute("SELECT MAX(id) FROM steps WHERE chat_id = ?", (m["chat_id"],)).fetchone()[0]
        store.update(tx.conn, "party_members", m["id"], checked_step=newest or m["checked_step"])
    what = f"\"{m['title']}\" (thread {m['thread_id']})"
    if state == "flag":
        memory.issue(tx.conn, m["party_id"], m, "flag", f"{m['name']}'s checker flagged \"{m['title']}\": {line}")
    store.post(tx.conn, m["party_id"], f"{m['name']}'s checker", "checker", "flag" if state == "flag" else "check",
               body=said, thread=m["thread_id"])
    if state == "flag" and m["rounds"] < ROUNDS:
        store.update(tx.conn, "party_members", m["id"], rounds=m["rounds"] + 1)
        eng._event(tx, m["party_id"], f"{m['name']}'s checker flagged {what}, which you have the report of: {said}\n"
                                      f"It went back to {m['name']}, who fixes it or says why it is right, and reports again. "
                                      "Do not build on what was flagged until then.")
        return eng._tell(tx, store.get_member(tx.conn, m["id"]),
                         f"Your checker flagged your work:\n\n{said}\n\nFix it if it is right. If it is wrong, say why "
                         "with evidence. Then end your turn with your full report again.")
    if state == "ok" and m["roster_id"]:
        roster.task_done(tx.conn, m["roster_id"])
    store.update(tx.conn, "party_members", m["id"], status="done")
    merge = f"\nmerge_agent \"{m['name']}\" brings its branch in" if m["branch"] else ""
    text = {"ok": f"{m['name']}'s checker passed {what}: {line}" + (f"{merge}." if merge else ""),
            "flag": f"{m['name']}'s checker STILL FLAGS {what} after {m['rounds']} tries: {said}\nJudge it yourself. If it is right, "
                    "message_agent sends it back." + (f"{merge} if you overrule the flag (`overrule` true)." if merge else ""),
            "unclear": f"{m['name']}'s work on {what} was NOT CHECKED. {line}" + (f"{merge}, if you are satisfied with it." if merge else "")}[state]
    # Good news that changes nothing does not wake the coordinator, unless nothing else would.
    others = any(x["status"] in store.ACTIVE for x in store.members(tx.conn, m["party_id"]) if x["id"] != m["id"])
    eng._event(tx, m["party_id"], text, quiet=state == "ok" and not m["branch"] and others)
    tx.fill.add(m["party_id"])


def recover(eng: "Engine", tx, m) -> None:
    """After a restart: one new check for whoever waits for one, and none for the others."""
    drop(tx, m["checker_chat"])
    if m["status"] == "checking":
        tx.after.append((start, eng, m["id"]))
