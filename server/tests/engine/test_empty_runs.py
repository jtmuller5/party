"""The shipped-nothing nudge: who is told, and that it never orders a commit.

Run: .venv/bin/python3 test_empty_runs.py
"""
import sqlite3

from party_server.loops import loops


def _rows(*shipped):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE r (error INTEGER, shipped INTEGER)")
    conn.executemany("INSERT INTO r VALUES (0, ?)", [(n,) for n in shipped])
    return conn.execute("SELECT * FROM r").fetchall()


def main():
    # One empty run is not a pattern; a job has no repo; NULL breaks the streak.
    assert loops._empty_runs(_rows(0, 3), "p") == []
    assert loops._empty_runs(_rows(0, 0, 0), None) == []
    assert loops._empty_runs(_rows(0, None, 0), "p") == []

    text = "\n".join(loops._empty_runs(_rows(0, 0, 0, 1), "p"))
    assert "last 3 runs" in text, text
    # A watch loop is told it may ignore this, and nobody is told to commit to end it:
    # General's Cloud spend watch committed other people's files three times in 48h.
    assert "only watches or reports" in text
    assert "NEVER commit to end the streak" in text
    assert "only if no such todo is already waiting" in text

    # A listening loop reacts by definition: no nudge, and no amber tile.
    assert loops._empty_runs(_rows(0, 0, 0), "p", listener=True) == []

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE loops (id TEXT, hours INTEGER)")
    conn.execute("INSERT INTO loops VALUES ('a', -1), ('b', 24), ('c', 0)")
    assert loops._is_listener(conn, "a")
    assert not loops._is_listener(conn, "b") and not loops._is_listener(conn, "c")
    assert not loops._is_listener(conn, "missing")
    print("ok")


if __name__ == "__main__":
    main()
