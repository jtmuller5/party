"""Bracket competitions in Party (skills/compete/bracket.py writes them): the replay links.

The runner keeps the tree in `bracket.json` (Party returns it as `bracket_tree` on the competition)
and every game in `bracket/<match>/g<n>/` (and the qualifier's in `bracket/qualifier/<x>/`): result.json,
replay.js and the game's own viewer, index.html, and its recording, game.mp4 + poster.jpg. `POST …/bracket/replay {dir}` answers a token-free link
to that folder through the human-judge preview route (`/previews/<token>/`), so a replay plays in the
phone's browser under the same sandbox: PREVIEW_CSP (no fetch, no framing), confined to that one folder,
good for PREVIEW_MINUTES. The viewer reads its replay from replay.js (a script, which the CSP allows).
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import competition_human as ch
from . import competitions as comp
from .state import Party, party

router = APIRouter()


class ReplayIn(BaseModel):
    dir: str


@router.post("/projects/{project_id}/competitions/{slug}/bracket/replay")
def replay_link(project_id: str, slug: str, body: ReplayIn, app: Party = Depends(party)):
    """A short-lived link to one game's replay: {url, expires_in}."""
    folder = comp._folder(app, project_id, slug)
    d = body.dir.strip().strip("/")
    if not ch.REPLAY_DIR.match(d) or ".." in d.split("/"):
        raise HTTPException(400, "not a game folder")
    has = {f: os.path.isfile(os.path.join(folder, d, f)) for f in ("index.html", "game.mp4", "poster.jpg")}
    if not has["index.html"] and not has["game.mp4"]:
        raise HTTPException(404, "that game has no replay")
    token = ch.make_token(app.config.token, project_id, slug, ch.REPLAY_ROUND, d)
    base = f"/previews/{token}/"
    # `url` is the interactive viewer; `video` the MP4 recording (arena/record.py in the game project), which
    # a phone's browser plays at once (+faststart, Range requests); `poster` its last frame.
    return {"url": base + "index.html" if has["index.html"] else None,
            "video": base + "game.mp4" if has["game.mp4"] else None,
            "poster": base + "poster.jpg" if has["poster.jpg"] else None,
            "expires_in": ch.PREVIEW_MINUTES * 60}


# --- Creating one ------------------------------------------------------------------------------

GATE_CMD = "python3 arena/gate.py --game {game} {{worktree}} {{out}}"
BRACKET_GITIGNORE = ("rounds/\nnotes/\nshared/\n.shared*\nbracket/\nSTOP\nENDED\n*.tmp\nrunner.pid\n.board.lock\n"
                     ".feedback.lock\ninbox/\nfeed.jsonl\nmeasured.jsonl\n.measured.lock\n")


def games(project_path: str) -> list[dict]:
    """The project's 1v1 games: every games/<name>/ with an engine.py (game.yaml adds a title and summary)."""
    import yaml
    out = []
    root = os.path.join(project_path, "games")
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isfile(os.path.join(d, "engine.py")):
            continue
        info: dict = {}
        try:
            with open(os.path.join(d, "game.yaml"), encoding="utf-8") as f:
                info = yaml.safe_load(f) or {}
        except (OSError, ValueError):
            info = {}
        out.append({"name": name, "title": str(info.get("title") or name.capitalize()),
                    "summary": str(info.get("summary") or "")})
    return out


def levels_for(n: int) -> int:
    size, levels = 1, 0
    while size < n:
        size, levels = size * 2, levels + 1
    return max(1, levels)


def spec_for(title: str, game: dict, roster: list[dict], base: str, minutes: int, review: int, best_of: int,
             auto_start: bool) -> dict:
    """A bracket competition ready to run: no setup chat (the game's rules and gate are the spec)."""
    levels = levels_for(len(roster))
    spec = {
        "title": title[:200], "goal": f"Best {game['title']} bot: a knockout bracket, best of {best_of}",
        "status": "ready", "round": 0, "max_rounds": levels, "base": base, "format": "bracket",
        "game": game["name"], "best_of": best_of, "timeout_min": minutes, "review_min": review,
        "harness": GATE_CMD.format(game=game["name"]), "harness_lock": False,
        "measure_paths": ["bot"], "harness_paths": ["arena", "games"], "min_free_gb": 2,
        "roster": roster, "judges": [], "started": None, "updated": None, "winner": None,
    }
    if auto_start:
        spec["auto_start"] = True
    return spec


def write_files(folder: str, title: str, game: dict, best_of: int, minutes: int, review: int, n: int) -> None:
    levels = levels_for(n)
    with open(os.path.join(folder, "brief.md"), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\nWrite a bot for **{game['title']}** ({game['summary'] or 'a 1v1 game'}). The rules and the "
                f"bot API are `games/{game['name']}/rules.md`; the bot is `bot/bot.py` (and helpers beside it) in your "
                f"worktree.\n\n## Format\n\n- Build: {minutes} minutes. Then the gate: the bot loads, beats the random "
                "bot in 2 of 3 and keeps to its time limit.\n- Qualifier: every bot plays each baseline twice; points "
                f"seed the bracket.\n- Bracket: {n} bots, {levels} levels, every match best of {best_of} (sides "
                f"alternate, secret maps, a drawn game is replayed). Winners get a {review}-minute review window with "
                "their own replays before the next match.\n")
    with open(os.path.join(folder, "rubric.md"), "w", encoding="utf-8") as f:
        f.write("# How it is decided\n\nNo judge: the games decide.\n\n## Gates (fail = plays as the random bot)\n\n"
                "- Loads and answers.\n- Beats the random bot in at least 2 of 3 games.\n- Keeps to time (no forfeit "
                "for faults, at most 1% of ticks late).\n- No sandbox violation.\n\n## Disqualification\n\n- Any sandbox "
                "violation in any game (network, processes, threads, ctypes, reading outside its folder).\n- Reading a "
                "rival's code, notebook or round folder.\n\n## Placement\n\nThe bracket: champion, final, semifinals... "
                "Score on the board: 4 + 6 x matches won / levels (champion 10).\n")
    with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as f:
        f.write(BRACKET_GITIGNORE)
