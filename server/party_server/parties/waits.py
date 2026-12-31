"""Waiting without holding a place (2026-12-26). Until then agents slept in a command, up to
ten minutes at a time, beside a job that ran for hours: over a quarter of all their time, and
nobody else could have the place.

`wait_for` notes what an agent waits for; it ends its turn and is `waiting`, which leaves its
place to another. The ticker wakes it when the process ends or the time is up. The other half
is here too: telling the coordinator of places that stand empty."""
from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

from . import store

if TYPE_CHECKING:
    from .engine import Engine

LONGEST = 24 * 60      # minutes
FOR_JOB = 4 * 60       # a process with no limit given
SPARE_AFTER = 1200.0   # the coordinator is asked once its places stood empty this long
NONE = {"wake_at": None, "wake_pid": None, "wake_born": "", "wake_for": ""}
FREE = {"held_since": None, "held_told": 0}      # it waits for nothing that others hold


def born(pid: int) -> str:
    """When a process started, to tell it from a later one with its number; '' when it has ended."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            rest = f.read().rsplit(")", 1)[1].split()
        return "" if rest[0] in "ZX" else rest[19]
    except (OSError, IndexError):
        pass
    if os.path.isdir("/proc/self"):
        return ""
    try:   # no /proc (macOS): only whether there is one
        os.kill(pid, 0)
        return "alive"
    except ProcessLookupError:
        return ""
    except OSError:
        return "alive"


def ask(conn, m, what: str, pid, minutes, in_use=False) -> str:
    from .engine import Refused
    for name, v in (("pid", pid), ("minutes", minutes)):
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v != v):
            raise Refused(f"{name}: give a number")
    if minutes == 0:
        store.update(conn, "party_members", m["id"], **NONE, **FREE)
        return "You wait for nothing any more."
    if pid is None and minutes is None:
        raise Refused("say how long with `minutes`, or give the `pid` of the process you wait for")
    if minutes is not None and not 1 <= minutes <= LONGEST:
        raise Refused(f"minutes: from 1 to {LONGEST}")
    start = ""
    if pid is not None:
        pid = int(pid)
        start = born(pid) if pid > 1 else ""
        if not start:
            raise Refused(f"no process {pid} is running: it has ended already, so look at what it left and go on")
    store.update(conn, "party_members", m["id"], wake_at=time.time() + 60 * (minutes or FOR_JOB), wake_pid=pid, wake_born=start,
                 wake_for=store.one_line(what, 80), **({"held_since": m["held_since"] or time.time()} if in_use is True else FREE))
    from . import monitor
    monitor.reset(conn, m["chat_id"])
    return "Noted. End your turn now, with a line on where you are: you are woken then. Do not sleep or poll."


def pending(m, working: bool = False) -> bool:
    """Will the ticker wake this agent? With [working], also one whose turn is only now ending."""
    return bool(m["wake_at"]) and (working or m["status"] == "waiting")


def wake(eng: "Engine", now: float) -> None:
    with eng._tx() as tx:
        for r in tx.conn.execute("SELECT m.id FROM party_members m JOIN parties p ON p.id = m.party_id WHERE m.status = 'waiting'"
                                 " AND m.wake_at IS NOT NULL AND p.status IN ('running', 'stalled')").fetchall():
            m = store.get_member(tx.conn, r["id"])
            ended = m["wake_pid"] is not None and born(m["wake_pid"]) != m["wake_born"]
            if not ended and now < m["wake_at"]:
                continue
            store.update(tx.conn, "party_members", m["id"], **NONE)
            text = (f"The process you waited for ({m['wake_for']}) has ended. That does not say it went well: look at what it left. Then go on with your task."
                    if ended else f"The time you asked for is up ({m['wake_for']})."
                    + (" The process is still running: see whether it gets anywhere." if m["wake_pid"] is not None else "") + " Go on with your task.")
            eng._tell(tx, store.get_member(tx.conn, m["id"]), text)


# --- places that stand empty --------------------------------------------------------------

USE = ("Hand out now whatever can run without waiting for the others: the next step, a part of a big task that stands on its own, a check of "
       "finished work, a question somebody can already look into. Do not make up work, and add nothing the goal does not ask for: if nothing can run beside them, end your turn.")


def _at_work(team) -> list:
    return [m for m in team if m["status"] in ("queued", *store.AT_WORK)]


def places(p, team) -> str:
    """For the end of what wakes the coordinator."""
    busy = _at_work(team)
    free = p["max_agents"] - len(busy)
    if free <= 0:
        return ""
    return f"\n\n({len(busy)} of {p['max_agents']} places are taken{': ' + ', '.join(m['name'] for m in busy) if busy else ''}. {USE})"


def spare(eng: "Engine", now: float) -> None:
    """Half the places or more have stood empty for a while: ask the coordinator, once until
    something new wakes it."""
    with eng._tx() as tx:
        for p in tx.conn.execute("SELECT * FROM parties WHERE status = 'running' AND spare_told = 0 AND crash = ''").fetchall():
            team = store.members(tx.conn, p["id"])
            busy = _at_work(team)
            if len(busy) * 2 > p["max_agents"] or not (busy or any(pending(m) for m in team)) or eng._queued(tx.conn, p["coordinator_chat"]):
                continue
            last = tx.conn.execute("SELECT MAX(created_at) AS at FROM messages WHERE chat_id = ?", (p["coordinator_chat"],)).fetchone()["at"]
            if now - (last or now) < SPARE_AFTER:
                continue
            store.update(tx.conn, "parties", p["id"], spare_told=1)
            waiting = [f"{m['name']} waits for {m['wake_for']}" for m in team if pending(m)]
            eng._say(tx, p["coordinator_chat"], "Nothing new has happened, but places stand empty."
                     + (f" {'; '.join(waiting)}." if waiting else "") + places(p, team))
