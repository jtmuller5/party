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

import hashlib
import json
import os
import re
from collections import deque
from typing import Any, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from . import competition_logs
from .state import Party, party

router = APIRouter()

SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
STATUSES = ("setup", "ready", "running", "judging", "awaiting_judge", "done", "stopped", "ended", "failed")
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
        "setup_chat": str(spec["setup_chat"]) if spec.get("setup_chat") else None,
        # Rolling rounds (each competitor at its own pace): how many entries each has had judged.
        "rolling": bool(spec.get("rolling")),
        "judged": _judged_counts(board) if spec.get("rolling") else None,
        # A person judges it; `awaiting` while a round waits for their verdict.
        "human_judge": human_judged(spec),
        "awaiting": _awaiting(folder, spec),
        # A bracket competition (skills/compete/bracket.py): bots for a 1v1 game in a knockout bracket.
        "format": _format(spec),
        "bracket": _bracket_summary(folder, spec) if _format(spec) == "bracket" else None,
        # An arena competition (skills/compete/arena.py): every bot in every game, rounds of free-for-alls.
        "arena": _arena_summary(folder) if _format(spec) == "arena" else None,
        # When a competitor added (or benched, or swapped) now takes effect: the Add a competitor sheet's line.
        "join": join_note(folder, spec) if spec else None,
        # Ended by the owner (POST …/end): {at, reason, round}, while status is `ended`.
        "ended": _yaml_safe(spec["ended"]) if status == "ended" and isinstance(spec.get("ended"), dict) else None,
    }


def _bracket(folder: str) -> Optional[dict]:
    try:
        with open(os.path.join(folder, "bracket.json"), encoding="utf-8") as f:
            b = json.load(f)
        return b if isinstance(b, dict) else None
    except (OSError, ValueError):
        return None


def mark_media(folder: str, games: list) -> None:
    """Each game row gains `video` (its game.mp4 exists) and `poster` (poster.jpg, relative to the folder,
    for the evidence route's thumbnails): the recordings arena/record.py draws from each replay."""
    for g in games:
        if not isinstance(g, dict) or not isinstance(g.get("dir"), str):
            continue
        d = os.path.join(folder, g["dir"])
        g["video"] = os.path.isfile(os.path.join(d, "game.mp4"))
        g["poster"] = g["dir"] + "/poster.jpg" if os.path.isfile(os.path.join(d, "poster.jpg")) else None


def _bracket_tree(folder: str) -> Optional[dict]:
    """The full bracket for the page: every match and game, each game with its recording, if any."""
    b = _bracket(folder)
    if not b:
        return b
    # Seasons (skills/compete/bracket.py): the top level is the current one, `seasons` the finished ones.
    for sv in [b] + [x for x in (b.get("seasons") or []) if isinstance(x, dict)]:
        for lvl in sv.get("tree") or []:
            for m in (lvl.get("matches") if isinstance(lvl, dict) else None) or []:
                mark_media(folder, m.get("games") or [])
        mark_media(folder, (sv.get("qualifier") or {}).get("games") or [])
    return b


def _format(spec: dict) -> str:
    f = str(spec.get("format") or "").lower()
    return f if f in ("bracket", "arena") else "standard"


def _arena(folder: str) -> Optional[dict]:
    try:
        with open(os.path.join(folder, "arena.json"), encoding="utf-8") as f:
            a = json.load(f)
        return a if isinstance(a, dict) else None
    except (OSError, ValueError):
        return None


def _arena_state(folder: str) -> Optional[dict]:
    a = _arena(folder)
    if not a:
        return a
    for r in a.get("rounds") or []:
        games = r.get("games") if isinstance(r, dict) else None
        for g in games or []:
            g.pop("pairs", None)       # the collusion check's counts: big, and not for the page
        mark_media(folder, games or [])
    return a


def _arena_summary(folder: str) -> dict:
    """The arena's live state for a card: {phase, round, rounds, game, players, games_per_round, winner}."""
    a = _arena(folder) or {}
    return {"phase": str(a.get("phase") or "building"), "round": _int(a.get("level")), "rounds": _int(a.get("rounds_total")) or None,
            "game": a.get("game"), "players": _int(a.get("players")) or None,
            "games_per_round": _int(a.get("games_per_round")) or None, "winner": a.get("winner")}


def _bracket_summary(folder: str, spec: Optional[dict] = None) -> dict:
    """The bracket's live state for a card: {phase, level, levels, level_name, game, champion}."""
    b = _bracket(folder) or {}
    tree = b.get("tree") or []
    lvl = _int(b.get("level"))
    name = next((t.get("name") for t in tree if _int(t.get("level")) == lvl), None) if lvl else None
    return {"phase": str(b.get("phase") or "building"), "level": lvl, "levels": _int(b.get("levels")) or None,
            "level_name": name, "game": b.get("game"), "champion": b.get("champion"),
            # Seasons: the current one and how many are wanted (competition.yaml `max_seasons`).
            "season": _int(b.get("season")) or 1, "max_seasons": _int(spec.get("max_seasons")) or 1 if spec else 1}


def human_judged(spec: dict) -> bool:
    """A person judges it (skills/compete/human.py): `judges: [{kind: human}]` or `judge_mode: human`."""
    if str(spec.get("judge_mode") or "").lower() == "human":
        return True
    return any(isinstance(j, dict) and str(j.get("kind") or "").lower() == "human" for j in (spec.get("judges") or []))


def _awaiting(folder: str, spec: dict) -> Optional[dict]:
    """While a human-judged round waits for its verdict: {round, since, entries}."""
    if str(spec.get("status") or "") != "awaiting_judge":
        return None
    rnd = _int(spec.get("round"))
    try:
        with open(os.path.join(folder, "rounds", str(rnd), "awaiting.json"), encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError):
        a = {}
    return {"round": rnd, "since": a.get("since"), "entries": len(a.get("entries") or [])}


def _judged_counts(board: Optional[dict]) -> dict:
    out: dict[str, int] = {}
    for h in (board or {}).get("history", []):
        label = str(h.get("label") or "")
        if label:
            out[label] = max(out.get(label, 0), _int(h.get("round")))
    return out


# --- The round in progress ------------------------------------------------------------

def _roster(spec: dict) -> list[dict]:
    out = []
    roster = spec.get("roster")
    for r in roster if isinstance(roster, list) else []:
        if isinstance(r, dict) and r.get("label"):
            out.append({"label": str(r["label"]), "model": str(r.get("model") or ""), "kind": str(r.get("kind") or ""),
                        "benched": bool(r.get("benched")), "joined": _int(r.get("joined")) or None,
                        "disqualified": str(r["dq"]) if r.get("dq") else None,
                        "joined_season": _int(r.get("joined_season")) or None})
    return out


def join_note(folder: str, spec: dict) -> dict:
    """When a roster change made now takes effect, in words for the joined/benched/config events, the roster
    endpoints' answers and the app's Add a competitor sheet.

    - bracket (skills/compete/bracket.py): roster changes apply at the next season's start. `{"when": "joins next
      season (season N)", "wait": ...}`, with `season` N; before the first season starts, season 1.
    - arena (skills/compete/arena.py): at the next round boundary (the review window before round r). `{"when":
      "joins after round N", ...}`, with `round` = the first round it plays.
    - otherwise: the next round (the runner reads the roster when a round starts).
    `wait` says plainly that it won't play until then when a season or round is already under way."""
    fmt = _format(spec)
    if fmt == "bracket":
        b = _bracket(folder)
        if not b:
            return {"when": "joins from the start (season 1)", "wait": None, "season": 1, "round": None, "from": "season 1"}
        cur = _int(b.get("season")) or 1
        nxt = cur + 1
        if not b.get("champion"):
            wait = f"Season {cur} is in progress, so it won't play until season {nxt}."
        elif (_int(spec.get("max_seasons")) or 1) <= cur:
            wait = f"Season {cur} is over: season {nxt} starts when you Keep going."
        else:
            wait = None
        return {"when": f"joins next season (season {nxt})", "wait": wait, "season": nxt, "round": None,
                "from": f"season {nxt}"}
    if fmt == "arena":
        a = _arena(folder)
        if not a:
            return {"when": "joins from round 1", "wait": None, "season": None, "round": 1, "from": "round 1"}
        if not a.get("built"):
            after = 1
            wait = "The first build is under way, so it won't play until round 2."
        else:
            phase, lvl = str(a.get("phase") or ""), _int(a.get("level"))
            if phase == "reviewing":
                # that review window is already building: the next boundary is after the next round
                after = lvl + 1
                wait = f"The review window after round {lvl} has started, so it won't play until round {after + 1}."
            elif phase == "done":
                after = lvl
                wait = f"Round {lvl} was the last: round {lvl + 1} starts when you Keep going."
            else:
                after = max(1, lvl)
                wait = f"Round {after} is being played, so it won't play until round {after + 1}."
        return {"when": f"joins after round {after}", "wait": wait, "season": None, "round": after + 1,
                "from": f"round {after + 1}"}
    rnd = _int(spec.get("round")) + 1
    return {"when": f"joins from round {rnd}", "wait": None, "season": None, "round": rnd, "from": f"round {rnd}"}


def _state_of(events: list[dict], rnd: int, label: str) -> dict:
    """Where one competitor stands in round `rnd`, from the events the runner wrote:
    waiting, building, submitted (sha), harness_ok / harness_failed, scored (score, dq)."""
    st: dict = {"state": "waiting", "since": None, "sha": None, "score": None, "dq": False}
    for e in events:
        if _int(e.get("round"), -1) != rnd or str(e.get("who", "")) != label:
            continue
        kind, text = e.get("kind"), str(e.get("text") or "")
        if kind == "start":
            st.update(state="building", sha=None, score=None, dq=False)
        elif kind == "submitted":
            st.update(state="submitted", sha=text.split(" ", 1)[0] or None)
        elif kind == "harness":
            ok = re.match(r"\s*exit 0\b", text or "")  # "exit 0 (re-run: ...)" passes too
            st["state"] = "harness_ok" if ok else "harness_failed"
        elif kind == "scored":
            st.update(state="scored", score=_num(text.split(" ", 1)[0]), dq="DQ" in text)
        else:
            continue
        st["since"] = e.get("ts")
    return st


def _images(folder: str, root: str) -> list[str]:
    """Every image under `folder`, as paths relative to the competition's folder."""
    out = []
    for dirpath, _dirs, files in os.walk(folder):
        for f in files:
            if os.path.splitext(f)[1].lower() in IMAGE_TYPES:
                out.append(os.path.relpath(os.path.join(dirpath, f), root))
    return sorted(out)


def _mtime(path: str) -> Optional[float]:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _rounds(folder: str, current: int) -> list[int]:
    """The rounds there is anything to show for: 1..current, and any numbered folder."""
    got = set(range(1, current + 1))
    try:
        got |= {int(n) for n in os.listdir(os.path.join(folder, "rounds")) if n.isdigit()}
    except OSError:
        pass
    return sorted(got)


def _live(folder: str, spec: dict, events: list[dict]) -> list[dict]:
    """Each competitor's state in the current round, with when its log last moved."""
    rnd = _int(spec.get("round"))
    # Added by hand: the `joined` event says from which round.
    joined_at = {}
    for e in events:
        if e.get("kind") == "joined":
            m = re.search(r"from round (\d+)", str(e.get("text") or ""))
            if m:
                joined_at[str(e.get("who", ""))] = int(m.group(1))
    rolling = bool(spec.get("rolling"))
    batch = _active_batch(folder) if rolling else None
    # A bracket's own disqualifications (a sandbox violation, a peek at a rival) are in bracket.json.
    played = ((_bracket(folder) or {}).get("competitors") or {}) if _format(spec) == "bracket" else {}
    in_batch = {str(e.get("label")) for e in (batch[1].get("entries") or [])} if batch else set()
    out = []
    for r in _roster(spec):
        r["disqualified"] = r["disqualified"] or (played.get(r["label"]) or {}).get("dq") or None
        if not r["joined"] and r["label"] in joined_at:
            r = {**r, "joined": joined_at[r["label"]]}
        if rolling:
            # Each competitor's own round: the latest it has an event in.
            own = [_int(e.get("round")) for e in events if str(e.get("who")) == r["label"]
                   and e.get("kind") in ("start", "submitted", "harness", "scored", "bailed")]
            rnd = max(own) if own else 1
        base = os.path.join(folder, "rounds", str(rnd), r["label"])
        selfcheck = os.path.join(base, "selfcheck")
        state = _state_of(events, rnd, r["label"])
        if rolling and r["label"] in in_batch and state["state"] != "scored":
            state["state"] = "judging"
        out.append({**r, **state, "round": rnd,
                    "active_at": _mtime(os.path.join(base, "agent.log")),
                    "selfchecks": len(_images(selfcheck, folder)) if os.path.isdir(selfcheck) else 0})
    return out


def _runner(app: Party, project_id: str, folder: str, slug: str) -> dict:
    from . import competition_control   # it imports this module
    return competition_control.runner_state(app, _project_path(app, project_id), folder, slug)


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


# Still going: being set up, ready to start, running or being judged.
ACTIVE = ("setup", "ready", "running", "judging", "awaiting_judge")


@router.get("/competitions")
def all_competitions(active: int = 0, app: Party = Depends(party)):
    """Every project's competitions, with their project, most recently changed first
    (the app's Competitions tab). `active=1` keeps the ones still going."""
    from .projects import all_projects
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    out = []
    for p in projects:
        try:
            rows = list_competitions(p["id"], app)
        except HTTPException:
            continue
        for c in rows:
            if not active or c["status"] in ACTIVE:
                out.append({**c, "project_id": p["id"], "project_name": p["name"]})

    def newest(c: dict) -> float:
        u = c["updated"]
        return float(u) if isinstance(u, (int, float)) else (0.0 if not u else _iso_seconds(str(u)))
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
    events = _events(folder, keep=5000)
    return {
        **_summary(slug, folder, spec, board),
        "spec": _yaml_safe(spec),
        # The winner's PR, once Ship the winner started its chat: {chat, label, sha, branch, started}.
        "shipping": _yaml_safe(spec["shipping"]) if isinstance(spec.get("shipping"), dict) else None,
        "leaderboard": board,
        "brief": _text(os.path.join(folder, "brief.md")),
        "rubric": _text(os.path.join(folder, "rubric.md")),
        "events": events[-EVENTS_KEPT:],
        "rounds": _rounds(folder, _int(spec.get("round"))),
        "runner": _runner(app, project_id, folder, slug),
        "judging": (_rolling_judging(folder, spec) if spec.get("rolling") and str(spec.get("status")) == "running"
                    else _judging(folder, spec, _int(spec.get("round")), events)
                    if str(spec.get("status") or "") == "judging" else None),
        "live": _live(folder, spec, events),
        "research": _research(folder),
        "unweighted_axes": _unweighted(board),
        # The full tree for a bracket competition: every match, its games, and each game's replay folder.
        "bracket_tree": _bracket_tree(folder) if _format(spec) == "bracket" else None,
        # The full arena: competitors, every round's games with seats, places, points and recordings.
        "arena_state": _arena_state(folder) if _format(spec) == "arena" else None,
    }


def _unweighted(board: Optional[dict]) -> list[str]:
    """Axes a judge scored that carry no weight on the board's entries: their names do not match
    the rubric's (or competition.yaml's `axes`), so they count for nothing."""
    out: list[str] = []
    for e in (board or {}).get("entries") or []:
        for name, a in (e.get("axes") or {}).items():
            try:
                w = float((a or {}).get("weight") or 0)
            except (TypeError, ValueError, AttributeError):
                w = 0
            if w <= 0 and name not in out:
                out.append(str(name))
    return out


def _research(folder: str) -> dict | None:
    """The research map (the compete skill's research.py), once written: the markdown and which
    approach each competitor started from. None without one."""
    text = _text(os.path.join(folder, "research.md"))
    if not text:
        return None
    names: dict = {}
    try:
        with open(os.path.join(folder, "research.json")) as f:
            for a in json.load(f).get("approaches") or []:
                if isinstance(a, dict) and a.get("id"):
                    names[str(a["id"])] = str(a.get("name") or a["id"])
    except (OSError, ValueError, AttributeError):
        pass
    given: dict = {}
    try:
        with open(os.path.join(folder, "research_assignments.json")) as f:
            given = {str(k): str(v) for k, v in (json.load(f) or {}).items()}
    except (OSError, ValueError, AttributeError):
        pass
    return {"map": text, "approaches": len(names),
            "assignments": {label: {"id": aid, "name": names.get(aid, aid)} for label, aid in given.items()}}


# --- Judging -------------------------------------------------------------------------------

def _judges(folder: str, spec: dict, rnd: int) -> list[dict]:
    """The round's judges: the spec's, and any `judge-<name>` folder the round has."""
    out: dict[str, dict] = {}
    judges = spec.get("judges")
    for j in judges if isinstance(judges, list) else []:
        if isinstance(j, dict) and j.get("name"):
            name = str(j["name"])
            out[name.lower()] = {"name": name, "model": str(j.get("model") or "")}
    try:
        for d in sorted(os.listdir(os.path.join(folder, "rounds", str(rnd)))):
            if d.startswith("judge-") and d[6:] and d[6:] not in out:
                out[d[6:]] = {"name": d[6:].capitalize(), "model": ""}
    except OSError:
        pass
    return list(out.values())


def _judge_log(folder: str, rnd: int, name: str) -> str:
    return os.path.join(folder, "rounds", str(rnd), f"judge-{name.lower()}", "judge.log")


def _evidence_by_entry(folder: str, rnd: int) -> dict[str, set]:
    """Each entry's evidence images this round, as real paths."""
    out: dict[str, set] = {}
    base = os.path.join(folder, "rounds", str(rnd))
    try:
        labels = sorted(os.listdir(base))
    except OSError:
        return out
    for label in labels:
        ev = os.path.join(base, label, "evidence")
        if label.startswith("judge-") or not os.path.isdir(ev):
            continue
        out[label] = {os.path.realpath(os.path.join(folder, p)) for p in _images(ev, folder)}
    return out


def _progress(folder: str, rnd: int, log: str) -> dict:
    """How many of each entry's evidence images the judge has opened (a Read call on it)."""
    base = os.path.join(folder, "rounds", str(rnd))
    opened = set()
    for p in competition_logs.reads(log):
        full = p if os.path.isabs(p) else os.path.join(base, p)   # it works in the round's folder
        opened.add(os.path.realpath(os.path.expanduser(full)))
    entries = []
    for label, imgs in _evidence_by_entry(folder, rnd).items():
        entries.append({"label": label, "seen": len(imgs & opened), "total": len(imgs)})
    return {"seen": sum(e["seen"] for e in entries), "total": sum(e["total"] for e in entries), "entries": entries}


def _active_batch(folder: str) -> Optional[tuple[str, dict]]:
    """Rolling rounds: the judging batch under way (rounds/batches/<n>/, batch.json not done)."""
    root = os.path.join(folder, "rounds", "batches")
    try:
        nums = sorted((int(n) for n in os.listdir(root) if n.isdigit()), reverse=True)
    except OSError:
        return None
    for n in nums[:3]:
        path = os.path.join(root, str(n))
        try:
            with open(os.path.join(path, "batch.json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and not meta.get("done"):
            return path, meta
    return None


def _rolling_judging(folder: str, spec: dict) -> Optional[dict]:
    """The rolling batch being judged now: its entries (label and own round), each judge's
    progress through their evidence, its latest steps."""
    hit = _active_batch(folder)
    if not hit:
        return None
    bdir, meta = hit
    entries = [{"label": str(e.get("label")), "round": _int(e.get("round"))} for e in meta.get("entries") or []]
    judges = []
    for j in _judges(folder, spec, 0) or [{"name": "Judge", "model": ""}]:
        log = os.path.join(bdir, f"judge-{j['name'].lower()}", "judge.log")
        a = competition_logs.activity(log, 3)
        judges.append({**j, "started_at": meta.get("started"), "active_at": a["updated_at"], "exists": a["exists"],
                       "finished": a["finished"], "turns": a["turns"], "tool_calls": a["tool_calls"], "steps": a["steps"],
                       "progress": _batch_progress(folder, bdir, entries, log)})
    return {"round": max([e["round"] for e in entries] or [0]), "active": True, "done": False, "rolling": True,
            "batch": _int(os.path.basename(bdir)), "entries": entries, "judges": judges}


def _batch_progress(folder: str, bdir: str, entries: list[dict], log: str) -> dict:
    """How many of a rolling batch's evidence images a judge has opened, per entry."""
    opened = {os.path.realpath(p if os.path.isabs(p) else os.path.join(bdir, p)) for p in competition_logs.reads(log)}
    prog = []
    for e in entries:
        ev = os.path.join(folder, "rounds", str(e["round"]), e["label"], "evidence")
        imgs = {os.path.realpath(os.path.join(folder, p)) for p in _images(ev, folder)} if os.path.isdir(ev) else set()
        prog.append({"label": e["label"], "seen": len(imgs & opened), "total": len(imgs)})
    return {"seen": sum(x["seen"] for x in prog), "total": sum(x["total"] for x in prog), "entries": prog}


def _judging(folder: str, spec: dict, rnd: int, events: list[dict]) -> dict:
    started = {str(e.get("who", "")).lower(): e.get("ts") for e in events
               if e.get("kind") == "judging" and _int(e.get("round"), -1) == rnd}
    scored = any(e.get("kind") == "scored" and _int(e.get("round"), -1) == rnd for e in events)
    judges = []
    for j in _judges(folder, spec, rnd):
        log = _judge_log(folder, rnd, j["name"])
        a = competition_logs.activity(log, 3)
        judges.append({**j, "started_at": started.get(j["name"].lower()), "active_at": a["updated_at"],
                       "exists": a["exists"], "finished": a["finished"], "turns": a["turns"],
                       "tool_calls": a["tool_calls"], "steps": a["steps"],
                       "progress": _progress(folder, rnd, log) if a["exists"] else
                       {"seen": 0, "total": 0, "entries": []}})
    status = str(spec.get("status") or "")
    return {"round": rnd, "active": status == "judging" and rnd == _int(spec.get("round")) and not scored,
            "done": scored, "judges": judges}


@router.get("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/judging")
def read_judging(project_id: str, slug: str, rnd: int, app: Party = Depends(party)):
    """A round's judging: each judge, when it started, whether its log is moving, how many of
    each entry's evidence images it has opened, and its latest three steps."""
    folder = _folder(app, project_id, slug)
    spec = _spec(folder)
    if spec.get("rolling"):
        # Rolling: the open batch, when it holds an entry from this round.
        now = _rolling_judging(folder, spec) if str(spec.get("status")) == "running" else None
        if now and any(e["round"] == rnd for e in now["entries"]):
            return now
        return {"round": rnd, "active": False, "done": False, "judges": []}
    return _judging(folder, spec, rnd, _events(folder, keep=5000))


@router.get("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/judge/{name}")
def read_judge(project_id: str, slug: str, rnd: int, name: str, limit: int = 150, batch: Optional[int] = None,
               app: Party = Depends(party)):
    """One judge's activity in a round, in a competitor round's shape (the app shows both on
    one page), with its evidence progress. Rolling rounds: `batch` names the judging batch."""
    folder = _folder(app, project_id, slug)
    spec = _spec(folder)
    if not SLUG.match(name or "") or ".." in name:
        raise HTTPException(404, "no such judge")
    j = next((x for x in _judges(folder, spec, rnd) if x["name"].lower() == name.lower()), None)
    if j is None:
        raise HTTPException(404, "no such judge")
    if batch is not None:
        bdir = os.path.join(folder, "rounds", "batches", str(int(batch)))
        try:
            with open(os.path.join(bdir, "batch.json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            raise HTTPException(404, "no such judging batch")
        entries = [{"label": str(e.get("label")), "round": _int(e.get("round"))} for e in meta.get("entries") or []]
        log = os.path.join(bdir, f"judge-{j['name'].lower()}", "judge.log")
        a = competition_logs.activity(log, limit)
        return {
            "round": rnd, "label": j["name"], "model": j["model"], "kind": "judge", "current": not meta.get("done"),
            "status": _summary("", folder, spec, None)["status"], "state": "scored" if meta.get("done") else "judging",
            "since": meta.get("started"), "sha": None, "score": None, "dq": False, "activity": a, "selfcheck": [],
            "evidence": [], "verdict": None, "submission": "", "batch": entries,
            "progress": _batch_progress(folder, bdir, entries, log) if a["exists"] else None,
        }
    log = _judge_log(folder, rnd, j["name"])
    a = competition_logs.activity(log, limit)
    events = _events(folder, keep=5000)
    scored = any(e.get("kind") == "scored" and _int(e.get("round"), -1) == rnd for e in events)
    started = next((e.get("ts") for e in events if e.get("kind") == "judging" and _int(e.get("round"), -1) == rnd
                    and str(e.get("who", "")).lower() == j["name"].lower()), None)
    return {
        "round": rnd, "label": j["name"], "model": j["model"], "kind": "judge",
        "current": rnd == _int(spec.get("round")), "status": _summary("", folder, spec, None)["status"],
        "state": "scored" if scored else "judging" if started else "waiting", "since": started,
        "sha": None, "score": None, "dq": False, "activity": a, "selfcheck": [], "evidence": [],
        "verdict": None, "submission": "", "progress": _progress(folder, rnd, log) if a["exists"] else None,
    }


@router.get("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/{label}")
def read_competitor_round(project_id: str, slug: str, rnd: int, label: str, limit: int = 150,
                          app: Party = Depends(party)):
    """One competitor in one round: where it stands, what its agent is doing (its log read
    as steps, newest first), its self-check images, and once judged its verdict and evidence."""
    folder = _folder(app, project_id, slug)
    spec = _spec(folder)
    who = next((r for r in _roster(spec) if r["label"] == label), None)
    base = os.path.join(folder, "rounds", str(rnd), label)
    if not SLUG.match(label or "") or ".." in label or rnd < 0 or (who is None and not os.path.isdir(base)):
        raise HTTPException(404, "no such competitor")
    verdict = None
    raw = _text(os.path.join(base, "judge.json"))
    if raw.strip():
        try:
            got = json.loads(raw)
            verdict = got if isinstance(got, dict) else None
        except ValueError:
            verdict = None
    submission = _text(os.path.join(base, "submission.md"))
    # The competitor's lab notebook (notes/<label>.md, private to it and kept across rounds): the
    # copy left with this round once it is built, the live file for a round still building.
    notes = _text(os.path.join(base, "notes.md")) or _text(os.path.join(folder, "notes", f"{label}.md"))
    state = _state_of(_events(folder, keep=5000), rnd, label)
    current = rnd == _int(spec.get("round"))
    if spec.get("rolling"):
        # Each competitor has its own round: this one is current until it is judged.
        current = verdict is None and str(spec.get("status")) == "running"
        batch = _active_batch(folder)
        if batch and state["state"] != "scored" and any(str(e.get("label")) == label and _int(e.get("round")) == rnd
                                                         for e in batch[1].get("entries") or []):
            state["state"] = "judging"
    return {
        "round": rnd, "label": label, "model": (who or {}).get("model", ""), "kind": (who or {}).get("kind", ""),
        "benched": bool((who or {}).get("benched")), "joined": (who or {}).get("joined"),
        "current": current, "status": _summary(slug, folder, spec, None)["status"],
        **state,
        "activity": competition_logs.activity(os.path.join(base, "agent.log"), limit),
        "selfcheck": _images(os.path.join(base, "selfcheck"), folder),
        "evidence": _images(os.path.join(base, "evidence"), folder),
        "verdict": verdict,
        "submission": submission[:4000],
        "notes": notes[-40000:],
    }


THUMB_WIDTHS = (160, 320, 480, 720, 1080)


def thumbnail(folder: str, full: str, width: int) -> Optional[str]:
    """A JPEG of the image at most `width` wide (rounded up to one of THUMB_WIDTHS), made
    once and kept in `rounds/.thumbs/` (gitignored with rounds/). None when the image is
    already that narrow or will not open: then the original is served."""
    w = next((x for x in THUMB_WIDTHS if x >= width), THUMB_WIDTHS[-1])
    st = os.stat(full)
    key = hashlib.sha1(f"{os.path.relpath(full, folder)}|{st.st_mtime_ns}|{st.st_size}|{w}".encode()).hexdigest()[:20]
    cache = os.path.join(folder, "rounds", ".thumbs")
    out = os.path.join(cache, f"{key}.jpg")
    if os.path.isfile(out):
        return out
    try:
        from PIL import Image
        with Image.open(full) as im:
            if im.width <= w:
                return None
            im.thumbnail((w, w * 8))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            os.makedirs(cache, exist_ok=True)
            tmp = out + f".{os.getpid()}.tmp"
            im.save(tmp, "JPEG", quality=82, optimize=True)
            os.replace(tmp, out)
            return out
    except Exception:  # noqa: BLE001 -- not an image Pillow reads: the original it is
        return None


@router.get("/projects/{project_id}/competitions/{slug}/evidence")
def read_evidence(project_id: str, slug: str, path: str = "", w: int = 0, app: Party = Depends(party)):
    """One image from the competition's folder, by its path relative to it (as the
    leaderboard's `evidence` lists it). Nothing outside the folder, and images only. With
    `w`, a JPEG thumbnail at most that wide (for a grid: a phone need not decode a
    1260×1560 contact sheet to draw it 330 px wide)."""
    folder = os.path.realpath(_folder(app, project_id, slug))
    if not path or "\x00" in path or os.path.isabs(path) or path.startswith("~"):
        raise HTTPException(404, "no such file")
    full = os.path.realpath(os.path.join(folder, path))
    if not full.startswith(folder + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, "no such file")
    kind = IMAGE_TYPES.get(os.path.splitext(full)[1].lower())
    if not kind:
        raise HTTPException(404, "not an image")
    if w > 0:
        thumb = thumbnail(folder, full, w)
        if thumb:
            return FileResponse(thumb, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
    return FileResponse(full, media_type=kind, headers={"Cache-Control": "private, max-age=300"})
