"""A persistent loop's failures are counted per TICK, a fresh loop's per chat.

Run: .venv/bin/python3 test_fail_streak.py
"""
import sqlite3

from party_server.loops import loops


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE chats (id TEXT, loop_id TEXT, source TEXT, created_at REAL, "
        " loop_session INTEGER, updated_at REAL, review INTEGER);"
        "CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, "
        " content TEXT, created_at REAL, error INTEGER DEFAULT 0, tick INTEGER, "
        " kind TEXT);")
    return conn


def _msg(conn, chat, role, at, error=0, tick=None):
    conn.execute("INSERT INTO messages (chat_id, role, content, created_at, error, tick) "
                 "VALUES (?,?,?,?,?,?)", (chat, role, "x", at, error, tick))


def main():
    conn = _conn()
    # FRESH: a chat per run. ok, fail, fail -- newest last.
    for i, err in enumerate((0, 1, 1)):
        conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session) VALUES (?,?,?,?,0)", ("f%d" % i, "fresh", "loop", i))
        _msg(conn, "f%d" % i, "user", i)
        _msg(conn, "f%d" % i, "assistant", i + .5, err)
    assert loops._fail_streak(conn, "fresh") == 2
    # A chat with no reply at all breaks the streak rather than extending it.
    conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session) VALUES ('f9','fresh','loop',9,0)")
    assert loops._fail_streak(conn, "fresh") == 0

    # PERSISTENT: one chat, a tick per run. It was counted as ONE run, so three failed
    # ticks never reached FAIL_STREAK.
    conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session) VALUES ('s','sess','loop',0,1)")
    _msg(conn, "s", "user", 1, tick=1)
    _msg(conn, "s", "assistant", 2, 0)
    for t in (2, 3, 4):
        _msg(conn, "s", "user", t * 10, tick=t)
        _msg(conn, "s", "assistant", t * 10 + 1, 1)
    assert loops._fail_streak(conn, "sess") == 3, loops._fail_streak(conn, "sess")
    assert loops._run_errors(conn, "sess") == [1, 1, 1, 0]

    # The user talking to the session between ticks is not a run: their turn's reply is ok,
    # the tick before it still failed.
    _msg(conn, "s", "user", 50)
    _msg(conn, "s", "assistant", 51, 0)
    assert loops._fail_streak(conn, "sess") == 3
    # A tick in flight (no reply yet) reads as a break, the same as an abandoned chat.
    _msg(conn, "s", "user", 60, tick=5)
    assert loops._run_errors(conn, "sess")[0] is None
    assert loops._fail_streak(conn, "sess") == 0
    # ...and a good tick ends the streak for real.
    _msg(conn, "s", "assistant", 61, 0)
    assert loops._fail_streak(conn, "sess") == 0

    # An ended session and its successor are one loop: the streak crosses the chats.
    conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session) VALUES ('a','two','loop',0,1)")
    conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session) VALUES ('b','two','loop',100,1)")
    _msg(conn, "a", "user", 1, tick=1); _msg(conn, "a", "assistant", 2, 1)
    _msg(conn, "b", "user", 101, tick=2); _msg(conn, "b", "assistant", 102, 1)
    assert loops._fail_streak(conn, "two") == 2

    # QUICK RUNS are counted the same way. A session chat is days old, so timing the
    # chat made every tick look long and a constant session never backed off.
    conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session, "
                 "updated_at) VALUES ('q','quiet','loop',0,1,900000)")
    _msg(conn, "q", "user", 1000, tick=1); _msg(conn, "q", "assistant", 1600, 0)
    for t in (2, 3):
        _msg(conn, "q", "user", t * 1000, tick=t)
        _msg(conn, "q", "assistant", t * 1000 + 10, 0)
    assert loops._quiet_streak(conn, "quiet") == 2, loops._quiet_streak(conn, "quiet")
    assert loops._quiet_delay(2) == 15 * 60
    # The user's own long turn in between is not a run and does not reset it.
    _msg(conn, "q", "user", 3500); _msg(conn, "q", "assistant", 3900, 0)
    assert loops._quiet_streak(conn, "quiet") == 2
    # A tick in flight, and a failed one, both break it.
    _msg(conn, "q", "user", 4000, tick=4)
    assert loops._quiet_streak(conn, "quiet") == 0
    _msg(conn, "q", "assistant", 4005, 1)
    assert loops._quiet_streak(conn, "quiet") == 0
    # Fresh runs are still timed on the chat.
    for i, secs in enumerate((600, 20, 30)):
        conn.execute("INSERT INTO chats (id, loop_id, source, created_at, loop_session, "
                     "updated_at) VALUES (?,?,?,?,0,?)",
                     ("k%d" % i, "fq", "loop", i * 1000, i * 1000 + secs))
        _msg(conn, "k%d" % i, "assistant", i * 1000 + secs, 0)
    assert loops._quiet_streak(conn, "fq") == 2
    print("ok test_fail_streak")


if __name__ == "__main__":
    main()
