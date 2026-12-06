#!/usr/bin/env python3
"""pace_block: a fresh loop is timed per chat, a persistent session per tick.

A session chat lives for many ticks, so its lifespan is not a run (a job-search loop's was
told 24.4 hours for ticks of 7-28 minutes until 2026-10-27).
"""

import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from party_server.loops import loops  # noqa: E402


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE chats (id TEXT PRIMARY KEY, loop_id TEXT, source TEXT,
            created_at REAL, updated_at REAL, busy INTEGER DEFAULT 0,
            loop_session INTEGER DEFAULT 0);
        CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT,
            role TEXT, created_at REAL, error INTEGER DEFAULT 0, tick INTEGER);
    """)
    return c


LOOP = {"id": "L", "model": "claude"}


class Pace(unittest.TestCase):
    def test_session_is_timed_per_tick(self):
        c = _conn()
        day = 86400.0
        c.execute("INSERT INTO chats VALUES ('s', 'L', 'loop', 0, ?, 0, 1)", (day,))
        for i in range(4):
            t = i * 6 * 3600.0
            c.execute("INSERT INTO messages (chat_id, role, created_at, tick) "
                      "VALUES ('s', 'user', ?, ?)", (t, i + 1))
            c.execute("INSERT INTO messages (chat_id, role, created_at) "
                      "VALUES ('s', 'assistant', ?)", (t + 600,))
        # The user's own message in the session (no tick) is not a run.
        c.execute("INSERT INTO messages (chat_id, role, created_at) "
                  "VALUES ('s', 'user', 50000)")
        c.execute("INSERT INTO messages (chat_id, role, created_at) "
                  "VALUES ('s', 'assistant', 80000)")
        out = loops.pace_block(c, LOOP, "s")
        self.assertIn("last 4 runs took a median of 10 minutes", out)
        self.assertNotIn("hours", out.split("cap")[0])

    def test_fresh_loop_is_timed_per_chat(self):
        c = _conn()
        for i, m in enumerate((1, 3, 5)):
            c.execute("INSERT INTO chats VALUES (?, 'L', 'loop', ?, ?, 0, 0)",
                      ("c%d" % i, i * 1000.0, i * 1000.0 + m * 60))
        out = loops.pace_block(c, LOOP)
        self.assertIn("last 3 runs took a median of 3 minutes, the longest 5 minutes", out)

    def test_one_minute_is_singular(self):
        self.assertEqual(loops._mins(1.2), "1 minute")


if __name__ == "__main__":
    unittest.main()
