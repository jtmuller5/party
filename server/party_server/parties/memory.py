"""WHAT THE COORDINATOR REMEMBERS (2026-12-24): notes about how the user's agents (roster.py)
work, alone, with each other and in general, kept between parties.

THE LOOP
  1. The engine writes down what goes wrong as it happens (`issue`): a flag by a checker, a
     failure, a merge that did not go in, an agent stopped, the user stepping in.
  2. The coordinator writes a note with `remember`, when it learns something, and at the
     latest when it finishes: the first `finish` after an issue lists those it has not gone
     through and asks what they teach (`review`).
  3. The next party's coordinator has the notes on its team in its prompt (`known`), with each
     agent's record, and corrects those that prove wrong.

A note about several agents is shown only to a party that has all of them. The user reads,
edits and deletes notes in the app.
"""
from __future__ import annotations

import json
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..state import Party, party
from . import roster, store

NOTE_MAX = 400
ABOUT_MAX = 4
# Notes on the same agents. At the limit one has to be replaced, so they stay worth reading.
SAME_MAX = 6
GENERAL_MAX = 12
SHOWN_ISSUES = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS party_memories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    about      TEXT NOT NULL DEFAULT '[]',     -- JSON: roster ids, sorted; none is a note on working in general
    text       TEXT NOT NULL,
    party_id   TEXT NOT NULL DEFAULT '',       -- where it was learnt; '' for one the user wrote
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS party_issues (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    party_id   TEXT NOT NULL,
    roster_id  TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL,                  -- flag | failed | merge | stopped | user
    text       TEXT NOT NULL,
    reviewed   INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS party_issues_party ON party_issues(party_id, reviewed);
"""


# --- 1. what went wrong -----------------------------------------------------------------

def issue(conn, party_id: str, m, kind: str, text: str) -> None:
    conn.execute("INSERT INTO party_issues (party_id, roster_id, kind, text, created_at) VALUES (?, ?, ?, ?, ?)",
                 (party_id, (m["roster_id"] if m else "") or "", kind, store.one_line(text, 300), time.time()))


def review(conn, party_id: str) -> str:
    """What the coordinator has not gone through yet, once; '' when there is nothing."""
    rows = conn.execute("SELECT * FROM party_issues WHERE party_id = ? AND reviewed = 0 ORDER BY id", (party_id,)).fetchall()
    conn.execute("UPDATE party_issues SET reviewed = 1 WHERE party_id = ?", (party_id,))
    if not rows:
        return ""
    lines = [f"- {r['text']}" for r in rows[-SHOWN_ISSUES:]]
    if len(rows) > SHOWN_ISSUES:
        lines.insert(0, f"- ({len(rows) - SHOWN_ISSUES} earlier ones left out)")
    return "\n".join(lines)


# --- 2. and 3. the notes ----------------------------------------------------------------

def _about(r) -> list[str]:
    return json.loads(r["about"])


def known(conn, team) -> list:
    """The notes for a party with [team]: general ones, and those whose agents are all in it."""
    here = {m["roster_id"] for m in team if m["roster_id"]}
    return [r for r in conn.execute("SELECT * FROM party_memories ORDER BY id").fetchall() if here.issuperset(_about(r))]


def lines(rows, names: dict[str, str]) -> str:
    return "\n".join(f"- [{r['id']}] {' + '.join(names.get(a, '?') for a in _about(r)) or 'In general'}: {r['text']}" for r in rows)


def flags(conn, roster_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM party_issues WHERE roster_id = ? AND kind = 'flag'", (roster_id,)).fetchone()[0]


def clean(text: str) -> str:
    text = " ".join((text or "").split())
    if not text or len(text) > NOTE_MAX:
        raise ValueError(f"note: 1 to {NOTE_MAX} characters, this has {len(text)}")
    return text


def full(conn, about: list[str]) -> list:
    """The notes on exactly these agents, if there is no room for another; else none."""
    same = [r for r in conn.execute("SELECT * FROM party_memories ORDER BY id").fetchall() if _about(r) == sorted(about)]
    return same if len(same) >= (SAME_MAX if about else GENERAL_MAX) else []


def add(conn, about: list[str], text: str, party_id: str = "") -> int:
    now = time.time()
    return conn.execute("INSERT INTO party_memories (about, text, party_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                        (json.dumps(sorted(about)), text, party_id, now, now)).lastrowid


def replace(conn, note_id: int, about: list[str], text: str, party_id: str) -> None:
    conn.execute("UPDATE party_memories SET about = ?, text = ?, party_id = ?, updated_at = ? WHERE id = ?",
                 (json.dumps(sorted(about)), text, party_id, time.time(), note_id))


def drop(conn, note_id: int) -> None:
    conn.execute("DELETE FROM party_memories WHERE id = ?", (note_id,))


def forget_agent(conn, roster_id: str) -> None:
    """With an agent that retires go the notes about it."""
    for r in conn.execute("SELECT * FROM party_memories").fetchall():
        if roster_id in _about(r):
            drop(conn, r["id"])


# --- The API ----------------------------------------------------------------------------

router = APIRouter()


class NoteIn(BaseModel):
    text: str
    about: list[str] = []   # roster ids


class NotePatch(BaseModel):
    text: str


def _row(conn, r) -> dict:
    where = conn.execute("SELECT p.title, j.name FROM parties p LEFT JOIN projects j ON j.id = p.project_id WHERE p.id = ?",
                         (r["party_id"],)).fetchone()
    return {"id": r["id"], "about": _about(r), "text": r["text"], "party_id": r["party_id"], "party_title": where["title"] if where else "",
            "project_name": (where["name"] or "") if where else "", "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _one(conn, note_id: int):
    r = conn.execute("SELECT * FROM party_memories WHERE id = ?", (note_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such note")
    return r


def _clean(text: str) -> str:
    try:
        return clean(text)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/party-memories")
def list_notes(agent: Optional[str] = None, app: Party = Depends(party)):
    with app.conn() as conn:
        rows = conn.execute("SELECT * FROM party_memories ORDER BY updated_at DESC, id DESC").fetchall()
        return [_row(conn, r) for r in rows if not agent or agent in _about(r)]


@router.post("/party-memories")
def add_note(body: NoteIn, app: Party = Depends(party)):
    with app.conn() as conn:
        about = [r["id"] for r in roster.picked(conn, body.about)]
        if len(about) > ABOUT_MAX:
            raise HTTPException(400, f"about: at most {ABOUT_MAX} agents")
        text = _clean(body.text)
        if full(conn, about):
            raise HTTPException(409, "There are enough notes here already. Change or delete one first.")
        note_id = add(conn, about, text)
        conn.commit()
        return _row(conn, _one(conn, note_id))


@router.patch("/party-memories/{note_id}")
def change_note(note_id: int, body: NotePatch, app: Party = Depends(party)):
    with app.conn() as conn:
        r = _one(conn, note_id)
        replace(conn, note_id, _about(r), _clean(body.text), r["party_id"])
        conn.commit()
        return _row(conn, _one(conn, note_id))


@router.delete("/party-memories/{note_id}", status_code=204)
def delete_note(note_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        _one(conn, note_id)
        drop(conn, note_id)
        conn.commit()
