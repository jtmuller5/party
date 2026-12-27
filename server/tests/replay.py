"""Run a Claude Code session log (a transcript .jsonl) through the watcher, on the log's own
clock, and say what it would have told. Reads only."""
import json
import sqlite3
from datetime import datetime

from party_server.config import REPEAT_AT, SILENCE_AFTER
from party_server.parties import monitor, store

POSTS = ("mcp__party__forum_post", "mcp__party__forum_comment")


def watch_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    start = store.SCHEMA.index("CREATE TABLE IF NOT EXISTS party_watch")
    conn.executescript(store.SCHEMA[start:store.SCHEMA.index(");", start) + 2])
    return conn


def _at(line: dict) -> float:
    return datetime.fromisoformat(str(line["timestamp"]).replace("Z", "+00:00")).timestamp()


def _prompt(line: dict) -> bool:
    content = (line.get("message") or {}).get("content")
    if line.get("type") != "user" or line.get("isMeta"):
        return False
    return isinstance(content, str) or (isinstance(content, list) and not any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content))


def replay(path, repeat_at: int = REPEAT_AT, silence_after: float = SILENCE_AFTER) -> dict:
    conn, chat = watch_db(), "replay"
    out = {"alarms": [], "silent": [], "steps": 0, "turns": 0}
    turn, last, told = 1, None, False

    def alarm(action, now, line_no):
        out["alarms"].append({**action, "line": line_no, "at": now, "turn": turn})
        # Party would end the turn here. To count everything in the log, go on watching.
        w = monitor._row(conn, chat)
        pending = json.loads(w["pending"] or "{}")
        pending.pop("acted", None)
        conn.execute("UPDATE party_watch SET pending = ?, repeat_told = 0 WHERE chat_id = ?",
                     (json.dumps(pending), chat))

    with open(path, encoding="utf-8", errors="replace") as f:
        for line_no, raw in enumerate(f, 1):
            try:
                line = json.loads(raw)
                now = _at(line)
            except (ValueError, KeyError, TypeError):
                continue
            if line.get("isSidechain") or line.get("type") not in ("assistant", "user", "system"):
                continue
            if _prompt(line):
                if last is not None:
                    action = monitor.observe(conn, chat, {"type": "result"}, turn, now=last, repeat_at=repeat_at)
                    if action:
                        alarm(action, last, line_no)
                    turn += 1
                    monitor.finish(conn, chat)
                monitor.touch(conn, chat, now=now)
                last, told = now, False
                continue
            if last is None:
                monitor.reset(conn, chat, now=now)
            elif now - last >= silence_after and not told:
                out["silent"].append({"line": line_no, "minutes": int((now - last) // 60), "turn": turn})
            # The tick: the window is looked at before the next thing happens.
            action = monitor._window_action(conn, chat, now, repeat_at, silence_after)
            if action:
                alarm(action, now, line_no)
            action = monitor.observe(conn, chat, line, turn, now=now, repeat_at=repeat_at)
            if action:
                alarm(action, now, line_no)
            content = (line.get("message") or {}).get("content")
            if line.get("type") == "assistant" and isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        out["steps"] += 1
                        if b.get("name") in POSTS:   # the tick sees the post and starts afresh
                            conn.execute("UPDATE party_watch SET last_change = ?, recent = '[]', window = '[]', "
                                         "repeat_told = 0 WHERE chat_id = ?", (now, chat))
            if line.get("subtype") != "api_error":
                last = now
    out["turns"] = turn
    return out
