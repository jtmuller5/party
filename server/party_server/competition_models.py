"""How each model does across every competition: who beats whom, round by round.

THE UNIT IS ONE ENTRY IN ONE JUDGED ROUND: a row of a competition's leaderboard `history`
(`round`, `label`, `score`, `dq`, and since 2026-12-07 `model` and `kind`). An older row
without a model gets the one its label had then: the roster's model now, walked back
through the `config` events ("model local → claude:sonnet from round 4"). A model is
`<kind>/<model>`: claude/opus, codex/luna, antigravity/pro, gateway/local:qwen.

BEAT % is the main number: in each round, the share of the other entries it outscored
(a tie counts half; a DQ scores 0), averaged over its rounds. In a ROLLING competition
(each competitor at its own pace, so round numbers are per competitor) an entry is compared
with every other competitor's latest entry judged up to the same moment (its `ts`), and its
rank is among those. It does not depend on how a
rubric spreads its scores, which the average score does. Rank, wins (rounds ranked first;
competitions won), DQ rate, and improvement (rounds where it beat its own previous round in
that competition) come with it.

COST comes from each entry's own log (`rounds/<n>/<label>/agent.log`): every run ends in a
`result` line with its tokens, whichever CLI or gateway served it. Minutes are the round's
`start` to `submitted` events for that label.
"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from . import competition_logs, competition_traces
from . import competitions as comp
from .state import Party, party

router = APIRouter()

CONFIG = re.compile(r"model (\S+) → (\S+) from round (\d+)")
PREFIX_KINDS = (("claude:", "claude"), ("codex:", "codex"), ("gemini:", "antigravity"), ("agy:", "antigravity"))


def split_name(name: str) -> tuple[str, str]:
    """A name as config events write it (claude:opus, codex:luna, gemini:pro, or a gateway id)."""
    for prefix, kind in PREFIX_KINDS:
        if name.startswith(prefix):
            return kind, name[len(prefix):]
    return "gateway", name


def model_at(spec: dict, events: list[dict], label: str, rnd: int) -> tuple[str, str]:
    """(kind, model) a label played round `rnd` with: the roster's now, walked back through
    its config events, latest first."""
    who = next((r for r in comp._roster(spec) if r["label"] == label), None)
    kind, model = (who["kind"] or "claude", who["model"]) if who else ("", "")
    changes = []
    for e in events:
        if e.get("kind") == "config" and str(e.get("who")) == label:
            m = CONFIG.search(str(e.get("text") or ""))
            if m:
                changes.append((int(m.group(3)), m.group(1), m.group(2)))
    for from_round, before, _after in sorted(changes, reverse=True):
        if rnd < from_round and before != "?":
            kind, model = split_name(before)
    return kind, model


def _when(e: dict) -> float:
    return comp._iso_seconds(str(e.get("ts") or ""))


def entries(app: Party, project: str = "", slug: str = "", since: float = 0.0) -> list[dict]:
    """Every judged entry of every competition (or one project's, or one competition's)."""
    from .projects import all_projects
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    out = []
    for p in projects:
        if project and p["id"] != project:
            continue
        root = comp._root(p["path"])
        try:
            slugs = sorted(os.listdir(root))
        except OSError:
            continue
        for s in slugs:
            folder = os.path.join(root, s)
            if (slug and s != slug) or not comp.SLUG.match(s) or not os.path.isdir(folder):
                continue
            board = comp._leaderboard(folder)
            if not board or not board.get("history"):
                continue
            spec = comp._spec(folder)
            events = comp._events(folder, keep=100000)
            # The archive's manifest, where there is one: its model, tokens and minutes per entry.
            archived = competition_traces.manifest(p["path"], s)
            scored_at: dict[int, float] = {}
            for e in events:
                if e.get("kind") == "scored":
                    r = comp._int(e.get("round"))
                    scored_at[r] = max(scored_at.get(r, 0.0), _when(e))
            for h in board["history"]:
                label = str(h.get("label") or "")
                rnd = comp._int(h.get("round"))
                if not label or rnd <= 0:
                    continue
                ended = scored_at.get(rnd) or comp._iso_seconds(str(board.get("updated") or ""))
                if since and ended and ended < since:
                    continue
                row = archived.get((rnd, label))
                if row and row.get("model"):
                    kind, model = str(row.get("kind") or "claude"), str(row["model"])
                elif h.get("model"):
                    kind = str(h.get("kind") or model_at(spec, events, label, rnd)[0] or "claude")
                    model = str(h["model"])
                else:
                    kind, model = model_at(spec, events, label, rnd)
                if not model:
                    continue
                if row:
                    tokens, minutes = row.get("tokens"), row.get("minutes")
                else:
                    start = next((_when(e) for e in events if e.get("kind") == "start" and str(e.get("who")) == label
                                  and comp._int(e.get("round")) == rnd), 0.0)
                    done = next((_when(e) for e in events if e.get("kind") == "submitted" and str(e.get("who")) == label
                                 and comp._int(e.get("round")) == rnd), 0.0)
                    tokens = competition_logs.usage(os.path.join(folder, "rounds", str(rnd), label, "agent.log"))
                    minutes = round((done - start) / 60, 1) if start and done > start else None
                out.append({
                    "project_id": p["id"], "project_name": p["name"], "slug": s, "title": str(spec.get("title") or s),
                    "round": rnd, "label": label, "kind": kind, "model": model, "key": f"{kind}/{model}",
                    "score": 0.0 if h.get("dq") else float(comp._num(h.get("score")) or 0.0), "dq": bool(h.get("dq")),
                    "ended": ended or None, "minutes": minutes,
                    "tokens": tokens,
                    "rolling": bool(spec.get("rolling")),
                    # An arena round (skills/compete/arena.py): its average place and points, and its win rate.
                    "arena": ({k: h.get(k) for k in ("avg_place", "avg_points", "win_rate", "games", "wins")}
                              if h.get("judge") == "arena" else None),
                    # Scored by a person's slider (skills/compete/human.py) or by a model.
                    "judge": "human" if (h.get("judge") or (row or {}).get("judge")) == "human" else "llm", "ts": comp._iso_seconds(str(h.get("ts") or "")) or None,
                    "won_competition": str(spec.get("status")) == "done" and str(spec.get("winner") or "") == label
                    and rnd == max(comp._int(x.get("round")) for x in board["history"] if str(x.get("label")) == label),
                })
    _rank(out)
    return out


def _compare(r: dict, others: list[dict]) -> None:
    r["entries"] = len(others) + 1
    r["rank"] = 1 + sum(1 for o in others if o["score"] > r["score"])
    r["beat"] = (sum(1.0 if r["score"] > o["score"] else 0.5 if r["score"] == o["score"] else 0.0 for o in others)
                 / len(others)) if others else None


def _rank(rows: list[dict]) -> None:
    """Each entry's rank, beat share and improvement within its competition's round (rolling:
    against the others' latest entries judged up to the same moment)."""
    rounds: dict[tuple, list[dict]] = defaultdict(list)
    rolling: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("rolling") and r.get("ts"):
            rolling[(r["project_id"], r["slug"])].append(r)
        else:
            rounds[(r["project_id"], r["slug"], r["round"])].append(r)
    for comp_rows in rolling.values():
        for r in comp_rows:
            latest: dict[str, dict] = {}
            for o in comp_rows:
                if o["label"] != r["label"] and o["ts"] <= r["ts"]:
                    if o["label"] not in latest or o["ts"] >= latest[o["label"]]["ts"]:
                        latest[o["label"]] = o
            _compare(r, list(latest.values()))
    for group in rounds.values():
        for r in group:
            others = [o for o in group if o is not r]
            r["entries"] = len(group)
            r["rank"] = 1 + sum(1 for o in others if o["score"] > r["score"])
            r["beat"] = (sum(1.0 if r["score"] > o["score"] else 0.5 if r["score"] == o["score"] else 0.0 for o in others)
                         / len(others)) if others else None
    by_label: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        by_label[(r["project_id"], r["slug"], r["label"])].append(r)
    for seq in by_label.values():
        seq.sort(key=lambda x: x["round"])
        for prev, cur in zip(seq, seq[1:]):
            cur["improved"] = cur["score"] > prev["score"]


def _labels(app: Party) -> dict[str, dict]:
    """Labels and provider groups for model keys, as the competitor picker shows them."""
    from .competition_control import options
    out = {}
    try:
        for c in options(app.config.gateway)["competitors"]:
            out[f"{c['kind']}/{c['model']}"] = {"label": c["label"], "group": c.get("group") or ""}
    except Exception:  # noqa: BLE001
        pass
    return out


GROUPS = {"claude": "Claude", "codex": "Codex", "antigravity": "Gemini", "gateway": "Local"}


def summarise(rows: list[dict], labels: dict[str, dict]) -> list[dict]:
    models: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        models[r["key"]].append(r)
    out = []
    for key, rs in models.items():
        kind, model = key.split("/", 1)
        beats = [r["beat"] for r in rs if r["beat"] is not None]
        improved = [r["improved"] for r in rs if "improved" in r]
        tok = [r["tokens"] for r in rs if r["tokens"]]
        mins = [r["minutes"] for r in rs if r["minutes"] is not None]
        comps: dict[tuple, dict] = {}
        for r in sorted(rs, key=lambda x: (x["project_id"], x["slug"], x["round"])):
            c = comps.setdefault((r["project_id"], r["slug"]), {
                "project_id": r["project_id"], "project_name": r["project_name"], "slug": r["slug"], "title": r["title"],
                "won": False, "rounds": [], "judge": r.get("judge", "llm")})
            c["won"] = c["won"] or r["won_competition"]
            c["rounds"].append({"round": r["round"], "label": r["label"], "score": r["score"], "dq": r["dq"],
                                "rank": r["rank"], "entries": r["entries"], "beat": r["beat"], "ended": r["ended"],
                                "tokens": r["tokens"], "minutes": r["minutes"], "judge": r.get("judge", "llm"),
                                "arena": r.get("arena")})
        info = labels.get(key, {})
        ar = [r["arena"] for r in rs if r.get("arena") and r["arena"].get("games")]
        ar_games = sum(int(a["games"]) for a in ar)
        out.append({
            "key": key, "kind": kind, "model": model, "label": info.get("label") or model,
            "group": info.get("group") or GROUPS.get(kind, ""),
            "rounds": len(rs), "competitions": len(comps),
            # Arena rounds (free-for-alls): place, points and win rate over their games.
            "arena": {"rounds": len(ar), "games": ar_games,
                      "avg_place": round(sum((a["avg_place"] or 0) * a["games"] for a in ar) / ar_games, 2),
                      "avg_points": round(sum((a["avg_points"] or 0) * a["games"] for a in ar) / ar_games, 2),
                      "win_rate": round(sum(int(a.get("wins") or 0) for a in ar) / ar_games, 3)} if ar_games else None,
            "beat": round(sum(beats) / len(beats), 4) if beats else None,
            "avg_rank": round(sum(r["rank"] for r in rs) / len(rs), 2),
            # Over the rounds it was not disqualified in; with DQs as 0 beside it.
            "avg_score": round(sum(r["score"] for r in rs if not r["dq"]) / max(1, sum(1 for r in rs if not r["dq"])), 2)
            if any(not r["dq"] for r in rs) else None,
            "avg_score_with_dqs": round(sum(r["score"] for r in rs) / len(rs), 2),
            "best_score": max(r["score"] for r in rs),
            "wins": sum(1 for r in rs if r["rank"] == 1 and r["entries"] > 1 and not r["dq"]),
            "competitions_won": sum(1 for c in comps.values() if c["won"]),
            "dqs": sum(1 for r in rs if r["dq"]),
            "dq_rate": round(sum(1 for r in rs if r["dq"]) / len(rs), 4),
            "improvement": round(sum(improved) / len(improved), 4) if improved else None,
            "tokens_per_round": {
                "prompt": round(sum(t["prompt_tokens"] for t in tok) / len(tok)) if tok else None,
                "completion": round(sum(t["completion_tokens"] for t in tok) / len(tok)) if tok else None,
                "rounds_measured": len(tok)},
            "minutes_per_round": round(sum(mins) / len(mins), 1) if mins else None,
            "per_competition": list(comps.values()),
        })
    out.sort(key=lambda m: (-(m["beat"] if m["beat"] is not None else -1), -m["rounds"]))
    return out


def _since(v: str) -> float:
    if not v:
        return 0.0
    try:
        return float(v)
    except ValueError:
        return comp._iso_seconds(v if "T" in v else v + "T00:00:00Z")


@router.get("/competitions/models")
def models(since: str = "", project: str = "", slug: str = "", app: Party = Depends(party)):
    """Each model's record over every competition (or those `since` a date, in a `project`,
    or one competition by `slug`), best beat % first."""
    rows = entries(app, project, slug, _since(since))
    return {"models": summarise(rows, _labels(app)), "rounds": len({(r["project_id"], r["slug"], r["round"]) for r in rows}),
            "competitions": len({(r["project_id"], r["slug"]) for r in rows}),
            "note": "Rubrics differ between competitions: compare beat % (who outscored whom) before average scores.",
            "traces": str(competition_traces.traces_root())}


@router.get("/competitions/models/head-to-head")
def head_to_head(a: str, b: str, since: str = "", project: str = "", slug: str = "", app: Party = Depends(party)):
    """In every round both models played (in the same competition), how often each beat the
    other. `a` and `b` are model keys (claude/opus, gateway/local:qwen)."""
    if a == b:
        raise HTTPException(400, "pick two different models")
    rows = entries(app, project, slug, _since(since))
    rounds: dict[tuple, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        rounds[(r["project_id"], r["slug"], r["round"])][r["key"]].append(r)
    a_wins = b_wins = ties = 0
    meetings = []
    for (pid, s, rnd), by in sorted(rounds.items()):
        if a not in by or b not in by:
            continue
        for ra in by[a]:
            for rb in by[b]:
                res = "a" if ra["score"] > rb["score"] else "b" if rb["score"] > ra["score"] else "tie"
                a_wins += res == "a"
                b_wins += res == "b"
                ties += res == "tie"
                meetings.append({"project_id": pid, "slug": s, "title": ra["title"], "round": rnd,
                                 "a": {"label": ra["label"], "score": ra["score"], "dq": ra["dq"]},
                                 "b": {"label": rb["label"], "score": rb["score"], "dq": rb["dq"]}, "winner": res})
    n = a_wins + b_wins + ties
    return {"a": a, "b": b, "meetings": n, "a_wins": a_wins, "b_wins": b_wins, "ties": ties,
            "a_share": round((a_wins + ties / 2) / n, 4) if n else None, "rounds": meetings}
