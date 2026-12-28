"""What the agents want from the user, in one place.

A question put to the user is a thread like any other, but the user should never have to go
through the forum to find it. So every open one, of every party, is in one list with short
answers to tap, and the phone is told: at once, and again while nobody answers.
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, HTTPException

from ..state import Party, party
from . import store

router = APIRouter()

OPTIONS_MAX, OPTION_CHARS = 4, 60
ASK = ("remind", "once", "off")
# Told again this long after it was asked, by day alone.
REMIND = (2 * 3600.0, 10 * 3600.0, 34 * 3600.0)
DAY = range(9, 21)
# The coordinator looks again at one this old, whenever it is woken, but not more often than that.
OLD, AGAIN = 3600.0, 6 * 3600.0
CHECKING = 1800.0   # how long the app says that it is being looked at


def options(given) -> list[str]:
    """The answers an agent offers, as they fit on a button."""
    if not isinstance(given, list):
        return []
    out = [store.one_line(str(x), OPTION_CHARS) for x in given if str(x or "").strip()]
    return list(dict.fromkeys(out))[:OPTIONS_MAX]


def last_ask(conn) -> str:
    r = conn.execute("SELECT value FROM settings WHERE key = 'party_ask'").fetchone()
    return r["value"] if r and r["value"] in ASK else "remind"


def rows(conn, party_id: str = "") -> list[dict]:
    """The open questions of the parties that are going, the oldest first."""
    found = conn.execute(
        "SELECT q.*, p.title AS party_title, p.project_id, j.name AS project_name FROM party_posts q"
        " JOIN parties p ON p.id = q.party_id LEFT JOIN projects j ON j.id = p.project_id"
        f" WHERE p.status IN ('running', 'stalled') AND q.to_name = 'user' AND ? IN ('', q.party_id) AND {store.UNANSWERED}"
        " ORDER BY q.id", (party_id,)).fetchall()
    return [{"id": q["id"], "party_id": q["party_id"], "party_title": q["party_title"], "project_id": q["project_id"],
             "project_name": q["project_name"] or "", "author": q["author"], "role": q["role"], "title": q["title"],
             "body": q["body"], "options": json.loads(q["options"]), "images": json.loads(q["images"]),
             "blocking": bool(q["blocking"]), "created_at": q["created_at"], "checking": (q["check_asked"] or 0) > time.time() - CHECKING,
             "kept_at": q["kept_at"], "kept_note": q["kept_note"]} for q in found]


def keep(conn, thread_id: int, why: str) -> None:
    conn.execute("UPDATE party_posts SET kept_at = ?, kept_note = ?, check_asked = NULL WHERE id = ?",
                 (time.time(), store.one_line(why, 200), thread_id))


HOW = ("Compare it with what has happened since. If it no longer needs an answer, forum_close it. If what you need has changed, "
       "close it and ask again as it stands now. If it does, forum_keep it with the reason.")


def old_ones(conn, party_id: str) -> str:
    """What the coordinator is told, with whatever woke it, of questions that have waited a while."""
    now = time.time()
    old = [q for q in store.open_questions(conn, party_id, to_user=True) if max(q["created_at"], (q["kept_at"] or 0) + AGAIN - OLD) < now - OLD]
    if not old:
        return ""
    return ("\n\n(The user still has these questions open:\n"
            + "\n".join(f"- thread {q['id']} from {q['author']}, {(now - q['created_at']) / 3600:.0f}h ago: {q['title']}" for q in old)
            + f"\n{HOW})")


@router.post("/parties/{party_id}/threads/{thread_id}/check")
def check(party_id: str, thread_id: int, app: Party = Depends(party)):
    """The user wonders whether a question still matters: the coordinator looks."""
    with app.parties._tx() as tx:
        q = next((q for q in rows(tx.conn, party_id) if q["id"] == thread_id), None)
        if not q:
            raise HTTPException(404, "that question is not open any more")
        if not q["checking"]:
            tx.conn.execute("UPDATE party_posts SET check_asked = ? WHERE id = ?", (time.time(), thread_id))
            app.parties._event(tx, party_id, f"The user asks whether the question in thread {thread_id}, \"{q['title']}\", from {q['author']}, "
                                             f"still needs an answer. {HOW}")
            app.parties.heard(tx, party_id)
    with app.conn() as conn:
        return next((x for x in rows(conn, party_id) if x["id"] == thread_id), None)


def remind(eng, now: float, hour: int) -> None:
    """One line per party for the questions that hold work up and have waited long enough to be told again."""
    if hour not in DAY:
        return
    with eng._tx() as tx:
        due: dict[str, list] = {}
        for q in tx.conn.execute(
                "SELECT q.* FROM party_posts q JOIN parties p ON p.id = q.party_id WHERE p.ask = 'remind' AND q.blocking = 1"
                f" AND p.status IN ('running', 'stalled') AND q.to_name = 'user' AND {store.UNANSWERED} ORDER BY q.id").fetchall():
            passed = sum(now - q["created_at"] >= after for after in REMIND)
            if passed > q["reminded"]:
                tx.conn.execute("UPDATE party_posts SET reminded = ? WHERE id = ?", (passed, q["id"]))
                due.setdefault(q["party_id"], []).append(q)
        for party_id, waiting in due.items():
            eng._notify(tx, store.get_party(tx.conn, party_id),
                        "Still waiting for your answer" if len(waiting) == 1 else f"{len(waiting)} questions still wait for you",
                        "; ".join(q["title"] for q in waiting))


@router.get("/party-questions")
def list_questions(app: Party = Depends(party)):
    with app.conn() as conn:
        return rows(conn)
