"""SQLite: the schema and its migrations. Stdlib `sqlite3`, one connection per call.

Migrations are idempotent: every table is CREATE IF NOT EXISTS, and each later column is
added in `COLUMNS` with an ALTER that is skipped when the column is already there. A
migration that must rewrite rows runs once, keyed in `meta`.

SECRET VALUES NEVER COME HERE. A secret card's values live in memory only (agents.py).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    path        TEXT NOT NULL,
    machine     TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'other',
    color       TEXT NOT NULL DEFAULT '',
    pinned      INTEGER NOT NULL DEFAULT 0,
    archived    INTEGER NOT NULL DEFAULT 0,
    look        TEXT,                          -- JSON, only what the user changed
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- Models the user added: a server that speaks the Anthropic Messages API, or (with no
-- base_url) a name for `claude --model`. See models.py.
CREATE TABLE IF NOT EXISTS models (
    id          TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    base_url    TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL,                 -- as the server (or claude --model) knows it
    api_key     TEXT NOT NULL DEFAULT '',      -- never returned by the API
    context     INTEGER,                       -- tokens; NULL leaves Claude Code's default
    max_output  INTEGER,
    created_at  REAL NOT NULL
);

-- Pictures and files sent with a chat message (uploads.py). The bytes are on disk.
CREATE TABLE IF NOT EXISTS uploads (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT,                          -- NULL until a message names it
    name        TEXT NOT NULL,
    mime        TEXT NOT NULL,
    size        INTEGER NOT NULL,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chats (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    session_id  TEXT,                          -- the Claude Code session, once it has one
    model       TEXT NOT NULL DEFAULT '',
    archived    INTEGER NOT NULL DEFAULT 0,
    last_text   TEXT NOT NULL DEFAULT '',
    error       TEXT NOT NULL DEFAULT '',
    worker_pid  INTEGER,                       -- the running claude, for orphan cleanup
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chats_project ON chats(project_id);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     TEXT NOT NULL,
    role        TEXT NOT NULL,                 -- user | assistant
    text        TEXT NOT NULL,
    pending     INTEGER NOT NULL DEFAULT 0,    -- a user message not yet answered: the queue
    turn        INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id, id);
CREATE INDEX IF NOT EXISTS messages_pending ON messages(pending) WHERE pending = 1;

CREATE TABLE IF NOT EXISTS steps (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     TEXT NOT NULL,
    turn        INTEGER NOT NULL,
    kind        TEXT NOT NULL,                 -- tool | thinking | text | error
    name        TEXT NOT NULL DEFAULT '',
    summary     TEXT NOT NULL DEFAULT '',
    tool_id     TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS steps_chat ON steps(chat_id, turn);

CREATE TABLE IF NOT EXISTS agents (
    session_id  TEXT PRIMARY KEY,
    machine     TEXT NOT NULL DEFAULT '',
    cwd         TEXT NOT NULL DEFAULT '',
    branch      TEXT NOT NULL DEFAULT '',
    title       TEXT NOT NULL DEFAULT '',      -- set by the session (party-ask title)
    name        TEXT NOT NULL DEFAULT '',      -- Claude Code's own name for it
    name_source TEXT NOT NULL DEFAULT '',      -- user | ai | derived
    entrypoint  TEXT NOT NULL DEFAULT '',      -- cli, sdk-cli (a `claude -p` run), ...
    attended    INTEGER NOT NULL DEFAULT 0,    -- linked to Remote Control
    bridge      TEXT NOT NULL DEFAULT '',      -- its Remote Control id, session_...
    status      TEXT NOT NULL DEFAULT 'idle',  -- working | idle | needs_you | ended
    status_text TEXT NOT NULL DEFAULT '',
    links       TEXT NOT NULL DEFAULT '[]',
    started_at  REAL NOT NULL,
    seen_at     REAL NOT NULL,
    ended_at    REAL
);

CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    kind        TEXT NOT NULL,                 -- ask | secret
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '{}',    -- a secret's: names and note, never values
    reply       TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'open',  -- open | done | dismissed
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    done_at     REAL
);
CREATE INDEX IF NOT EXISTS cards_session ON cards(session_id, status);

-- A todo handed to an agent (todos.py): the Party chat doing it and how it went. The todo
-- itself lives on the todos server; this is only Party's side of it.
CREATE TABLE IF NOT EXISTS todo_agents (
    todo_id     TEXT PRIMARY KEY,
    chat_id     TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'working',   -- working | done | needs_you | failed
    summary     TEXT NOT NULL DEFAULT '',
    started_at  REAL NOT NULL,
    ended_at    REAL
);

CREATE TABLE IF NOT EXISTS roots (
    id          TEXT PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    depth       INTEGER NOT NULL DEFAULT 1,
    mode        TEXT NOT NULL DEFAULT 'git',   -- git | any
    exclude     TEXT NOT NULL DEFAULT '[]',    -- JSON list of globs
    created_at  REAL NOT NULL,
    last_scan   REAL,
    found       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS dismissed_suggestions (
    path        TEXT PRIMARY KEY,
    created_at  REAL NOT NULL
);
"""

# Columns added after the first release: (table, column definition). Append only.
COLUMNS: list[tuple[str, str]] = [
    # 2026-12-24: several models allowed for a role, and which of them an agent was given (parties/pools.py).
    ("parties", "pools TEXT NOT NULL DEFAULT '{}'"),
    ("party_members", "model TEXT"),
    # 2026-12-24: crashing a party (parties/crash.py): its critics, what they said, and who begins again with a new session.
    ("parties", "crash TEXT NOT NULL DEFAULT ''"),
    ("parties", "review TEXT NOT NULL DEFAULT ''"),
    ("party_members", "critic INTEGER NOT NULL DEFAULT 0"),
    ("party_members", "fresh INTEGER NOT NULL DEFAULT 0"),
    # 2026-12-24: when a party tells the user's phone: steps | end.
    ("parties", "notify TEXT NOT NULL DEFAULT 'steps'"),
    # 2026-12-24: what an agent of a party runs on while its own model is off, in words.
    ("parties", "model_note TEXT NOT NULL DEFAULT ''"),
    ("party_members", "model_note TEXT NOT NULL DEFAULT ''"),
    # 2026-12-24: the name the coordinator gave it, for one the user has kept as their own since.
    ("party_members", "was TEXT NOT NULL DEFAULT ''"),
    # 2026-12-24: questions for the user (parties/questions.py): remind | once | off, the
    # answers on offer, when it was closed unanswered, and how often the phone was told again.
    ("parties", "ask TEXT NOT NULL DEFAULT 'remind'"),
    ("party_posts", "options TEXT NOT NULL DEFAULT '[]'"),
    ("party_posts", "closed_at REAL"),
    ("party_posts", "reminded INTEGER NOT NULL DEFAULT 0"),
    # ... and whether an old one still matters: when the user asked, and what the coordinator said.
    ("party_posts", "check_asked REAL"),
    ("party_posts", "kept_at REAL"),
    ("party_posts", "kept_note TEXT NOT NULL DEFAULT ''"),
    # 2026-12-25: pictures in the feed (parties/pictures.py).
    ("party_posts", "images TEXT NOT NULL DEFAULT '[]'"),
    ("party_posts", "blocking INTEGER NOT NULL DEFAULT 1"),   # 2026-12-26: waits.py, and which questions hold work up
    ("party_members", "wake_at REAL"),
    ("party_members", "wake_pid INTEGER"),
    ("party_members", "wake_born TEXT NOT NULL DEFAULT ''"),
    ("party_members", "wake_for TEXT NOT NULL DEFAULT ''"),
    ("parties", "spare_told INTEGER NOT NULL DEFAULT 0"),
    # 2026-12-24: what the coordinator is told without being woken for it (parties/).
    ("party_events", "quiet INTEGER NOT NULL DEFAULT 0"),
    # 2026-12-24: the user's own agent this one is (parties/roster.py), '' for one the coordinator made.
    ("party_members", "roster_id TEXT NOT NULL DEFAULT ''"),
    # 2026-12-02: projects found under a watched folder (roots.py) carry `root:<id>`.
    ("projects", "source TEXT NOT NULL DEFAULT 'manual'"),
    # 2026-12-02: a secret card belongs to the project its session works in.
    ("cards", "project_id TEXT"),
    # 2026-12-02: levels (xp.py). A project's experience, and a session's open turn.
    ("projects", "xp INTEGER NOT NULL DEFAULT 0"),
    ("agents", "turn_started REAL"),
    # 2026-12-03: a project shows its own app icon (icons.py). '' takes the best found.
    ("projects", "icon_path TEXT NOT NULL DEFAULT ''"),
    # 2026-12-03: what was sent with a message (uploads.py), and how hard a chat thinks.
    ("messages", "attachments TEXT NOT NULL DEFAULT '[]'"),
    ("chats", "effort TEXT NOT NULL DEFAULT ''"),
    # 2026-12-03: a chat opened in the Claude app (handoff.py): its tmux session, its link,
    # when it opened and how many transcript lines there were then.
    ("chats", "claude_tmux TEXT"),
    ("chats", "claude_url TEXT"),
    ("chats", "claude_opened_at REAL"),
    ("chats", "claude_mark INTEGER"),
    # 2026-12-04: a failed turn the user has not opened the chat since (the red dot).
    ("chats", "error_unseen INTEGER NOT NULL DEFAULT 0"),
    # 2026-12-05: which CLI made the chat's session (claude, codex, agy): a session id only
    # resumes in the CLI that made it.
    ("chats", "harness TEXT NOT NULL DEFAULT ''"),
    # 2026-12-04: a reply that asked questions (ask_mcp.py), and the answers given.
    ("messages", "questions TEXT NOT NULL DEFAULT ''"),
    ("messages", "answers TEXT NOT NULL DEFAULT ''"),
    # 2026-12-06: loops moved in from Loopland (loops/, docs/loops.md). The engine reads
    # projects, chats and messages with Loopland's columns, so they are added here rather
    # than rewritten there. `archived_at` mirrors `archived`; `machine_id` is always
    # 'local' (a Party server runs its loops on its own machine).
    ("projects", "machine_id TEXT NOT NULL DEFAULT 'local'"),
    ("projects", "goal TEXT NOT NULL DEFAULT ''"),
    ("projects", "repo TEXT NOT NULL DEFAULT ''"),
    ("projects", "icon TEXT NOT NULL DEFAULT ''"),
    ("projects", "links TEXT NOT NULL DEFAULT '[]'"),
    ("projects", "branch TEXT NOT NULL DEFAULT ''"),
    ("projects", "uses_inbox INTEGER NOT NULL DEFAULT 1"),
    ("projects", "loop_mcp TEXT NOT NULL DEFAULT ''"),
    ("projects", "memory_max TEXT NOT NULL DEFAULT ''"),
    ("projects", "archived_at REAL"),
    # A chat is a loop's run when `loop_id` is set: `source` is 'loop' or 'job' then, and
    # the rest describe the run (loops/loops.py explains each).
    ("chats", "source TEXT NOT NULL DEFAULT 'user'"),
    ("chats", "machine_id TEXT"),
    ("chats", "workdir TEXT"),
    ("chats", "busy INTEGER NOT NULL DEFAULT 0"),
    ("chats", "thinking TEXT NOT NULL DEFAULT 'low'"),
    ("chats", "loop_id TEXT"),
    ("chats", "job_id TEXT"),
    ("chats", "run_no INTEGER"),
    ("chats", "run_prompts TEXT"),
    ("chats", "round_no INTEGER"),
    ("chats", "peak_bytes INTEGER"),
    ("chats", "mem_cap TEXT NOT NULL DEFAULT ''"),
    ("chats", "head_before TEXT NOT NULL DEFAULT ''"),
    ("chats", "shipped INTEGER"),
    ("chats", "loop_session INTEGER NOT NULL DEFAULT 0"),
    ("chats", "tick_run INTEGER"),
    ("chats", "archived_at REAL"),
    ("chats", "context_tokens INTEGER"),
    ("chats", "context_window INTEGER"),
    ("chats", "loop_session_ended INTEGER NOT NULL DEFAULT 0"),
    ("chats", "last_model TEXT"),
    ("chats", "woken INTEGER"),
    ("chats", "session_harness TEXT"),
    ("chats", "mail_tainted INTEGER NOT NULL DEFAULT 0"),
    ("chats", "review INTEGER"),
    # A run's turns: `tick` is a persistent loop's run number, `kind` 'wrapup' its
    # session's last turn, `untrusted` a message carrying email text (a restricted turn).
    ("messages", "error INTEGER NOT NULL DEFAULT 0"),
    ("messages", "tick INTEGER"),
    ("messages", "kind TEXT"),
    ("messages", "untrusted INTEGER NOT NULL DEFAULT 0"),
    ("messages", "files TEXT"),
    ("messages", "caption TEXT"),
    ("messages", "image TEXT"),
    ("messages", "images TEXT"),
    # 2026-12-26: the chats of coordinators the user fired (parties/fire.py).
    ("parties", "former TEXT NOT NULL DEFAULT '[]'"),
    # 2026-12-30: how long a party may go on about one thing (parties/limits.py).
    ("parties", "ship_checks TEXT NOT NULL DEFAULT '{}'"),
    ("parties", "fresh_goal_at REAL"),
    ("party_members", "held_since REAL"),
    ("party_members", "held_told INTEGER NOT NULL DEFAULT 0"),
    # 2026-12-26: wording an agent proposes for its own prompt, until the user answers (parties/learn.py).
    ("party_roster", "prompt_new TEXT NOT NULL DEFAULT ''"),
    ("party_roster", "prompt_why TEXT NOT NULL DEFAULT ''"),
    # 2026-12-26: a specialty or a stack, to find an agent by.
    ("party_roster", "tags TEXT NOT NULL DEFAULT '[]'"),
    # 2026-12-26: what Party itself says in a party's feed (a crash, a new coordinator, another model).
    ("party_updates", "kind TEXT NOT NULL DEFAULT ''"),
    # 2026-12-26: the projects an agent is picked for by itself.
    ("party_roster", "pins TEXT NOT NULL DEFAULT '[]'"),
    ("party_roster", "voice TEXT NOT NULL DEFAULT ''"),
]


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(path: str) -> None:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        for table, column in COLUMNS:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            except sqlite3.OperationalError:
                pass  # already there
        conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema', '1')")
        from . import loops
        loops.init_schema(conn)
        from .parties import store as party_store
        conn.executescript(party_store.SCHEMA)
        from .parties import memory as party_memory
        conn.executescript(party_memory.SCHEMA)
        from .parties import overviews as party_overviews
        conn.executescript(party_overviews.SCHEMA)
        from .parties import voices as party_voices
        conn.executescript(party_voices.SCHEMA)
        from .parties import learn as party_learn
        conn.executescript(party_learn.SCHEMA)
        from .parties import changes as party_changes
        conn.executescript(party_changes.SCHEMA)
        party_store.migrate(conn)
        # 2026-12-02: questions moved to request files in each project
        # (requests_files.py). Ask cards still open then are dismissed, once.
        if not conn.execute("SELECT 1 FROM meta WHERE key = 'asks_to_requests'").fetchone():
            conn.execute("UPDATE cards SET status = 'dismissed', done_at = strftime('%s','now'),"
                         " updated_at = strftime('%s','now') WHERE kind = 'ask' AND status = 'open'")
            conn.execute("INSERT INTO meta (key, value) VALUES ('asks_to_requests', '1')")
        conn.commit()
    finally:
        conn.close()
