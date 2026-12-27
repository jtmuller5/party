"""Persistent watch records for one party chat.

The runner gives us each stream event. This module remembers grouped tool steps,
activity, and when a turn needs attention. It does not stop a process itself.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from ..config import REPEAT_AT, SILENCE_AFTER
from .. import steps as stepmod
from . import store, workspace

RECENT_MAX = 128
WINDOW_MAX = 512
CONTEXT = re.compile(r"input length|context (?:limit|window)|context is too full|prompt (?:is )?too (?:large|long)", re.I)
CONTEXT_FULL = ("The model's context is too full: the input and max_tokens exceed the context limit. "
                "A retry in this session would fail again, so the next attempt starts a fresh session.")
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
BASH_CHANGE = re.compile(
    r"(?:^|[;&|(]\s*)(?:git\s+(?:-C\s+\S+\s+)?(?:commit|add|apply|checkout|switch|restore|merge|rebase|reset|clean|rm|mv|"
    r"revert|cherry-pick|stash\s+(?:push|pop|apply))|rm|mv|cp|mkdir|touch|chmod|chown|ln|tee|patch|"
    r"sed\s+(?:-\S+\s+)*-i)\b"
    # a redirect into a file, but not 2>&1, >/dev/null, -> or =>
    r"|(?<![-=<>])>{1,2}(?![>&=])(?!\s*/dev/null)", re.M)
ISO_TIME = re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?\b")
DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")
CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\b")


def _hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _normal(value) -> str:
    """Ignore clock readings, but keep meaningful changes such as poll counters."""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    else:
        text = str(value)
    text = ISO_TIME.sub("<TIME>", text)
    text = DATE.sub("<DATE>", text)
    return CLOCK.sub("<TIME>", text)


def _blocks(event: dict) -> list[dict]:
    """The content blocks of an event, or none for one that is not shaped as expected."""
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _retrying(event: dict) -> bool:
    """The CLI saying a request failed and it will try again (`api_error` in a transcript)."""
    return event.get("type") == "system" and event.get("subtype") in ("api_retry", "api_error")


def retries(event: dict) -> int:
    """Which try this retry notice is, or 0 for any other event."""
    if not _retrying(event):
        return 0
    n = event.get("attempt") or event.get("retryAttempt")
    return n if isinstance(n, int) else 0


def context_failure(text: str) -> bool:
    return bool(CONTEXT.search(text or ""))


def failure(result: dict | None, tries: int = 0) -> str:
    """Plain words for a turn the model request itself ended, else an empty string. Only the
    CLI's last word counts: a retry that is still to come may work."""
    if not result or not result.get("is_error"):
        return ""
    why, text = result.get("terminal_reason"), str(result.get("result") or "")
    if why == "prompt_too_long" or (why in (None, "api_error") and context_failure(text)):
        return CONTEXT_FULL
    if why == "api_error":
        after = f" after {tries} retries" if tries else ""
        return f"The model request failed{after}: {stepmod.one_line(text, 300)}"
    return ""


def _row(conn, chat_id: str):
    row = conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone()
    if row:
        return dict(row)
    now = time.time()
    conn.execute("INSERT INTO party_watch (chat_id, turn, last_activity, post_seen) VALUES (?, 0, ?, ?)",
                 (chat_id, now, now))
    return dict(conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone())


def _json(value) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def _save(conn, chat_id: str, w: dict) -> None:
    conn.execute("UPDATE party_watch SET turn = ?, pending = ?, recent = ?, window = ?, repeat_told = ?, "
                 "change_key = ?, last_activity = ?, last_change = ?, post_seen = ?, silence_told = ? "
                 "WHERE chat_id = ?",
                 (w["turn"], _json(w["pending"]), _json(w["recent"]), _json(w["window"]),
                  w["repeat_told"], w["change_key"], w["last_activity"],
                  w["last_change"], w["post_seen"], w["silence_told"], chat_id))


def touch(conn, chat_id: str, now: float | None = None) -> None:
    """A message from the coordinator or a restart closes a silence incident."""
    if not chat_id:
        return
    now = time.time() if now is None else now
    w = _row(conn, chat_id)
    if w["repeat_told"] >= 2:   # a new instruction to a stuck agent: it may be interrupted anew
        w.update(repeat_told=0, recent=[], window=[])
    w.update(last_activity=now, silence_told=0)
    _save(conn, chat_id, w)


def reset(conn, chat_id: str, now: float | None = None) -> None:
    """A deliberate wait, a new task or a new session starts with a clean count."""
    if not chat_id:
        return
    now = time.time() if now is None else now
    w = _row(conn, chat_id)
    w.update(pending={}, recent=[], window=[], repeat_told=0, last_activity=now, silence_told=0)
    _save(conn, chat_id, w)


def finish(conn, chat_id: str) -> None:
    """The next turn starts its own run of repeats; the window and the first notice stay."""
    if not chat_id:
        return
    w = _row(conn, chat_id)
    w.update(recent=[], pending={})
    _save(conn, chat_id, w)


def _changes(name: str, inp: dict) -> bool:
    if name in EDIT_TOOLS:
        return True
    if name != "Bash":
        return False
    return bool(BASH_CHANGE.search(QUOTED.sub("Q", str(inp.get("command") or ""))))


def _complete(step: dict, now: float) -> dict:
    calls = list(step["calls"].values())
    results = [step["results"][i] for i in step["calls"]]
    call_value = sorted((_normal(c["name"]), _normal(c["input"])) for c in calls)
    result_value = sorted((_normal(r["content"]), bool(r["is_error"])) for r in results)
    return {
        "sig": _hash([call_value, result_value]),
        "call": _hash(call_value),
        "result": _hash(result_value),
        "summary": calls[0]["summary"] if len(calls) == 1 else f"{len(calls)} tools: {calls[0]['summary']}",
        "at": now,
        # A call that failed changed nothing.
        "change": any(c["change"] and not step["results"][i]["is_error"] for i, c in step["calls"].items()),
    }


def _incident(w: dict, summary: str, window: bool) -> dict:
    """The first repetition interrupts; another with no progress since is `stuck`."""
    kind = "stuck" if w["repeat_told"] else "interrupt"
    w.update(repeat_told=2 if w["repeat_told"] else 1, recent=[], window=[])
    w["pending"]["acted"] = True   # what is still in the pipe from this turn does not count
    return {"kind": kind, "summary": summary, "window": window}


def _step(w: dict, entry: dict, repeat_at: int) -> dict | None:
    """Count one whole step (all the calls of one model message)."""
    if entry["change"] and entry["sig"] not in {e["sig"] for e in w["window"]}:
        # An edit or writing command not seen before is progress: start the count after it.
        w.update(recent=[], window=[], repeat_told=0)
    w["recent"] = (w["recent"] + [entry])[-RECENT_MAX:]
    w["window"] = (w["window"] + [entry])[-WINDOW_MAX:]
    if w["repeat_told"] == 1 and len({e["call"] for e in w["window"]}) > 3 * repeat_at:
        w["repeat_told"] = 0   # it has gone on to many other things since the interruption
    last = w["recent"][-repeat_at:]
    if len(last) == repeat_at and all(e["sig"] == entry["sig"] for e in last):
        return _incident(w, entry["summary"], False)
    return None


def _flush(w: dict, now: float, repeat_at: int, parent: str | None = None, keep: str = "") -> dict | None:
    """Count the steps whose message is over (another began, or the turn ended)."""
    steps = w["pending"]["steps"]
    for key, step in list(steps.items()):
        if key == keep or (parent is not None and step["parent"] != parent):
            continue
        if len(step["results"]) < len(step["calls"]):
            continue
        del steps[key]
        action = _step(w, _complete(step, now), repeat_at)
        if action:
            return action
    return None


def observe(conn, chat_id: str, event: dict, turn: int, now: float | None = None,
            repeat_at: int | None = None) -> dict | None:
    """Remember one event and return an interrupt or stuck action when warranted.

    The CLI streams parallel calls as separate events with one message id, so a step is
    counted when the next message begins."""
    now = time.time() if now is None else now
    repeat_at = repeat_at or REPEAT_AT
    w = _row(conn, chat_id)
    if w["turn"] != turn:
        w.update(turn=turn, recent="[]", pending="{}")
    if not _retrying(event):
        w["last_activity"] = now
        w["silence_told"] = 0
    w["pending"] = pending = json.loads(w["pending"] or "{}")
    pending.setdefault("steps", {})
    w["recent"], w["window"] = json.loads(w["recent"] or "[]"), json.loads(w["window"] or "[]")
    action, etype = None, event.get("type")
    if pending.get("acted"):
        pass
    elif etype == "assistant":
        message = event.get("message")
        message = message if isinstance(message, dict) else {}
        parent = str(event.get("parent_tool_use_id") or "")   # a subagent's calls are its own
        key = f"{parent}:{message.get('id') or event.get('uuid') or time.time_ns()}"
        action = _flush(w, now, repeat_at, parent=parent, keep=key)
        calls = [b for b in _blocks(event) if b.get("type") == "tool_use"]
        if calls and not action:
            step = pending["steps"].setdefault(key, {"parent": parent, "calls": {}, "results": {}})
            for b in calls:
                name, inp = b.get("name") or "tool", b.get("input")
                inp = inp if isinstance(inp, dict) else {}
                step["calls"][str(b.get("id") or "")] = {
                    "name": name, "input": inp, "summary": stepmod.one_line(stepmod.headline(name, inp), 200),
                    "change": _changes(name, inp)}
    elif etype == "user":
        for block in _blocks(event):
            if block.get("type") != "tool_result":
                continue
            tool_id = str(block.get("tool_use_id") or "")
            for step in pending["steps"].values():
                if tool_id in step["calls"]:
                    step["results"][tool_id] = {"content": block.get("content"), "is_error": bool(block.get("is_error"))}
    elif etype == "result":
        action = _flush(w, now, repeat_at)
    _save(conn, chat_id, w)
    return action


def last_steps(conn, chat_id: str, limit: int = 5) -> str:
    rows = conn.execute("SELECT kind, name, summary FROM steps WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
                        (chat_id, limit)).fetchall()
    if not rows:
        return "No steps were recorded."
    return "\n".join(f"- [{r['kind']}{' ' + r['name'] if r['name'] else ''}] {store.one_line(r['summary'], 240)}"
                     for r in reversed(rows))


def refresh_activity(conn, m, now: float, change_key: str = "") -> None:
    """Count a new commit, edit, or post as progress before deciding silence."""
    w = _row(conn, m["chat_id"])
    posted = conn.execute("SELECT MAX(created_at) AS at FROM party_posts WHERE party_id = ? AND author = ?",
                          (m["party_id"], m["name"])).fetchone()["at"] or 0
    new_post = posted > w["post_seen"]
    if new_post:
        w["post_seen"] = posted
    changed = bool(change_key and w["change_key"] and change_key != w["change_key"])
    if change_key:
        w["change_key"] = change_key
    if changed or new_post:
        w["last_change"] = now
        w["recent"], w["window"] = [], []
        w["repeat_told"] = 0
    latest = max(w["last_activity"], now if changed or new_post else 0)
    if latest != w["last_activity"]:
        w["last_activity"] = latest
        w["silence_told"] = 0
    _save(conn, m["chat_id"], w)


def _silent(conn, chat_id: str, fallback: float, now: float, silence_after: float) -> bool:
    w = _row(conn, chat_id)
    return bool(not w["silence_told"] and now - (w["last_activity"] or fallback) >= silence_after)


def _mark_told(conn, chat_id: str) -> None:
    conn.execute("UPDATE party_watch SET silence_told = 1 WHERE chat_id = ?", (chat_id,))


def _window_action(conn, chat_id: str, now: float, repeat_at: int, silence_after: float) -> dict | None:
    """A loop that is not exact: the whole window holds mostly the same few calls with the
    same answers, and nothing was changed, committed or posted."""
    w = _row(conn, chat_id)
    start = now - silence_after
    history = json.loads(w["window"] or "[]")
    entries = [e for e in history if e["at"] >= start]
    if len(entries) < repeat_at or w["last_change"] > start:
        return None
    # It has to have gone on that long: a few quick repeats after a quiet hour are not it.
    if len(history) < WINDOW_MAX and (history[0]["at"] > start or entries[-1]["at"] - entries[0]["at"] < silence_after / 2):
        return None
    distinct = len({e["call"] for e in entries})
    repeated = len(entries) - len({(e["call"], e["result"]) for e in entries})
    # At least 60% of steps repeat an earlier answer, and no more than a quarter of the
    # calls are distinct (two for a short window).
    if repeated * 5 < len(entries) * 3 or distinct > max(2, len(entries) // 4):
        return None
    w["pending"] = json.loads(w["pending"] or "{}")
    action = _incident(w, entries[-1]["summary"], True)
    _save(conn, chat_id, w)
    return action


def _minutes(seconds: float) -> str:
    value = int(seconds // 60)
    return f"{value} minute" + ("" if value == 1 else "s")


def tick(eng, now: float) -> None:
    """Notice silence and catch low-diversity loops without interrupting quiet work."""
    changes = {}
    with eng.app.conn() as conn:
        rows = conn.execute("SELECT id, workdir FROM party_members WHERE status = 'working' AND role = 'engineer'").fetchall()
        for r in rows:
            if r["workdir"]:
                changes[r["id"]] = workspace.activity(r["workdir"])
    repeat_at, silence_after = eng.app.config.repeat_at, eng.app.config.silence_after
    # Asked before the transaction: the runner writes to the database under its own lock.
    busy = set(eng.app.runner.busy_chats())
    with eng._tx() as tx:
        for p in tx.conn.execute("SELECT * FROM parties WHERE status IN ('running', 'stalled')").fetchall():
            if p["crash"]:
                continue
            for m in store.members(tx.conn, p["id"]):
                if m["status"] != "working" or not m["chat_id"] or p["status"] != "running":
                    continue
                if m["chat_id"] not in busy:
                    continue
                refresh_activity(tx.conn, m, now, changes.get(m["id"], ""))
                action = _window_action(tx.conn, m["chat_id"], now, repeat_at, silence_after)
                if action:
                    eng._watch_action(tx, p, m, action)
                    continue
                if not _silent(tx.conn, m["chat_id"], m["updated_at"], now, silence_after):
                    continue
                _mark_told(tx.conn, m["chat_id"])
                text = (f"{m['name']} has been silent for {_minutes(silence_after)} with no output, file change, "
                        f"commit, or post while working on \"{m['title']}\". I have not interrupted it. Last steps:\n"
                        + last_steps(tx.conn, m["chat_id"]))
                eng._event(tx, p["id"], text)
            chat_id = p["coordinator_chat"]
            if p["status"] != "running" or chat_id not in busy:
                continue
            coordinator = {"chat_id": chat_id, "party_id": p["id"], "name": store.COORDINATOR}
            refresh_activity(tx.conn, coordinator, now)
            action = _window_action(tx.conn, chat_id, now, repeat_at, silence_after)
            if action:
                eng._watch_action(tx, p, None, action)
            elif _silent(tx.conn, chat_id, p["updated_at"], now, silence_after):
                _mark_told(tx.conn, chat_id)
                eng._notify(tx, p, "Coordinator silent",
                            f"The coordinator has had no output for {_minutes(silence_after)} during a turn. "
                            "The turn and party are unchanged.", ok=False)
