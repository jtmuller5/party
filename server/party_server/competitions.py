"""Competitions: a project's Kaggle-style bake-offs, shown on its page the way its loops are.

Party only READS them. Another process (the `compete` skill's runner) writes each one as a
folder, `<project>/.party/competitions/<slug>/`:

    competition.yaml     the spec and live state (title, goal, status, round, max_rounds,
                         target, roster, judges, started, updated, winner)
    brief.md, rubric.md  the problem and how entries are scored
    leaderboard.json     written after every judging pass (entries best first, history)
    events.jsonl         one JSON object per line: {"ts", "round", "kind", "who", "text"}
    rounds/<n>/<label>/evidence/*.png   what the harness produced for each entry

ANY OF IT MAY BE MISSING OR HALF-WRITTEN: a competition in `setup` has only its yaml, and
the runner may be mid-write when we read. A file that does not parse reads as absent,
never as an error, so the board shows what it can.

EVIDENCE IS SERVED FROM THE COMPETITION'S FOLDER ONLY: the path is resolved (symlinks
included) and must stay inside it, and only images are served.
"""
from __future__ import annotations

import json
import os
import re
from collections import deque
from typing import Any, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from .state import Party, party

router = APIRouter()

SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
STATUSES = ("setup", "running", "judging", "done", "stopped", "failed")
EVENTS_KEPT = 100
TEXT_MAX = 200_000
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".gif": "image/gif"}


def _project_path(app: Party, project_id: str) -> str:
    with app.conn() as conn:
        r = conn.execute("SELECT path FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such project")
    return r["path"]


def _root(project_path: str) -> str:
    return os.path.join(project_path, ".party", "competitions")


def _folder(app: Party, project_id: str, slug: str) -> str:
    if not SLUG.match(slug or "") or ".." in slug:
        raise HTTPException(404, "no such competition")
    folder = os.path.join(_root(_project_path(app, project_id)), slug)
    if not os.path.isdir(folder):
        raise HTTPException(404, "no such competition")
    return folder


# --- Reading the folder, forgivingly --------------------------------------------------

def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(TEXT_MAX)
    except OSError:
        return ""


def _spec(folder: str) -> dict:
    """competition.yaml as a dict: {} when it is missing, half-written or not a mapping."""
    try:
        got = yaml.safe_load(_text(os.path.join(folder, "competition.yaml")))
    except yaml.YAMLError:
        return {}
    return got if isinstance(got, dict) else {}


def _leaderboard(folder: str) -> Optional[dict]:
    """leaderboard.json, or None when there is none yet or it does not parse."""
    raw = _text(os.path.join(folder, "leaderboard.json"))
    if not raw.strip():
        return None
    try:
        got = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(got, dict):
        return None
    entries = got.get("entries")
    got["entries"] = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    history = got.get("history")
    got["history"] = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    return got


def _events(folder: str, keep: int = EVENTS_KEPT) -> list[dict]:
    """The last `keep` events, oldest first; lines that do not parse are passed over."""
    out: deque = deque(maxlen=keep)
    try:
        with open(os.path.join(folder, "events.jsonl"), encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    out.append(e)
    except OSError:
        pass
    return list(out)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v: Any, default: int = 0) -> int:
    n = _num(v)
    return int(n) if n is not None else default


def _score(e: dict) -> float:
    """An entry's score as it ranks: a DQ is 0, a missing score is 0."""
    if e.get("dq"):
        return 0.0
    return _num(e.get("score")) or 0.0


def _ranked(board: dict) -> list[dict]:
    """The entries best first, each with its rank and its change since the last round.

    The change (`delta`) is this score minus the same label's score in the history at an
    earlier round (the latest one before this board's round); None when there is none.
    """
    rnd = _int(board.get("round"))
    earlier: dict[str, tuple[int, float]] = {}
    for h in board.get("history", []):
        r, label = _int(h.get("round"), -1), str(h.get("label", ""))
        if not label or r < 0 or (rnd and r >= rnd):
            continue
        s = 0.0 if h.get("dq") else (_num(h.get("score")) or 0.0)
        if label not in earlier or r > earlier[label][0]:
            earlier[label] = (r, s)
    entries = sorted(board.get("entries", []), key=_score, reverse=True)
    out = []
    for i, e in enumerate(entries):
        prev = earlier.get(str(e.get("label", "")))
        delta = round(_score(e) - prev[1], 2) if prev else None
        out.append({**e, "rank": i + 1, "delta": delta})
    return out


def _updated(folder: str, spec: dict, board: Optional[dict]) -> Any:
    """When it last changed: the board's own time, else the yaml's, else the folder's."""
    for v in ((board or {}).get("updated"), spec.get("updated")):
        if v:
            return v if isinstance(v, (int, float)) else str(v)
    newest = 0.0
    for name in ("competition.yaml", "leaderboard.json", "events.jsonl"):
        try:
            newest = max(newest, os.path.getmtime(os.path.join(folder, name)))
        except OSError:
            pass
    return newest or None


def _summary(slug: str, folder: str, spec: dict, board: Optional[dict]) -> dict:
    status = str(spec.get("status") or "setup")
    ranked = _ranked(board) if board else []
    top = ranked[0] if ranked else None
    return {
        "slug": slug,
        "title": str(spec.get("title") or slug),
        "goal": str(spec.get("goal") or ""),
        "status": status if status in STATUSES else "setup",
        "round": _int(spec.get("round")),
        "max_rounds": _int(spec.get("max_rounds")) or None,
        "target": _num(spec.get("target")),
        "winner": str(spec["winner"]) if spec.get("winner") else None,
        "entries": len(ranked) or (len(spec["roster"]) if isinstance(spec.get("roster"), list) else 0),
        "top": {"label": str(top.get("label", "")), "model": str(top.get("model", "")),
                "score": _score(top), "dq": bool(top.get("dq"))} if top else None,
        "updated": _updated(folder, spec, board),
    }


def _yaml_safe(spec: dict) -> dict:
    """The spec as JSON can carry it (yaml dates become strings)."""
    return json.loads(json.dumps(spec, default=str))


# --- Routes ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/competitions")
def list_competitions(project_id: str, app: Party = Depends(party)):
    """The project's competitions, the most recently changed first. [] when it has none."""
    root = _root(_project_path(app, project_id))
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = []
    for slug in names:
        folder = os.path.join(root, slug)
        if not SLUG.match(slug) or not os.path.isdir(folder):
            continue
        out.append(_summary(slug, folder, _spec(folder), _leaderboard(folder)))

    def newest(c: dict) -> float:
        u = c["updated"]
        if isinstance(u, (int, float)):
            return float(u)
        return 0.0 if not u else _iso_seconds(str(u))
    return sorted(out, key=newest, reverse=True)


def _iso_seconds(s: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


@router.get("/projects/{project_id}/competitions/{slug}")
def read_competition(project_id: str, slug: str, app: Party = Depends(party)):
    """One competition in full: its summary, the yaml, the ranked board, brief, rubric and
    the last 100 events."""
    folder = _folder(app, project_id, slug)
    spec = _spec(folder)
    board = _leaderboard(folder)
    if board is not None:
        board = {**board, "entries": _ranked(board)}
    return {
        **_summary(slug, folder, spec, board),
        "spec": _yaml_safe(spec),
        "leaderboard": board,
        "brief": _text(os.path.join(folder, "brief.md")),
        "rubric": _text(os.path.join(folder, "rubric.md")),
        "events": _events(folder),
    }


@router.get("/projects/{project_id}/competitions/{slug}/evidence")
def read_evidence(project_id: str, slug: str, path: str = "", app: Party = Depends(party)):
    """One image from the competition's folder, by its path relative to it (as the
    leaderboard's `evidence` lists it). Nothing outside the folder, and images only."""
    folder = os.path.realpath(_folder(app, project_id, slug))
    if not path or "\x00" in path or os.path.isabs(path) or path.startswith("~"):
        raise HTTPException(404, "no such file")
    full = os.path.realpath(os.path.join(folder, path))
    if not full.startswith(folder + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, "no such file")
    kind = IMAGE_TYPES.get(os.path.splitext(full)[1].lower())
    if not kind:
        raise HTTPException(404, "not an image")
    return FileResponse(full, media_type=kind, headers={"Cache-Control": "private, max-age=300"})
