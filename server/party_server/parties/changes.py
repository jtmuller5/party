"""WHICH MODEL RAN WHAT, AND WHEN IT CHANGED (2026-12-26): one row for the first turn of each
chat of a party, and one for every turn that runs on another model than the turn before it.
Written as a turn starts (`Engine.stand_in`), so it holds what really ran, not what was set.

The coordinator's changes are also told in the party's feed.
"""
from __future__ import annotations

import json
import time

from .. import models as party_models
from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS party_model_changes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    party_id   TEXT NOT NULL,
    chat_id    TEXT NOT NULL,
    member_id  TEXT NOT NULL DEFAULT '',     -- '' for the coordinator
    roster_id  TEXT NOT NULL DEFAULT '',     -- when it is one of the user's own agents
    who        TEXT NOT NULL,
    role       TEXT NOT NULL,                -- coordinator | engineer | researcher | verifier | checker
    reason     TEXT NOT NULL,                -- start | fired | picked | off | back
    from_model TEXT NOT NULL DEFAULT '',
    to_model   TEXT NOT NULL,
    from_name  TEXT NOT NULL DEFAULT '',     -- as they were called then: a model can be removed
    to_name    TEXT NOT NULL,
    own_model  TEXT NOT NULL,                -- what it is set to; another than to_model while that is off
    why        TEXT NOT NULL DEFAULT '',     -- why it is off
    party_turn INTEGER NOT NULL DEFAULT 0,   -- how many turns the party had had
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS party_model_changes_chat ON party_model_changes(chat_id, id);
CREATE INDEX IF NOT EXISTS party_model_changes_party ON party_model_changes(party_id, id);
"""


def record(tx, p, m, checker: bool, chat, own: str, use: str, why: str, gateway: str) -> None:
    """This chat's next turn is set to run on [own], and runs on [use]."""
    conn = tx.conn
    last = conn.execute("SELECT * FROM party_model_changes WHERE chat_id = ? ORDER BY id DESC LIMIT 1", (chat["id"],)).fetchone()
    was = last["to_model"] if last else chat["last_model"]
    if was == use:
        return
    former = json.loads(p["former"]) if not m else []
    if was is None and former:
        reason = "fired"
        r = conn.execute("SELECT last_model FROM chats WHERE id = ?", (former[-1],)).fetchone()
        was = r["last_model"] if r else None
    else:
        reason = ("start" if was is None else "off" if use != own else
                  "back" if last and last["to_model"] != last["own_model"] == use else "picked")
    name = lambda x: party_models.label(conn, x, gateway) or "the usual model"   # noqa: E731
    a, b = name(was) if was is not None else "", name(use)
    who = store.COORDINATOR if not m else f"{m['name']}'s checker" if checker else m["name"]
    conn.execute("INSERT INTO party_model_changes (party_id, chat_id, member_id, roster_id, who, role, reason, from_model, to_model, from_name, to_name,"
                 " own_model, why, party_turn, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (p["id"], chat["id"], m["id"] if m else "", (m["roster_id"] or "") if m else "", who,
                  "checker" if checker else m["role"] if m else "coordinator", reason, was or "", use, a, b, own, why if use != own else "", p["turns"], time.time()))
    if m:
        return
    if use != own:
        store.add_update(conn, p["id"], f"The coordinator runs on {b} for now", f"{name(own)} is off ({why.rstrip('.')}). It goes back to it by itself.", kind="model")
    elif reason == "back":
        store.add_update(conn, p["id"], f"The coordinator is back on {b}", f"It ran on {a} while {b} was off.", kind="model")
    elif reason == "picked":
        store.add_update(conn, p["id"], f"The coordinator runs on {b} now", f"It ran on {a} until now. It keeps what it knows.", kind="model")


def rows(conn, party_id: str) -> list[dict]:
    """The newest first. `turns` is how many it answered on that model before the next change."""
    out, until = [], {}
    for r in conn.execute("SELECT * FROM party_model_changes WHERE party_id = ? ORDER BY id DESC", (party_id,)).fetchall():
        turns = conn.execute("SELECT COUNT(*) FROM messages WHERE chat_id = ? AND role = 'assistant' AND created_at >= ? AND created_at < ?",
                             (r["chat_id"], r["created_at"], until.get(r["chat_id"], float("inf")))).fetchone()[0]
        until[r["chat_id"]] = r["created_at"]
        out.append({k: r[k] for k in ("id", "who", "role", "member_id", "roster_id", "reason", "from_model", "to_model", "from_name", "to_name",
                                      "own_model", "why", "party_turn", "created_at")} | {"turns": turns})
    return out
