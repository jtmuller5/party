"""A party's tables and rows (see `__init__.py` for what a party is).

`party_posts` is the forum: a row with no `parent_id` is a thread, one with it is a
comment on that thread. Comments have no comments (`post` refuses), so a thread is one
layer deep and reads top to bottom on a phone.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from typing import Optional

from .. import xp
from . import pools

# The brake on a party that runs wild: it stops after so many turns of all its agents.
TURNS = 1000
MORE_TURNS = 300   # what Resume gives one that reached its limit, and each addition to the goal
TURNS_LEFT = 50    # the user hears of the limit this many turns before it

SCHEMA = """
CREATE TABLE IF NOT EXISTS parties (
    id               TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL,
    title            TEXT NOT NULL,
    goal             TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'running',  -- running | stalled | done | stopped
    note             TEXT NOT NULL DEFAULT '',         -- why it stalled or stopped
    summary          TEXT NOT NULL DEFAULT '',         -- the coordinator's, when it finished
    models           TEXT NOT NULL DEFAULT '{}',       -- JSON: coordinator, engineer, researcher, verifier, checker
    max_agents       INTEGER NOT NULL DEFAULT 4,       -- working at once
    coordinator_chat TEXT NOT NULL DEFAULT '',
    former           TEXT NOT NULL DEFAULT '[]',       -- JSON: the chats of coordinators the user fired (fire.py)
    agent_key        TEXT NOT NULL,                    -- the coordinator's, for its tools
    seen_post        INTEGER NOT NULL DEFAULT 0,       -- the last post the coordinator was told of
    turns            INTEGER NOT NULL DEFAULT 0,
    turn_limit       INTEGER NOT NULL DEFAULT 1000,    -- TURNS and what it was given since
    nudges           INTEGER NOT NULL DEFAULT 0,
    notify           TEXT NOT NULL DEFAULT 'steps',    -- tells the phone of finished steps | only of the end (questions: `ask`)
    ask              TEXT NOT NULL DEFAULT 'remind',   -- tells the phone of questions: remind | once | off (questions.py)
    model_note       TEXT NOT NULL DEFAULT '',         -- the coordinator's, as party_members.model_note
    pools            TEXT NOT NULL DEFAULT '{}',       -- JSON: role -> the models allowed for it, where they are several (pools.py)
    crash            TEXT NOT NULL DEFAULT '',         -- JSON while critics go over the work (crash.py), '' otherwise
    review           TEXT NOT NULL DEFAULT '',         -- what they said, for every agent since
    spare_told       INTEGER NOT NULL DEFAULT 0,       -- the coordinator was asked to use its free places since it last heard news
    ship_checks      TEXT NOT NULL DEFAULT '{}',       -- JSON: what may ship -> how many checks decided on it (limits.py)
    fresh_goal_at    REAL,                             -- when the user last added to the goal, or started the party again
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL,
    ended_at         REAL
);
CREATE INDEX IF NOT EXISTS parties_project ON parties(project_id);

CREATE TABLE IF NOT EXISTS party_members (
    id           TEXT PRIMARY KEY,
    party_id     TEXT NOT NULL,
    role         TEXT NOT NULL,                -- engineer | researcher | verifier
    name         TEXT NOT NULL,                -- "Engineer 1"
    title        TEXT NOT NULL,
    task         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'queued',
    -- idle | queued | starting | working | checking | waiting | done | failed | stuck | stopped
    chat_id      TEXT NOT NULL DEFAULT '',
    checker_chat TEXT NOT NULL DEFAULT '',
    agent_key    TEXT NOT NULL,
    roster_id    TEXT NOT NULL DEFAULT '',     -- the user's own agent this one is, '' for one the coordinator made
    was          TEXT NOT NULL DEFAULT '',     -- its name before the user kept it (roster.keep)
    thread_id    INTEGER NOT NULL DEFAULT 0,   -- its task's thread in the forum
    workdir      TEXT NOT NULL DEFAULT '',     -- its own git worktree, or the project's folder
    branch       TEXT NOT NULL DEFAULT '',     -- '' when it works in the project's folder
    base         TEXT NOT NULL DEFAULT '',     -- the commit it started from
    report       TEXT NOT NULL DEFAULT '',
    check_state  TEXT NOT NULL DEFAULT '',     -- '' | ok | flag | unclear
    check_note   TEXT NOT NULL DEFAULT '',
    rounds       INTEGER NOT NULL DEFAULT 0,   -- times its checker sent it back on this task
    checked_step INTEGER NOT NULL DEFAULT 0,   -- the last step its checker has seen
    checked_at   REAL NOT NULL DEFAULT 0,      -- (not used since 2026-12-27)
    merged_at    REAL,
    model        TEXT,                         -- the one it was given of its role's pool; NULL follows the party's first
    critic       INTEGER NOT NULL DEFAULT 0,   -- made by a crash, to go over the others' work
    fresh        INTEGER NOT NULL DEFAULT 0,   -- its next task starts a new session
    model_note   TEXT NOT NULL DEFAULT '',     -- while its own model is off: what it runs on instead, in words
    seen_post    INTEGER NOT NULL DEFAULT 0,
    wake_at      REAL,                         -- it asked to be woken: then at the latest (waits.py)
    wake_pid     INTEGER,                      -- or when this process ends
    wake_born    TEXT NOT NULL DEFAULT '',     -- when that started: a number is given out again
    wake_for     TEXT NOT NULL DEFAULT '',     -- what it waits for, in words
    held_since   REAL,                         -- since when it waits for something others hold, over all its calls
    held_told    INTEGER NOT NULL DEFAULT 0,   -- the coordinator knows
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS party_members_party ON party_members(party_id);

CREATE TABLE IF NOT EXISTS party_posts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    party_id   TEXT NOT NULL,
    parent_id  INTEGER,                        -- the thread a comment is on; NULL for a thread
    author     TEXT NOT NULL,                  -- "Engineer 1", "Coordinator", "You"
    role       TEXT NOT NULL,                  -- engineer | researcher | verifier | coordinator | checker | user
    kind       TEXT NOT NULL,
    -- threads: task | question | discussion | progress | result; comments: comment | result | check | flag
    title      TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',
    to_name    TEXT NOT NULL DEFAULT '',       -- who a question is for: an agent's name, or 'user'
    options    TEXT NOT NULL DEFAULT '[]',     -- JSON: the answers a question for the user offers
    blocking   INTEGER NOT NULL DEFAULT 1,     -- 0: a question for the user that holds no work up
    closed_at  REAL,                           -- a question withdrawn without an answer
    reminded   INTEGER NOT NULL DEFAULT 0,     -- how many of questions.REMIND have passed
    check_asked REAL,                          -- the user asked whether it still needs an answer
    kept_at    REAL,                           -- the coordinator last said that it does
    kept_note  TEXT NOT NULL DEFAULT '',       -- and why
    images     TEXT NOT NULL DEFAULT '[]',     -- JSON: the pictures shown with it (pictures.py)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL                   -- a thread's last activity
);
CREATE INDEX IF NOT EXISTS party_posts_party ON party_posts(party_id, parent_id);
CREATE INDEX IF NOT EXISTS party_posts_thread ON party_posts(parent_id, kind);

-- The user's own agents (roster.py).
CREATE TABLE IF NOT EXISTS party_roster (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    role       TEXT NOT NULL,
    prompt     TEXT NOT NULL DEFAULT '',
    model      TEXT NOT NULL DEFAULT '',     -- '' follows the party's model for its role
    look       TEXT NOT NULL DEFAULT '',     -- JSON: its body, arms, head and face, '' for ones drawn from its id
    tags       TEXT NOT NULL DEFAULT '[]',   -- JSON: what the user finds it by, such as a specialty or a stack
    pins       TEXT NOT NULL DEFAULT '[]',   -- JSON: the projects whose parties it is picked for by itself
    voice      TEXT NOT NULL DEFAULT '',     -- how it sounds to the user in the app; no agent is told of it (voices.py)
    xp         INTEGER NOT NULL DEFAULT 0,
    tasks      INTEGER NOT NULL DEFAULT 0,   -- finished, and passed by its checker
    archived   INTEGER NOT NULL DEFAULT 0,
    prompt_new TEXT NOT NULL DEFAULT '',     -- wording it proposes for its prompt, until the user answers (learn.py)
    prompt_why TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- Sets of them to tick together (groups.py).
CREATE TABLE IF NOT EXISTS party_groups (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    agents     TEXT NOT NULL,                -- JSON: roster ids
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- Where the party stands, in the coordinator's words for the user: the top of the party's page.
CREATE TABLE IF NOT EXISTS party_updates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    party_id   TEXT NOT NULL,
    headline   TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    finished   INTEGER NOT NULL DEFAULT 0,     -- something the user waits for is done
    kind       TEXT NOT NULL DEFAULT '',       -- '' is the coordinator's word; crash, review, fire and model are Party's own
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS party_updates_party ON party_updates(party_id, id);

-- What the coordinator has not been told yet: delivered together in its next turn.
CREATE TABLE IF NOT EXISTS party_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    party_id   TEXT NOT NULL,
    text       TEXT NOT NULL,
    created_at REAL NOT NULL,
    quiet      INTEGER NOT NULL DEFAULT 0      -- waits for the coordinator's next turn, and starts none
);

-- Per-chat repetition and activity, kept across server restarts (parties/monitor.py).
CREATE TABLE IF NOT EXISTS party_watch (
    chat_id          TEXT PRIMARY KEY,
    turn             INTEGER NOT NULL DEFAULT 0,
    pending          TEXT NOT NULL DEFAULT '{}',
    recent           TEXT NOT NULL DEFAULT '{}',
    window           TEXT NOT NULL DEFAULT '[]',
    strike           TEXT NOT NULL DEFAULT '{}',
    change_key       TEXT NOT NULL DEFAULT '',
    last_activity    REAL NOT NULL DEFAULT 0,
    post_seen        REAL NOT NULL DEFAULT 0,
    silence_told     INTEGER NOT NULL DEFAULT 0,
    fresh            INTEGER NOT NULL DEFAULT 0,
    brief            TEXT NOT NULL DEFAULT ''
);
"""

# messages.kind of what the engine says to an agent. A message without one was typed by the user.
FROM_PARTY = "party"


AT_LIMIT = "Stopped after"   # how the note of a party begins that its turn limit stopped


def at_limit(p) -> bool:
    """Did the turn limit stop it, and not the user?"""
    return p["status"] == "stopped" and p["note"].startswith(AT_LIMIT)


def migrate(conn) -> None:
    # 2026-12-27: the limit was 300 turns until now.
    conn.execute("UPDATE parties SET turn_limit = ? WHERE turn_limit < ?", (TURNS, TURNS))
    # 2026-12-26: until now these were kept as if the coordinator had said them.
    for kind, start in (("crash", "You crashed the party, and critics"), ("fire", "You fired the coordinator, and a new one")):
        conn.execute("UPDATE party_updates SET kind = ? WHERE kind = '' AND headline LIKE ?", (kind, start + "%"))
    _kinds(conn)


def _kinds(conn) -> None:
    """2026-12-24: until now the engine's messages had no kind, and nobody typed in these chats."""
    if conn.execute("SELECT 1 FROM meta WHERE key = 'party_kinds'").fetchone():
        return
    conn.execute("UPDATE messages SET kind = ? WHERE role = 'user' AND kind IS NULL AND chat_id IN"
                 " (SELECT id FROM chats WHERE source = 'party')", (FROM_PARTY,))
    conn.execute("INSERT INTO meta (key, value) VALUES ('party_kinds', '1')")

ROLES = ("engineer", "researcher", "verifier")
MODEL_KEYS = ("coordinator",) + ROLES + ("checker",)
COORDINATOR, USER = "Coordinator", "You"
ACTIVE = ("queued", "starting", "working", "checking")
AT_WORK = ("starting", "working")   # these hold one of the party's places
TITLE_MAX, BODY_MAX, PREVIEW = 120, 20_000, 240


def new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(4)


def one_line(text: str, limit: int = TITLE_MAX) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def plain(name: str) -> str:
    """A name as it is compared: "engineer-1", "@Engineer 1" and "Engineer 1" are one."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def get_party(conn, party_id: str):
    return conn.execute("SELECT * FROM parties WHERE id = ?", (party_id,)).fetchone()


# With what only the roster knows of an agent that is one of the user's.
MEMBERS = ("SELECT m.*, COALESCE(r.look, '') AS look, COALESCE(r.xp, 0) AS xp, COALESCE(r.tasks, 0) AS passed, COALESCE(r.prompt, '') AS prompt, COALESCE(r.tags, '[]') AS tags, COALESCE(r.voice, '') AS voice,"
           " COALESCE(r.model, '') AS own_model, (SELECT c.model FROM chats c WHERE c.id = m.chat_id) AS chat_model,"
           " (SELECT c.last_model FROM chats c WHERE c.id = m.chat_id) AS last_model FROM party_members m LEFT JOIN party_roster r ON r.id = m.roster_id")


def get_member(conn, member_id: str):
    return conn.execute(f"{MEMBERS} WHERE m.id = ?", (member_id,)).fetchone()


def members(conn, party_id: str) -> list:
    return conn.execute(f"{MEMBERS} WHERE m.party_id = ? ORDER BY m.rowid", (party_id,)).fetchall()


def member_named(conn, party_id: str, name: str):
    """By its name, or by the one it had before the user kept it, which others may still use."""
    team = members(conn, party_id)
    return next((m for key in ("name", "was") for m in team if plain(name) and plain(m[key]) == plain(name)), None)


def update(conn, table: str, row_id: str, **sets) -> None:
    sets.setdefault("updated_at", time.time())
    conn.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), row_id))


def get_thread(conn, party_id: str, thread_id) -> Optional[object]:
    return conn.execute("SELECT * FROM party_posts WHERE id = ? AND party_id = ? AND parent_id IS NULL",
                        (thread_id, party_id)).fetchone()


def post(conn, party_id: str, author: str, role: str, kind: str, title: str = "", body: str = "",
         to: str = "", thread: Optional[int] = None) -> int:
    """A thread, or a comment on [thread]. A comment on a comment is a LookupError."""
    if thread is not None and not get_thread(conn, party_id, thread):
        raise LookupError(f"no thread {thread} in this party's forum (comments go on threads, not on other comments)")
    now = time.time()
    pid = conn.execute(
        "INSERT INTO party_posts (party_id, parent_id, author, role, kind, title, body, to_name, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (party_id, thread, author, role, kind, one_line(title), (body or "").strip()[:BODY_MAX], to, now, now)).lastrowid
    if thread is not None:
        conn.execute("UPDATE party_posts SET updated_at = ? WHERE id = ?", (now, thread))
    conn.execute("UPDATE parties SET updated_at = ? WHERE id = ?", (now, party_id))
    return pid


# A question nobody it was put to has answered. One for the user waits on the user alone.
UNANSWERED = ("q.kind = 'question' AND q.parent_id IS NULL AND q.closed_at IS NULL AND NOT EXISTS (SELECT 1 FROM party_posts a"
              " WHERE a.parent_id = q.id AND CASE WHEN q.to_name = 'user' THEN a.role = 'user' ELSE a.author != q.author END)")


def open_questions(conn, party_id: str, author: str = "", to_user: bool = False) -> list:
    sql, args = f"SELECT q.* FROM party_posts q WHERE q.party_id = ? AND {UNANSWERED}", [party_id]
    if author:
        sql += " AND q.author = ?"
        args.append(author)
    if to_user:
        sql += " AND q.to_name = 'user'"
    return conn.execute(sql + " ORDER BY q.id", args).fetchall()


def projects_waiting(conn) -> set:
    """The projects with a party that waits on the user: a question for them, or stalled."""
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT p.project_id FROM parties p WHERE p.status = 'stalled' OR (p.status = 'running' AND EXISTS"
        f" (SELECT 1 FROM party_posts q WHERE q.party_id = p.id AND q.to_name = 'user' AND {UNANSWERED}))")}


# --- the coordinator's updates ----------------------------------------------------------

def plain_line(text: str, limit: int = 140) -> str:
    """The first sentence of some Markdown, without its marks."""
    first = next((x for x in (text or "").splitlines() if x.strip(" #*->")), "")
    first = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", re.sub(r"[*`]|^[#>\s-]+", "", first)).strip()
    end = re.search(r"[.!?:](?=\s)", first)
    return one_line(first[:end.end()].rstrip(":") if end else first, limit)


def add_update(conn, party_id: str, headline: str, body: str, finished: bool = False, kind: str = "") -> None:
    now = time.time()
    conn.execute("INSERT INTO party_updates (party_id, headline, body, finished, kind, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (party_id, one_line(headline, 140), body[:BODY_MAX], int(finished), kind, now))
    conn.execute("UPDATE parties SET updated_at = ? WHERE id = ?", (now, party_id))


def updates(conn, p, limit: int = 30) -> list[dict]:
    """The newest first. A party from before there were any has what its coordinator said last."""
    rows = conn.execute("SELECT * FROM party_updates WHERE party_id = ? ORDER BY id DESC LIMIT ?", (p["id"], limit)).fetchall()
    if rows:
        return [{"id": r["id"], "headline": r["headline"], "body": r["body"], "finished": bool(r["finished"]), "kind": r["kind"], "created_at": r["created_at"]}
                for r in rows]
    said = conn.execute("SELECT text, created_at FROM messages WHERE chat_id = ? AND role = 'assistant' ORDER BY id DESC LIMIT 1",
                        (p["coordinator_chat"],)).fetchone()
    return [{"id": 0, "headline": plain_line(said["text"]), "body": said["text"], "finished": False, "kind": "", "created_at": said["created_at"]}] \
        if said and plain_line(said["text"]) else []


def doing(conn, m) -> str:
    """What a working agent last said it is at, in its own words."""
    if m["status"] != "working" or not m["chat_id"]:
        return ""
    r = conn.execute("SELECT summary FROM steps WHERE chat_id = ? AND kind = 'text' AND summary != '' AND created_at >= ?"
                     " ORDER BY id DESC LIMIT 1", (m["chat_id"], m["created_at"])).fetchone()
    return plain_line(r["summary"], 120) if r else ""


# --- What the API returns --------------------------------------------------------------

def _runs_on(note: str, last: Optional[str], own: Optional[str]) -> str:
    """The model it is really on: another than its own while that is off. '' is what chats use."""
    return last if note and last is not None else own or ""


def member_row(m, busy) -> dict:
    return {k: m[k] for k in ("id", "role", "name", "title", "task", "status", "chat_id", "checker_chat", "thread_id",
                              "branch", "check_state", "check_note", "created_at", "updated_at", "roster_id", "model_note")} | {
        "look": json.loads(m["look"] or "null"), "model": m["chat_model"] or "",
        "runs_on": _runs_on(m["model_note"], m["last_model"], m["chat_model"]),
        "waiting_for": m["wake_for"] if m["status"] == "waiting" and m["wake_at"] else "",
        "failure_reason": m["report"][:1000] if m["status"] in ("failed", "stuck") else "",
        "level": xp.level_of(m["xp"])["level"] if m["roster_id"] else 0,
        "merged": bool(m["merged_at"]), "busy": bool(m["chat_id"]) and busy(m["chat_id"])}


def _critics(team, p) -> Optional[dict]:
    """How far the critics are, while they go over a crashed party."""
    if not p["crash"]:
        return None
    now = [m for m in team if m["critic"] and m["created_at"] >= json.loads(p["crash"])["at"]]
    return {"of": len(now), "done": sum(m["status"] not in ACTIVE and m["status"] != "waiting" for m in now)}


def party_row(conn, p, busy) -> dict:
    team = members(conn, p["id"])
    project = conn.execute("SELECT name FROM projects WHERE id = ?", (p["project_id"],)).fetchone()
    lead = conn.execute("SELECT model, last_model FROM chats WHERE id = ?", (p["coordinator_chat"],)).fetchone()
    return {"id": p["id"], "project_id": p["project_id"], "project_name": project["name"] if project else "",
            "coordinator_runs_on": _runs_on(p["model_note"], lead["last_model"], lead["model"]) if lead else "",
            "title": p["title"], "goal": p["goal"], "status": p["status"], "note": p["note"], "summary": p["summary"],
            "models": json.loads(p["models"]), "pools": {r: pools.of(p, r) for r in ROLES}, "max_agents": p["max_agents"], "coordinator_chat": p["coordinator_chat"],
            "coordinator_busy": busy(p["coordinator_chat"]), "notify": p["notify"], "ask": p["ask"], "crashing": bool(p["crash"]), "critics": _critics(team, p), "model_note": p["model_note"],
            "headline": next((u["headline"] for u in updates(conn, p) if u["kind"] != "model"), ""), "turns": p["turns"],
            "created_at": p["created_at"], "updated_at": p["updated_at"], "ended_at": p["ended_at"],
            "agents": len(team), "agents_working": sum(m["status"] in ("starting", "working", "checking") for m in team),
            "flags": sum(m["check_state"] == "flag" for m in team),
            "threads": conn.execute("SELECT COUNT(*) FROM party_posts WHERE party_id = ? AND parent_id IS NULL",
                                    (p["id"],)).fetchone()[0],
            "questions": len(open_questions(conn, p["id"], to_user=True)) if p["status"] in ("running", "stalled") else 0}


def post_row(r) -> dict:
    return {"id": r["id"], "thread_id": r["parent_id"], "author": r["author"], "role": r["role"], "kind": r["kind"],
            "title": r["title"], "body": r["body"], "to": r["to_name"], "created_at": r["created_at"],
            "updated_at": r["updated_at"], "images": json.loads(r["images"])}


MERGED = "Merged into the project."   # says nothing of the work, so the feed's posts are not written from it


def speaker(conn, th, m) -> tuple[str, str]:
    """(name, role) of whose post a thread is in the feed: the agent that has it, or that did it
    before it moved on to its next task; else who opened it."""
    if m:
        return m["name"], m["role"]
    did = conn.execute("SELECT author, role FROM party_posts WHERE parent_id = ? AND kind = 'result' ORDER BY id DESC LIMIT 1",
                       (th["id"],)).fetchone() if th["kind"] == "task" else None
    return (did["author"], did["role"]) if did else (th["author"], th["role"])


def thread_rows(conn, party_id: str) -> list[dict]:
    """The forum's threads, the newest activity first, each with its last comment in short and
    the pictures last shown in it."""
    waiting = {q["id"] for q in open_questions(conn, party_id)}
    task_of = {m["thread_id"]: m for m in members(conn, party_id)}
    last = {r["parent_id"]: r for r in conn.execute(
        "SELECT * FROM party_posts WHERE id IN (SELECT MAX(id) FROM party_posts WHERE party_id = ?"
        " AND parent_id IS NOT NULL GROUP BY parent_id)", (party_id,))}
    count = {r["parent_id"]: r["n"] for r in conn.execute(
        "SELECT parent_id, COUNT(*) n FROM party_posts WHERE party_id = ? AND parent_id IS NOT NULL GROUP BY parent_id",
        (party_id,))}
    shown = {r["parent_id"]: json.loads(r["images"]) for r in conn.execute(
        "SELECT parent_id, images FROM party_posts WHERE party_id = ? AND parent_id IS NOT NULL AND images != '[]' ORDER BY id",
        (party_id,))}
    out = []
    for r in conn.execute("SELECT * FROM party_posts WHERE party_id = ? AND parent_id IS NULL"
                          " ORDER BY updated_at DESC, id DESC", (party_id,)):
        c, m = last.get(r["id"]), task_of.get(r["id"])
        by, role = speaker(conn, r, m)
        out.append({**post_row(r), "body": one_line(r["body"], PREVIEW), "comments": count.get(r["id"], 0),
                    "open": r["id"] in waiting, "images": shown.get(r["id"]) or json.loads(r["images"]),
                    "by": by, "by_role": role, "agent": m["name"] if m else "", "agent_status": m["status"] if m else "",
                    "check_state": m["check_state"] if m else "",
                    "last": {"author": c["author"], "role": c["role"], "kind": c["kind"],
                             "text": one_line(c["body"], PREVIEW)} if c else None})
    return out


def comments(conn, thread_id: int) -> list:
    return conn.execute("SELECT * FROM party_posts WHERE parent_id = ? ORDER BY id", (thread_id,)).fetchall()
