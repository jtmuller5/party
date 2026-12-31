"""Limits on how long a party goes on (2026-12-30). One ran for seven hours: a feature that was
better than what the user had was sent back three times, a new one was started five hours in,
and an agent waited eighty minutes for memory that was never going to be free.

- What may ship is checked at most twice. After that it ships or is dropped.
- After LATE nothing new is started without the user's yes: said with whatever wakes the coordinator.
- A wait for something others hold is told to the coordinator after HELD (waits.py keeps the time)."""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from . import store

if TYPE_CHECKING:
    from .engine import Engine

CHECKS = 2             # that decide whether one thing ships
LATE = 3 * 3600.0      # since the party began, or the user added to its goal or started it again
HELD = 15 * 60.0

DECIDE = ("If it is better than what the user has today, with no serious or privacy fault, it ships now and what is left goes in your "
          "summary; otherwise drop it or park it, and say so with update_user.")


def ships(tx, p, args, role: str) -> str:
    """Count a check that decides whether something ships. What the verifier is told besides its task."""
    from .engine import Refused
    said = args.get("ships")
    if said in (None, ""):
        return ""
    if not isinstance(said, str):
        raise Refused("ships: name what it is, in a few words")
    if role != "verifier":
        raise Refused("ships: only for a verifier's check. Leave it out")
    what = store.one_line(said, 60)
    done = json.loads(p["ship_checks"] or "{}")
    name = next((k for k in done if store.plain(k) == store.plain(what)), what)
    n = done.get(name, 0) + 1
    if n > CHECKS and args.get("user_wants_more") is not True:
        raise Refused(f"\"{name}\" has had its {CHECKS} checks, and there is no other round. {DECIDE} If only one serious fault stood "
                      "in the way and it is fixed, have that fix alone checked, without `ships`. `user_wants_more` is for when the user "
                      "asked for another round.")
    done[name] = n
    store.update(tx.conn, "parties", p["id"], ship_checks=json.dumps(done))
    return (f"\n\n(This check decides whether \"{name}\" ships. It is number {n}{f' of at most {CHECKS}' if n <= CHECKS else ''}. "
            "Begin your report with two answers: is it better than what the user has today, and has it a serious or privacy fault? "
            "Everything else you find is a list for later, not a reason to hold it back.)")


def late(p) -> str:
    """For the end of what wakes the coordinator, once the party has gone on for long."""
    ran = time.time() - (p["fresh_goal_at"] or p["created_at"])
    if ran < LATE:
        return ""
    return (f"\n\n(This party has been going for {int(ran // 3600)} hours. Finish what is under way; start nothing that is not in the plan "
            "already unless the user says yes to it. Ask with `blocking` false, and go on without it.)")


def held(eng: "Engine", now: float) -> None:
    """Tell the coordinator, once, of an agent that has long waited for what somebody else holds."""
    with eng._tx() as tx:
        for r in tx.conn.execute("SELECT m.id FROM party_members m JOIN parties p ON p.id = m.party_id WHERE m.status = 'waiting' AND m.held_told = 0"
                                 " AND m.wake_at IS NOT NULL AND m.held_since <= ? AND p.status = 'running' AND p.crash = ''", (now - HELD,)).fetchall():
            m = store.get_member(tx.conn, r["id"])
            store.update(tx.conn, "party_members", m["id"], held_told=1)
            eng._event(tx, m["party_id"], f"{m['name']} has waited {int((now - m['held_since']) // 60)} minutes for something that is in use: {m['wake_for']} "
                                          f"(\"{m['title']}\", thread {m['thread_id']}). Find out who holds it and whether it will ever be free. If one of your "
                                          "agents does, settle who goes first. Otherwise give it a way that does not need it, or other work, with "
                                          "message_agent, and tell the user with update_user when only they can free it.")
