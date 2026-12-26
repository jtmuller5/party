"""Small, persistent watch records for one party chat.

The runner gives us each stream event. This module remembers tool fingerprints and
activity, and says when a turn needs attention. It does not stop a process itself.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from .. import steps as stepmod
from . import store

REPEAT_AT = 5
SILENCE_AFTER = 45 * 60
RECENT_MAX = 32
CONTEXT = re.compile(r"input length|context (?:limit|window)|prompt (?:is )?too (?:large|long)", re.I)


def _hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _error(event: dict) -> dict:
    if event.get("type") != "system" or event.get("subtype") != "api_error":
        return {}
    return event.get("error") or {}


def terminal_error(event: dict) -> str:
    """A plain reason when retrying this request cannot help, else an empty string."""
    error = _error(event)
    if not error:
        return ""
    message = str(error.get("formatted") or error.get("message") or "model request failed")
    if CONTEXT.search(message):
        return ("The model's context is too full: the input and max_tokens exceed the context limit. "
                "Start a fresh session or reduce the context.")
    try:
        attempt, maximum = int(event.get("retryAttempt") or 0), int(event.get("maxRetries") or 0)
    except (TypeError, ValueError):
        return ""
    if maximum and attempt >= maximum:
        return f"The model request failed after {attempt} retries: {stepmod.one_line(message, 300)}"
    return ""


def _row(conn, chat_id: str):
    row = conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone()
    if row:
        return dict(row)
    now = time.time()
    conn.execute("INSERT INTO party_watch (chat_id, turn, last_activity) VALUES (?, 0, ?)", (chat_id, now))
    return dict(conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone())


def _save(conn, chat_id: str, w: dict) -> None:
    conn.execute("UPDATE party_watch SET turn = ?, pending = ?, recent = ?, repeat_told = ?, "
                 "repeat_signature = ?, last_activity = ?, silence_told = ? WHERE chat_id = ?",
                 (w["turn"], json.dumps(w["pending"]), json.dumps(w["recent"]), w["repeat_told"],
                  w["repeat_signature"], w["last_activity"], w["silence_told"], chat_id))


def touch(conn, chat_id: str, now: float | None = None) -> None:
    """A message from the coordinator or a restart closes a silence incident."""
    if not chat_id:
        return
    now = time.time() if now is None else now
    _row(conn, chat_id)
    conn.execute("UPDATE party_watch SET last_activity = ?, silence_told = 0 WHERE chat_id = ?", (now, chat_id))


def finish(conn, chat_id: str) -> None:
    """A normally ended turn starts with a clean repetition history next time."""
    if not chat_id:
        return
    _row(conn, chat_id)
    conn.execute("UPDATE party_watch SET recent = '[]', pending = '{}', repeat_told = 0, repeat_signature = '' "
                 "WHERE chat_id = ?", (chat_id,))


def _repeat(w: dict, entry: dict) -> dict | None:
    sig = entry["sig"]
    if sig != w["repeat_signature"]:
        w["repeat_told"], w["repeat_signature"] = 0, ""
    w["recent"].append(entry)
    w["recent"] = w["recent"][-RECENT_MAX:]
    if len(w["recent"]) < REPEAT_AT or any(x["sig"] != sig for x in w["recent"][-REPEAT_AT:]):
        return None
    second = bool(w["repeat_told"] and w["repeat_signature"] == sig)
    w["recent"], w["pending"] = [], {}
    if second:
        return {"kind": "stuck", "summary": entry["summary"], "sig": sig}
    w["repeat_told"], w["repeat_signature"] = 1, sig
    return {"kind": "interrupt", "summary": entry["summary"], "sig": sig}


def observe(conn, chat_id: str, event: dict, turn: int, now: float | None = None) -> dict | None:
    """Remember one event. Return an interrupt or stuck action for five identical results."""
    now = time.time() if now is None else now
    w = _row(conn, chat_id)
    if w["turn"] != turn:
        w.update(turn=turn, recent=[], pending={})
    if not _error(event):
        w["last_activity"] = now
        w["silence_told"] = 0
    pending = json.loads(w["pending"] or "{}")
    recent = json.loads(w["recent"] or "[]")
    w["pending"], w["recent"] = pending, recent
    action = None
    if event.get("type") == "assistant":
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name = block.get("name") or "tool"
            tool_id = str(block.get("id") or "")
            inp = block.get("input") or {}
            pending[tool_id] = {"name": name, "input": _hash(inp), "summary": stepmod.headline(name, inp)}
    elif event.get("type") == "user":
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tool_id = str(block.get("tool_use_id") or "")
            call = pending.pop(tool_id, None)
            if not call:
                continue
            result = _hash({"content": block.get("content"), "is_error": bool(block.get("is_error"))})
            entry = {"sig": _hash([call["name"], call["input"], result]),
                     "name": call["name"], "summary": call["summary"]}
            action = _repeat(w, entry)
            if action:
                break
    _save(conn, chat_id, w)
    return action


def last_steps(conn, chat_id: str, limit: int = 5) -> str:
    rows = conn.execute("SELECT kind, name, summary FROM steps WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
                        (chat_id, limit)).fetchall()
    if not rows:
        return "No steps were recorded."
    return "\n".join(f"- [{r['kind']}{' ' + r['name'] if r['name'] else ''}] {store.one_line(r['summary'], 240)}"
                     for r in reversed(rows))
