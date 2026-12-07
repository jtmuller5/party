"""Feedback on a competition: notes from you to its competitors and its judges.

The contract is `<competition>/feedback.jsonl`, append-only, one JSON object per line:
`{"ts": "<ISO-8601 UTC>", "to": "all" | "<label>" | "judge", "text": "..."}`. The runner
reads it: a note to "all" or to a competitor's label goes into that competitor's prompt
when its next build starts (or resumes); a note to "judge" or "all" goes into the judges'
prompt. So a note takes effect from the next build or judging pass, never mid-build.

Party writes the file (appends under a lock, with a trailing newline) and reads it back
with, for each note, where it applies (`applies`): the round whose builds and whose
judging will be the first to see it, from the runner's events when that has happened,
else predicted from where the competition stands.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import competitions as comp
from .state import Party, party

router = APIRouter()

TEXT_MAX = 4000
FILE = "feedback.jsonl"
ENDED = ("done", "stopped", "failed")
_lock = threading.Lock()


@contextmanager
def _locked(folder: str):
    """One writer at a time, in this process and in any other that takes the same lock."""
    with _lock:
        with open(os.path.join(folder, ".feedback.lock"), "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _read(folder: str) -> list[dict]:
    """The notes, in the file's order; lines that do not parse are passed over (a delete,
    which rewrites the file, leaves them out)."""
    out = []
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict) and str(o.get("text", "")).strip():
                    out.append({"ts": str(o.get("ts") or ""), "to": str(o.get("to") or "all"), "text": str(o["text"])})
    except OSError:
        pass
    return out


def _first_after(events: list[dict], kind: str, after: float) -> Optional[int]:
    for e in events:
        if e.get("kind") == kind and comp._iso_seconds(str(e.get("ts") or "")) > after:
            return comp._int(e.get("round"), 0) or None
    return None


def applies(note: dict, spec: dict, events: list[dict]) -> dict:
    """Which round's builds and which round's judging first see this note.

    Seen already: the first `start` (builds) or `judging` (judges) event after the note.
    Not yet: builds see it from the next round to start (round 1 before any; the next one
    once the current round has started), judges from the current round's judging if it has
    not begun, else the next round's. Past the last round, or once the competition ended
    with nothing after the note, it applies to nothing yet (None).
    """
    at = comp._iso_seconds(note.get("ts", ""))
    rnd = comp._int(spec.get("round"))
    last = comp._int(spec.get("max_rounds")) or None
    ended = str(spec.get("status") or "") in ENDED
    started = any(e.get("kind") == "start" and comp._int(e.get("round")) == rnd for e in events) if rnd else False
    judged = any(e.get("kind") == "judging" and comp._int(e.get("round")) == rnd for e in events) if rnd else False
    out: dict = {"builds": None, "judging": None, "seen": False}
    if note.get("to") != "judge":
        seen = _first_after(events, "start", at)
        if seen:
            out.update(builds=seen, seen=True)
        elif not ended:
            nxt = rnd + 1 if (rnd and started) else max(rnd, 1)
            out["builds"] = nxt if not last or nxt <= last else None
    if note.get("to") in ("judge", "all"):
        seen = _first_after(events, "judging", at)
        if seen:
            out.update(judging=seen, seen=True)
        elif not ended:
            nxt = rnd + 1 if (rnd and judged) else max(rnd, 1)
            out["judging"] = nxt if not last or nxt <= last else None
    return out


def _targets(spec: dict) -> list[str]:
    return ["all", "judge"] + [r["label"] for r in comp._roster(spec)]


@router.get("/projects/{project_id}/competitions/{slug}/feedback")
def list_feedback(project_id: str, slug: str, app: Party = Depends(party)):
    """Your notes, newest first, each with its place in the file (`index`) and `applies`."""
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    events = comp._events(folder, keep=5000)
    notes = [{**n, "index": i, "applies": applies(n, spec, events)} for i, n in enumerate(_read(folder))]
    return {"targets": _targets(spec), "notes": list(reversed(notes))}


class FeedbackIn(BaseModel):
    to: str
    text: str


@router.post("/projects/{project_id}/competitions/{slug}/feedback")
def add_feedback(project_id: str, slug: str, body: FeedbackIn, app: Party = Depends(party)):
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    to = (body.to or "").strip()
    if to not in _targets(spec):
        raise HTTPException(400, f"to must be one of: {', '.join(_targets(spec))}")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "say something: the text is empty")
    text = text[:TEXT_MAX]
    note = {"ts": _now(), "to": to, "text": text}
    with _locked(folder):
        path = os.path.join(folder, FILE)
        # A file whose last line lost its newline (a hand edit) still gets one line per note.
        lead = ""
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                if f.tell():
                    f.seek(-1, os.SEEK_END)
                    lead = "" if f.read(1) == b"\n" else "\n"
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(lead + json.dumps(note, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        index = len(_read(folder)) - 1
    return {**note, "index": index, "applies": applies(note, spec, comp._events(folder, keep=5000))}


@router.delete("/projects/{project_id}/competitions/{slug}/feedback/{index}")
def delete_feedback(project_id: str, slug: str, index: int, ts: str = "", app: Party = Depends(party)):
    """Take a note back, by its `index`; with `ts`, only if that note is still the one there.
    The file is rewritten whole (to a temporary file, then moved over it)."""
    folder = comp._folder(app, project_id, slug)
    path = os.path.join(folder, FILE)
    with _locked(folder):
        notes = _read(folder)
        if index < 0 or index >= len(notes):
            raise HTTPException(404, "no such note")
        if ts and notes[index]["ts"] != ts:
            raise HTTPException(409, "the notes changed: load them again")
        gone = notes.pop(index)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".feedback.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(n, ensure_ascii=False) + "\n" for n in notes))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return {"deleted": gone}
