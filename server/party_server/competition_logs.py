"""A competitor's `agent.log`, read as readable steps (competitions.py's activity feed).

The log is Claude Code's `--output-format stream-json --verbose`, written live: one JSON
object per line, and the last line may be half-written. We keep, per log, how far we
have read and what we found, and on each poll read only what was appended (a log runs to
tens of MB, mostly thinking signatures and tool output). A log that shrank or was
replaced is read again from the start. A first read of a very large log starts near its
end, and its counts say so (`partial`).

A STEP is one of: `text` (the agent's own words), `tool` (a tool call: its name and a
short summary of the input: the command, the file, the pattern), `result` (a tool's
output, shortened), `final` (the run's `result` line: its reply, or why it ended) and
`raw` (a line that is not JSON, shown as it is).
Thinking and the system's own lines are left out.
"""
from __future__ import annotations

import json
import os
import threading
from collections import deque
from typing import Any, Optional

STEPS_KEPT = 300
TEXT_MAX = 600
RESULT_MAX = 240
SUMMARY_MAX = 200
FIRST_READ_MAX = 256 * 1024 * 1024  # a first look reads at most this much from the end
CHUNK_MAX = 16 * 1024 * 1024        # read in pieces this big, until caught up
READS_KEPT = 20000
LOGS_CACHED = 64

_lock = threading.Lock()
_cache: dict[str, "_Log"] = {}


def _short(s: Any, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def tool_summary(name: str, inp: Any) -> str:
    """What a tool call does, in a line: the command, the file, the pattern, the URL."""
    if not isinstance(inp, dict):
        return _short(inp, SUMMARY_MAX)
    if name == "Bash":
        cmd = str(inp.get("command") or "")
        return _short(cmd.strip().split("\n", 1)[0], SUMMARY_MAX)
    for key in ("file_path", "notebook_path", "path", "pattern", "url", "query", "description", "prompt", "skill"):
        if inp.get(key):
            return _short(inp[key], SUMMARY_MAX)
    for v in inp.values():
        if isinstance(v, str) and v.strip():
            return _short(v, SUMMARY_MAX)
    return ""


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        if not parts and any(isinstance(b, dict) and b.get("type") == "image" for b in content):
            return "(an image)"
        return "\n".join(parts)
    return ""


class _Log:
    def __init__(self, ino: int):
        self.ino = ino
        self.offset = 0
        self.partial = False
        self.steps: deque = deque(maxlen=STEPS_KEPT)
        self.turns: set = set()
        self.turn_count = 0
        self.tool_calls = 0
        self.tools: dict[str, str] = {}   # tool_use id -> name, for its result
        self.last_step_at: Optional[str] = None
        self.finished = False
        self.model = ""
        self.seq = 0   # each step's number, in the order read: a stable key for the app
        self.reads: set = set()   # every file a Read call opened (a judge's evidence progress)
        # Tokens over every run in the log (a resume appends another `result`).
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def feed(self, o: dict) -> None:
        kind = o.get("type")
        ts = o.get("timestamp") or o.get("written_at")
        if kind == "system" and o.get("subtype") == "init":
            self.model = str(o.get("model") or "")
            return
        if kind == "result":
            self.finished = True
            u = o.get("usage") if isinstance(o.get("usage"), dict) else {}
            self.prompt_tokens += sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            self.completion_tokens += int(u.get("output_tokens") or 0)
            text = o.get("result") if isinstance(o.get("result"), str) else ""
            last = self.steps[-1] if self.steps else None
            if last and last["kind"] == "text" and text and _short(text, TEXT_MAX) == last["text"]:
                self.steps.pop()   # the reply is the last thing it said: show it once
            self._add(ts, {"kind": "final", "text": _short(text or o.get("subtype") or "finished", TEXT_MAX),
                           "error": bool(o.get("is_error"))})
            return
        msg = o.get("message")
        if kind not in ("assistant", "user") or not isinstance(msg, dict):
            return
        content = msg.get("content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}] if kind == "assistant" else []
        if not isinstance(content, list):
            return
        if kind == "assistant":
            mid = msg.get("id") or o.get("uuid")
            if mid and mid not in self.turns:
                self.turns.add(mid)
                self.turn_count += 1
                if len(self.turns) > 5000:   # only to tell lines of one message apart
                    self.turns.clear()
        sub = bool(o.get("parent_tool_use_id"))
        for b in content:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if kind == "assistant" and t == "text" and str(b.get("text", "")).strip():
                self._add(ts, {"kind": "text", "text": _short(b["text"], TEXT_MAX), "sub": sub})
            elif kind == "assistant" and t == "tool_use":
                name = str(b.get("name") or "tool")
                self.tool_calls += 1
                inp = b.get("input")
                if name == "Read" and isinstance(inp, dict) and inp.get("file_path") and len(self.reads) < READS_KEPT:
                    self.reads.add(str(inp["file_path"]))
                if b.get("id"):
                    self.tools[str(b["id"])] = name
                    if len(self.tools) > 2000:
                        self.tools.pop(next(iter(self.tools)))
                self._add(ts, {"kind": "tool", "tool": name, "text": tool_summary(name, b.get("input")), "sub": sub})
            elif kind == "user" and t == "tool_result":
                name = self.tools.pop(str(b.get("tool_use_id", "")), "")
                self._add(ts, {"kind": "result", "tool": name, "text": _short(_result_text(b.get("content")), RESULT_MAX),
                               "error": bool(b.get("is_error")), "sub": sub})

    def raw(self, text: str) -> None:
        if text.strip():
            self._add(None, {"kind": "raw", "text": _short(text, RESULT_MAX)})

    def _add(self, ts: Any, step: dict) -> None:
        if ts:
            self.last_step_at = str(ts)
        self.seq += 1
        self.steps.append({"n": self.seq, "ts": str(ts) if ts else None, **step})


def _read_new(log: _Log, path: str, size: int) -> None:
    start = log.offset
    if start == 0 and size > FIRST_READ_MAX:
        start = size - FIRST_READ_MAX
        log.partial = True
    end = min(size, start + CHUNK_MAX)
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(end - start)
    if start != log.offset:
        # Started mid-file: drop the first, cut line.
        cut = data.find(b"\n")
        data = data[cut + 1:] if cut >= 0 else b""
        start = end - len(data)
    last = data.rfind(b"\n")
    if last < 0:
        # Nothing whole yet: wait for the line to end, unless it is longer than a chunk.
        log.offset = end if end - log.offset >= CHUNK_MAX else log.offset
        return
    for line in data[: last + 1].split(b"\n"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            # Not JSON: a CLI's own output (another vendor's agent, a crash, the runner's
            # notes). Shown as it is, rather than lost; a cut-off JSON line is skipped.
            if not line.startswith(b"{"):
                log.raw(line.decode("utf-8", errors="replace"))
            continue
        if isinstance(o, dict):
            log.feed(o)
    log.offset = start + last + 1


def _update(path: str):
    """The log's state, caught up with the file: (_Log, stat) or (None, None) when missing."""
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    log = _cache.get(path)
    if log is None or log.ino != st.st_ino or st.st_size < log.offset:
        log = _Log(st.st_ino)
        _cache[path] = log
        while len(_cache) > LOGS_CACHED:
            _cache.pop(next(iter(_cache)))
    # In pieces, so a first look at a big log (a judge's runs to tens of MB) is read whole.
    while st.st_size > log.offset:
        before = log.offset
        try:
            _read_new(log, path, st.st_size)
        except OSError:
            break
        if log.offset == before:
            break   # a half-written last line: the rest next time
    return log, st


def activity(path: str, limit: int = 150) -> dict:
    """The log's steps (newest first, at most `limit`), counts and times. A missing log is
    `exists: false` with nothing in it."""
    limit = max(1, min(limit, STEPS_KEPT))
    with _lock:
        log, st = _update(path)
        if log is None:
            return {"exists": False, "steps": [], "turns": 0, "tool_calls": 0, "last_step_at": None,
                    "updated_at": None, "finished": False, "size": 0, "partial": False}
        steps = list(log.steps)[-limit:]
        steps.reverse()
        return {"exists": True, "steps": steps, "turns": log.turn_count, "tool_calls": log.tool_calls,
                "last_step_at": log.last_step_at, "updated_at": st.st_mtime, "finished": log.finished,
                "size": st.st_size, "partial": log.partial}


def reads(path: str) -> set:
    """Every file the log's Read calls opened, so far."""
    with _lock:
        log, _ = _update(path)
        return set(log.reads) if log else set()


def usage(path: str) -> Optional[dict]:
    """The tokens a log's runs used, from their `result` lines: {prompt_tokens,
    completion_tokens}, prompt counting cached reads. None when there is no log."""
    with _lock:
        log, _ = _update(path)
        if log is None:
            return None
        return {"prompt_tokens": log.prompt_tokens, "completion_tokens": log.completion_tokens}
