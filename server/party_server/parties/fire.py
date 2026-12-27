"""FIRING THE COORDINATOR: a new one takes over, in a new chat and on another model if the user
likes. The agents work on; what the old one had not read goes to the new one, and its key
no longer opens anything, so a tool call it still makes is refused.

A party that was stuck goes on. One that had ended stays ended: the new coordinator is there
for when it goes on. The old chat stays (`parties.former`) until the party is deleted, read only.
"""
from __future__ import annotations

import json
import secrets
import time
from typing import TYPE_CHECKING, Optional

from .. import uploads
from . import memory, store
from .store import COORDINATOR

if TYPE_CHECKING:
    from .engine import Engine

UNREAD_MAX = 20000

TAKE_OVER = """You are the new Coordinator of this party. The user fired the one before you{why}, and you take over in the middle. You know nothing of what it knew, except your notes and what the forum has.

{team}

HOW TO TAKE OVER
- Read first: forum_list, then the plan, the reports and the open questions. Then look at the work itself.
- Judge the plan with fresh eyes. Keep what is good, do not have finished work done again, and change what does not serve the goal{fix}.
- The agents at work carry on, and their results come to you. message_agent or stop_agent if one is on the wrong thing.
- Then post your plan in the forum, tell the user with update_user where the party stands and what you change, and hand out what can be handed out."""


def _team(conn, party_id: str) -> str:
    team = store.members(conn, party_id)
    if not team:
        return "THE TEAM: nobody has been given a task yet."
    lines = []
    for m in team:
        line = f"- {m['name']} ({m['role']}): {m['status']}"
        if m["title"]:
            line += f", \"{m['title']}\", thread {m['thread_id']}"
        if m["branch"] and not m["merged_at"]:
            line += f", branch {m['branch']} is not merged"
        lines.append(line)
    return "THE TEAM\n" + "\n".join(lines)


def _unread(app, conn, chat_id: str) -> str:
    """What the old one was told and had not answered: the user's words, and agents' results."""
    rows = conn.execute("SELECT text, kind, attachments FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1 ORDER BY id", (chat_id,)).fetchall()
    text = "\n\n---\n\n".join(("The user wrote to the Coordinator directly:\n" if not r["kind"] else "") + r["text"] + uploads.prompt_note(app, conn, json.loads(r["attachments"] or "[]"))
                                for r in rows)
    if len(text) > UNREAD_MAX:
        text = "(The beginning is left out.)\n" + text[-UNREAD_MAX:]
    return f"\n\nIT HAD NOT FINISHED WITH THIS (it may have acted on part of it: check before you do)\n{text}" if text else ""


def fire(eng: "Engine", tx, p, model: Optional[str], words: str) -> None:
    models = json.loads(p["models"])
    if model is not None:
        models.update(eng.check_models(tx.conn, {"coordinator": model}))
        eng._keep_models(tx.conn, models, json.loads(p["pools"]))
    else:   # the same one again: is it still there, and large enough?
        eng.check_models(tx.conn, {"coordinator": models.get("coordinator", "")})
    old = p["coordinator_chat"]
    text = TAKE_OVER.format(why=f" and says: {words}" if words else "", team=_team(tx.conn, p["id"]),
                            fix=", above all what the user was unhappy with" if words else "") + _unread(eng.app, tx.conn, old)
    eng._silence(tx, old)
    chat = eng._new_chat(tx, p["project_id"], f"{COORDINATOR} · {store.one_line(p['title'], 60)}", models["coordinator"], None)
    store.update(tx.conn, "parties", p["id"], coordinator_chat=chat, models=json.dumps(models), agent_key=secrets.token_urlsafe(24),
                 former=json.dumps(json.loads(p["former"]) + [old]), model_note="", nudges=0, spare_told=0)
    memory.issue(tx.conn, p["id"], None, "user", "The user fired the coordinator before you" + (f": {words}" if words else ""))
    if p["status"] == "stalled":
        store.update(tx.conn, "parties", p["id"], status="running", note="", ended_at=None,
                     turn_limit=max(p["turn_limit"], p["turns"] + store.MORE_TURNS))
        tx.fill.add(p["id"])
    going = p["status"] in ("running", "stalled")
    store.add_update(tx.conn, p["id"], "You fired the coordinator, and a new one is taking over" if going else "You fired the coordinator, and a new one is ready",
                     ("The new one is reading up on what was done and will post its own plan. The agents carry on meanwhile." if going else
                      "It starts when the party goes on: resume it, add a question, or write to the coordinator.")
                     + (f"\n\nYou said: {words}" if words else ""), kind="fire")
    # Before what else is waiting to be told.
    waiting = tx.conn.execute("SELECT text, created_at, quiet FROM party_events WHERE party_id = ? ORDER BY id", (p["id"],)).fetchall()
    tx.conn.execute("DELETE FROM party_events WHERE party_id = ?", (p["id"],))
    tx.conn.executemany("INSERT INTO party_events (party_id, text, created_at, quiet) VALUES (?, ?, ?, ?)",
                        [(p["id"], text, time.time(), 0)] + [(p["id"], *e) for e in waiting])
    eng._wake(tx, p["id"])


def is_former(conn, chat_id: str) -> bool:
    return any(chat_id in json.loads(r["former"]) for r in conn.execute("SELECT former FROM parties WHERE former LIKE ?", (f'%"{chat_id}"%',)))
