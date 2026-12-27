"""What Party notices about a turn: the same step over and over, nothing at all for a long
time, and a request that could not go through.

The principle: missing a loop costs time, stopping healthy work costs trust. When in doubt
this does nothing, or only tells. It decides here and records in `party_watch`; the engine
checks that it may act, and acts.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter

from .. import steps as stepmod
from ..config import REPEAT_AT
from . import store, workspace

STRIKE_FOR = 3600          # a first interruption counts against the agent this long
MOVED_ON = 3               # or until it has made this many different steps with new answers
WINDOW_MAX = 512
BUCKET = 60                # the same pair again within this is one entry of the window
FEW = 4                    # a slow loop: at most this many different call-and-answer pairs
MANY = 8                   # in at least this many steps
FRESH_MAX = 2              # new sessions in a row after a full context, without progress
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
POSTS = {"mcp__party__forum_post", "mcp__party__forum_comment", "mcp__party__forum_close"}
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
BASH_CHANGE = re.compile(
    r"(?:^|[;&|(]\s*)(?:git\s+(?:-C\s+\S+\s+)?(?:commit|add|apply|checkout|switch|restore|merge|rebase|reset|clean|rm|mv|"
    r"revert|cherry-pick|stash\s+(?:push|pop|apply))|rm|mv|cp|mkdir|touch|chmod|chown|ln|tee|patch|"
    r"sed\s+(?:-\S+\s+)*-i)\b"
    # a redirect into a file, but not 2>&1, >/dev/null, -> or =>
    r"|(?<![-=<>])>{1,2}(?![>&=])(?!\s*/dev/null)", re.M)
# Only for the slow rule: an answer that differs by the time alone says nothing new.
CLOCKS = re.compile(r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?\b"
                    r"|\b\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\b")
# What the CLI and the API say, and nothing looser.
FULL = re.compile(r"^Prompt is too long|prompt is too long: \d+ tokens|input length and `max_tokens` exceed context limit")
CONTEXT_FULL = "The model's context is too full: the conversation no longer fits, and sending it again would fail."


def _hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _blocks(event: dict) -> list[dict]:
    """The content blocks of an event, or none for one that is not shaped as expected."""
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


# --- the request itself --------------------------------------------------------------------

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
    return (text or "").startswith(CONTEXT_FULL)


def failure(result: dict | None, tries: int = 0) -> str:
    """Plain words for a turn the model request itself ended, else an empty string. Only the
    CLI's last word counts: a retry that is still to come may work."""
    if not result or not result.get("is_error"):
        return ""
    why, text = result.get("terminal_reason"), str(result.get("result") or "")
    if why == "prompt_too_long" or (why in (None, "api_error") and FULL.search(text)):
        return CONTEXT_FULL
    if why == "api_error":
        after = f" after {tries} retries" if tries else ""
        return f"The model request failed{after}: {stepmod.one_line(text, 300)}"
    return ""


# --- the record ----------------------------------------------------------------------------

def _row(conn, chat_id: str) -> dict:
    row = conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone()
    if not row:
        now = time.time()
        conn.execute("INSERT INTO party_watch (chat_id, turn, last_activity, post_seen) VALUES (?, 0, ?, ?)",
                     (chat_id, now, now))
        row = conn.execute("SELECT * FROM party_watch WHERE chat_id = ?", (chat_id,)).fetchone()
    w = dict(row)
    for k in ("pending", "recent", "strike"):
        w[k] = json.loads(w[k] or "{}")
    w["window"] = json.loads(w["window"] or "[]")
    return w


def _save(conn, chat_id: str, w: dict) -> None:
    conn.execute("UPDATE party_watch SET turn = ?, pending = ?, recent = ?, window = ?, strike = ?, change_key = ?, "
                 "last_activity = ?, post_seen = ?, silence_told = ?, fresh = ?, brief = ? WHERE chat_id = ?",
                 (w["turn"], *(json.dumps(w[k]) for k in ("pending", "recent", "window", "strike")), w["change_key"],
                  w["last_activity"], w["post_seen"], w["silence_told"], w["fresh"], w["brief"], chat_id))


def _update(conn, chat_id: str, **values) -> None:
    if chat_id:
        _save(conn, chat_id, _row(conn, chat_id) | values)


def _clean() -> dict:
    return {"pending": {}, "recent": {}, "window": [], "strike": {}}


def begin(conn, chat_id: str, turn: int, now: float | None = None) -> None:
    """A turn starts: time idle before it, and counts from another turn, are not held against it."""
    if not chat_id:
        return
    w = _row(conn, chat_id)
    if w["turn"] != turn:
        w.update(turn=turn, pending={}, recent={}, window=[])
    w["last_activity"] = time.time() if now is None else now
    _save(conn, chat_id, w)


def beat(conn, chat_id: str, event: dict, now: float | None = None) -> None:
    """The turn said something. A retry notice, or the CLI starting up, is not that."""
    if event.get("type") in ("assistant", "user"):
        _update(conn, chat_id, last_activity=time.time() if now is None else now, silence_told=0)


def touch(conn, chat_id: str, now: float | None = None) -> None:
    """A message from the coordinator or the user: whatever was counted is forgiven."""
    _update(conn, chat_id, recent={}, window=[], strike={}, silence_told=0,
            last_activity=time.time() if now is None else now)


def reset(conn, chat_id: str, now: float | None = None) -> None:
    """A deliberate wait or a new task starts with a clean record."""
    _update(conn, chat_id, **_clean(), silence_told=0, last_activity=time.time() if now is None else now)


def finish(conn, chat_id: str, ok: bool = True) -> None:
    """A turn ran to its end."""
    _update(conn, chat_id, **_clean(), **({"fresh": 0} if ok else {}))


def too_full(conn, chat_id: str, said: str) -> bool:
    """Note that the next session starts without history and needs telling. False when that
    has happened often enough in a row."""
    w = _row(conn, chat_id)
    w.update(_clean(), fresh=w["fresh"] + 1, brief=said[:4000] or " ")
    _save(conn, chat_id, w)
    return w["fresh"] <= FRESH_MAX


def gave_up(conn, chat_id: str) -> bool:
    return bool(chat_id) and _row(conn, chat_id)["fresh"] > FRESH_MAX


def take_brief(conn, chat_id: str) -> str:
    """The message that did not fit, once, for the turn that starts the new session."""
    said = _row(conn, chat_id)["brief"]
    if said:
        _update(conn, chat_id, brief="")
    return said


def struck(conn, chat_id: str, action: dict, now: float | None = None) -> None:
    """The engine did interrupt: the same loop again counts as the second time."""
    _update(conn, chat_id, strike={"sig": action["sig"], "at": time.time() if now is None else now, "new": [],
                                   "known": action["pairs"]},
            recent={}, window=[])


# --- the same step, over and over ----------------------------------------------------------

def _changes(name: str, inp: dict) -> bool:
    if name in EDIT_TOOLS or name in POSTS:
        return True
    return name == "Bash" and bool(BASH_CHANGE.search(QUOTED.sub("Q", str(inp.get("command") or ""))))


def _complete(step: dict, now: float) -> dict:
    """One whole step: every call of one model message, with the answers, to the letter."""
    calls = step["calls"]
    call = sorted(_hash([c["name"], c["input"]]) for c in calls.values())
    answers = [step["results"][i] for i in calls]
    exact = sorted(_hash([a["content"], a["is_error"]]) for a in answers)
    loose = sorted(_hash([CLOCKS.sub("<t>", json.dumps(a["content"], default=str)), a["is_error"]]) for a in answers)
    first = next(iter(calls.values()))["summary"]
    return {
        "sig": _hash([call, exact]), "pair": _hash([call, loose]), "at": now,
        "summary": first if len(calls) == 1 else f"{len(calls)} tools: {first}",
        # A call that failed changed nothing.
        "change": any(c["change"] and not step["results"][i]["is_error"] for i, c in calls.items()),
    }


def _keep(window: list, entry: dict) -> None:
    """Add a step to the slow rule's window: [pair, first seen, last seen, times, summary]."""
    for kept in window[-FEW:]:
        if kept[0] == entry["pair"] and entry["at"] - kept[1] < BUCKET:
            kept[2], kept[3] = entry["at"], kept[3] + 1
            return
    window.append([entry["pair"], entry["at"], entry["at"], 1, entry["summary"]])
    del window[:-WINDOW_MAX]


def _step(w: dict, parent: str, entry: dict, repeat_at: int) -> dict | None:
    run = w["recent"].get(parent, [])
    if entry["change"] and entry["sig"] not in run:   # an edit or post not seen just before: progress
        w.update(recent={}, window=[], strike={}, fresh=0)
        run = []
    w["recent"][parent] = run = (run + [entry["sig"]])[-repeat_at:]
    if not parent:   # the slow rule reads the agent's own steps only
        _keep(w["window"], entry)
    strike = w["strike"]
    if strike and strike["sig"] != "slow" and entry["at"] - strike["at"] > STRIKE_FOR:
        w["strike"] = strike = {}
    if strike and entry["pair"] not in strike["known"] + strike["new"]:   # not part of the loop
        strike["new"].append(entry["pair"])
        if len(strike["new"]) >= MOVED_ON:
            w["strike"] = strike = {}
    if len(run) < repeat_at or set(run) != {entry["sig"]}:
        return None
    w["recent"] = {}
    again = bool(strike) and strike["sig"] == entry["sig"]
    return {"kind": "stuck" if again else "interrupt", "sig": entry["sig"], "summary": entry["summary"],
            "window": False, "pairs": [entry["pair"]]}


def _flush(w: dict, now: float, repeat_at: int, parent: str | None = None, keep: str = "") -> dict | None:
    """Count the steps whose message is over (another began, or the turn ended)."""
    steps = w["pending"].setdefault("steps", {})
    for key, step in list(steps.items()):
        if key == keep or (parent is not None and step["parent"] != parent) or len(step["results"]) < len(step["calls"]):
            continue
        del steps[key]
        action = _step(w, step["parent"], _complete(step, now), repeat_at)
        if action:
            return action
    return None


def observe(conn, chat_id: str, event: dict, turn: int, now: float | None = None,
            repeat_at: int | None = None) -> dict | None:
    """Remember one event of a turn Party started; return an action when a step has been
    repeated. The CLI streams parallel calls as separate events with one message id, so a
    step is counted when the next message begins. A subagent's calls are counted apart."""
    now = time.time() if now is None else now
    repeat_at = repeat_at or REPEAT_AT
    w = _row(conn, chat_id)
    if w["turn"] != turn:
        w.update(turn=turn, pending={}, recent={}, window=[])
    etype = event.get("type")
    if etype in ("assistant", "user"):
        w["last_activity"], w["silence_told"] = now, 0
    pending = w["pending"]
    steps = pending.setdefault("steps", {})
    parent = str(event.get("parent_tool_use_id") or "")
    action = None
    if pending.get("acted"):
        pass   # what is still in the pipe after an action does not count
    elif etype == "assistant":
        message = event.get("message")
        message = message if isinstance(message, dict) else {}
        key = f"{parent}:{message.get('id') or event.get('uuid') or time.time_ns()}"
        action = _flush(w, now, repeat_at, parent=parent, keep=key)
        calls = [b for b in _blocks(event) if b.get("type") == "tool_use"]
        if calls and not action:
            step = steps.setdefault(key, {"parent": parent, "at": now, "calls": {}, "results": {}})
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
            for step in steps.values():
                if tool_id in step["calls"]:
                    step["results"][tool_id] = {"content": block.get("content"), "is_error": bool(block.get("is_error"))}
    elif etype == "result":
        action = _flush(w, now, repeat_at)
        if not action:
            w.update(strike={}, window=[], recent={})   # the turn after an interruption ended
    if action:
        pending["acted"] = True
    _save(conn, chat_id, w)
    return action


# --- a slow loop ---------------------------------------------------------------------------

def slow_loop(conn, chat_id: str, now: float, silence_after: float) -> dict | None:
    """For all of `silence_after`, nothing but the same few calls with the same answers. This
    interrupts once; if it goes on it only tells."""
    w = _row(conn, chat_id)
    run, pairs, newer = [], set(), now
    for kept in reversed(w["window"]):
        pair, first, last = kept[:3]
        # A pause breaks it: it has to have gone on all that time.
        if newer - last > silence_after / 3 or len(pairs | {pair}) > FEW:
            break
        run.append(kept)
        pairs.add(pair)
        newer = min(newer, first)
    count = Counter()
    for kept in run:
        count[kept[0]] += kept[3]
    while run and count[run[-1][0]] == 1:   # what led up to it is not part of it
        del count[run.pop()[0]]
    if (sum(count.values()) < MANY or 1 in count.values()
            or max(k[2] for k in run) - min(k[1] for k in run) < silence_after):
        return None
    strike = w["strike"]
    again = bool(strike)
    w["window"] = []
    _save(conn, chat_id, w)
    if again and strike.get("told"):
        return None
    return {"kind": "still" if again else "interrupt", "sig": "slow", "summary": run[0][4], "window": True,
            "pairs": list(count)}


def told_still(conn, chat_id: str) -> None:
    w = _row(conn, chat_id)
    _update(conn, chat_id, strike=w["strike"] | {"told": True})


# --- progress and silence ------------------------------------------------------------------

def refresh_activity(conn, m, now: float, change_key: str = "") -> None:
    """A new commit, edit or post is progress: it wipes what was counted."""
    w = _row(conn, m["chat_id"])
    posted = conn.execute("SELECT MAX(created_at) AS at FROM party_posts WHERE party_id = ? AND author = ?",
                          (m["party_id"], m["name"])).fetchone()["at"] or 0
    new_post = posted > w["post_seen"]
    changed = bool(change_key and w["change_key"] and change_key != w["change_key"])
    w["post_seen"] = max(w["post_seen"], posted)
    w["change_key"] = change_key or w["change_key"]
    if changed or new_post:
        w.update(recent={}, window=[], strike={}, fresh=0, silence_told=0, last_activity=now)
    _save(conn, m["chat_id"], w)


def silent(conn, chat_id: str, turn: int | None, now: float, silence_after: float) -> str:
    """Once per incident: how the running turn has been silent, or ''. A turn that has not
    begun as far as the watcher knows is starting, and is not silent."""
    w = _row(conn, chat_id)
    if w["silence_told"] or w["turn"] != turn or now - w["last_activity"] < silence_after:
        return ""
    _update(conn, chat_id, silence_told=1)
    running = [(step["at"], call["summary"]) for step in w["pending"].get("steps", {}).values()
               for i, call in step["calls"].items() if i not in step["results"]]
    said = f"has had nothing new for {minutes(now - w['last_activity'])}"
    if running:
        at, summary = min(running)
        said += f": one command has been running for {minutes(now - at)} ({summary})"
    return said


def minutes(seconds: float) -> str:
    value = int(seconds // 60)
    return f"{value} minute" + ("" if value == 1 else "s")


def last_steps(conn, chat_id: str, limit: int = 5) -> str:
    rows = conn.execute("SELECT kind, name, summary FROM steps WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
                        (chat_id, limit)).fetchall()
    if not rows:
        return "No steps were recorded."
    return "\n".join(f"- [{r['kind']}{' ' + r['name'] if r['name'] else ''}] {store.one_line(r['summary'], 240)}"
                     for r in reversed(rows))


def own_turn(conn, chat_id: str, turn: int | None) -> bool:
    """Did Party start this turn? The user's own messages have no kind."""
    r = conn.execute("SELECT kind FROM messages WHERE chat_id = ? AND turn = ? AND role = 'user' ORDER BY id LIMIT 1",
                     (chat_id, turn)).fetchone()
    return bool(r and r["kind"])


def tick(eng, now: float) -> None:
    """Notice silence and slow loops. Agents at work, checkers, and the coordinator."""
    with eng.app.conn() as conn:
        folders = conn.execute("SELECT id, workdir FROM party_members WHERE status = 'working' AND role = 'engineer'").fetchall()
    changes = {r["id"]: workspace.activity(r["workdir"]) for r in folders if r["workdir"]}
    # Asked before the transaction: the runner writes to the database under its own lock.
    turns = {chat: eng.app.runner.running_turn(chat) for chat in eng.app.runner.busy_chats()}
    repeat_after = eng.app.config.silence_after
    actions = []
    with eng._tx() as tx:
        for p in tx.conn.execute("SELECT * FROM parties WHERE status = 'running'").fetchall():
            if p["crash"]:
                continue
            chats = [(p["coordinator_chat"], None)]
            for m in store.members(tx.conn, p["id"]):
                if m["status"] == "working":
                    chats.append((m["chat_id"], m))
                elif m["status"] == "checking":
                    chats.append((m["checker_chat"], m))
            for chat_id, m in chats:
                turn = turns.get(chat_id)
                if turn is None or not own_turn(tx.conn, chat_id, turn):
                    continue
                checker = bool(m) and m["status"] == "checking"
                if not checker:
                    who = m or {"chat_id": chat_id, "party_id": p["id"], "name": store.COORDINATOR}
                    refresh_activity(tx.conn, who, now, changes.get(m["id"], "") if m else "")
                    action = slow_loop(tx.conn, chat_id, now, repeat_after)
                    if action:
                        actions.append((chat_id, turn, action))
                        continue
                said = silent(tx.conn, chat_id, turn, now, eng.app.config.silence_after)
                if not said:
                    continue
                if not m:
                    eng._notify(tx, p, "Coordinator silent",
                                f"The coordinator {said}. Nothing was stopped.", ok=False)
                else:
                    name = f"{m['name']}'s checker" if checker else m["name"]
                    eng._event(tx, p["id"], f"{name} {said}, working on \"{m['title']}\". I have not interrupted it. "
                                            "Last steps:\n" + last_steps(tx.conn, chat_id))
    for chat_id, turn, action in actions:
        eng.watch_action(chat_id, turn, action)
