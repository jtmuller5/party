"""Creating, starting and stopping a project's competitions from Party.

CREATE scaffolds `.party/competitions/<slug>/` as `compete.py init` does, with the spec
filled in from the form and `status: setup`, writes what to build and how to judge it into
`brief.md` and `rubric.md` as drafts, and starts a chat in the project that finishes the
setup with the compete skill (a full brief, a weighted rubric with DQ gates, a harness
built, tested and committed), then sets `status: ready`. The chat's id is kept in the
yaml (`setup_chat`), so the board can link to it until then.

START runs the skill's runner (`skills/compete/compete.py run <project> <slug>`, in this
repository) fully detached (its own session, output appended to `rounds/run.log`), and
keeps its pid in `runner.pid`. A runner is alive while that pid is a live compete.py for
this competition; one started by hand is found by its command line. STOP touches `STOP`,
which the runner reads after each round. ADD A ROUND raises `max_rounds`, which the runner
reads again every round.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import chats as chatmod
from . import competitions as comp
from .state import Party, party

router = APIRouter()

RUNNER = Path(__file__).resolve().parents[2] / "skills" / "compete" / "compete.py"
CLAUDE_ALIASES = ("opus", "sonnet", "fable", "haiku")
LABELS = ("P1", "P2", "P3", "P4")


# --- Which models can compete and judge -----------------------------------------------

def _gateway_models(gateway: str) -> list[dict]:
    gateway = (gateway or "").rstrip("/")
    if not gateway:
        return []
    try:
        with urllib.request.urlopen(gateway + "/models", timeout=4) as r:
            return json.loads(r.read()).get("models") or []
    except Exception:  # noqa: BLE001 -- the gateway is down: Claude's models only
        return []


def options(gateway: str) -> dict:
    """Competitors: Claude through its CLI (`kind: claude`, the CLI's alias) and every
    local or role model on the gateway (`kind: gateway`, its id). Judges: Claude only (they
    must read images)."""
    claude = [{"kind": "claude", "model": a, "label": f"Claude {a.capitalize()}"} for a in CLAUDE_ALIASES]
    local = []
    for m in _gateway_models(gateway):
        mid = str(m.get("id") or "")
        if m.get("kind") == "cli" and mid.startswith("claude:"):
            alias = mid.split(":", 1)[1]
            if alias in CLAUDE_ALIASES:
                for c in claude:
                    if c["model"] == alias and m.get("label"):
                        c["label"] = str(m["label"])
        elif m.get("kind") == "openai" and mid:
            local.append({"kind": "gateway", "model": mid, "label": str(m.get("label") or mid)})
    return {"competitors": claude + local, "judges": [{"model": c["model"], "label": c["label"]} for c in claude],
            "defaults": {"judge": "fable", "rounds": 3, "target": 9.0, "minutes": 60}}


@router.get("/projects/{project_id}/competitions-options")
def read_options(project_id: str, app: Party = Depends(party)):
    comp._project_path(app, project_id)
    return options(app.config.gateway)


# --- Create ------------------------------------------------------------------------------

class Competitor(BaseModel):
    kind: str
    model: str


class CompetitionIn(BaseModel):
    title: str
    build: str = Field("", description="what to build")
    judge_by: str = Field("", description="how to judge it, in your words")
    competitors: list[Competitor]
    judge: str = "fable"
    rounds: int = 3
    target: float = 9.0
    minutes: int = 60


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].strip("-")
    return s or "competition"


def _git_branch(path: str) -> str:
    try:
        out = subprocess.run(["git", "-C", path, "branch", "--show-current"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or "main"
    except (OSError, subprocess.SubprocessError):
        return "main"


def _write_yaml(folder: str, spec: dict) -> None:
    tmp = os.path.join(folder, "competition.yaml.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True))
    os.replace(tmp, os.path.join(folder, "competition.yaml"))


def setup_prompt(slug: str, skill: str) -> str:
    return "\n".join([
        f"Use the compete skill ({skill}) to finish setting up competition `{slug}` in this project"
        f" (`.party/competitions/{slug}/`):",
        "",
        "1. Turn the draft in brief.md into a full brief: goal, scope (which files), what done looks like,"
        " and what must not change.",
        "2. Turn the draft criteria in rubric.md into a weighted rubric: hard DQ gates, and axes whose"
        " weights sum to 10 (keep about 1 of 10 for Contribution, which the runner counts).",
        "3. Build, test and commit a harness that turns one worktree into the evidence the judges need for"
        " this task (screenshots, metrics, test output) in an output folder. Run it once on the current code.",
        "4. Set `harness:` (with {worktree}, {out} and {port} as needed) and `status: ready` in"
        " competition.yaml. Edit it with a YAML library, never sed.",
        "",
        "Do not start the competition. When it is set up, tell me it is ready to start (it starts from Party).",
    ])


@router.post("/projects/{project_id}/competitions")
def create_competition(project_id: str, body: CompetitionIn, app: Party = Depends(party)):
    """Scaffold a competition from the form and start the chat that finishes its setup."""
    project_path = comp._project_path(app, project_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "give it a title")
    if not 2 <= len(body.competitors) <= 4:
        raise HTTPException(400, "pick 2 to 4 competitors")
    allowed = {(c["kind"], c["model"]) for c in options(app.config.gateway)["competitors"]}
    roster = []
    for label, c in zip(LABELS, body.competitors):
        if c.kind == "claude" and c.model not in CLAUDE_ALIASES:
            raise HTTPException(400, f"{c.model} is not a Claude model")
        if c.kind == "gateway" and (c.kind, c.model) not in allowed:
            raise HTTPException(400, f"{c.model} is not on the gateway's list")
        if c.kind not in ("claude", "gateway"):
            raise HTTPException(400, "kind must be claude or gateway")
        roster.append({"label": label, "kind": c.kind, "model": c.model})
    if body.judge not in CLAUDE_ALIASES:
        raise HTTPException(400, "the judge must be a Claude model")
    rounds = max(1, min(20, int(body.rounds)))
    target = max(1.0, min(10.0, float(body.target)))
    minutes = max(5, min(600, int(body.minutes)))

    root = comp._root(project_path)
    os.makedirs(root, exist_ok=True)
    base = slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(root, slug)):
        slug, n = f"{base}-{n}", n + 1
    folder = os.path.join(root, slug)
    os.makedirs(folder)
    build = body.build.strip()
    judge_by = body.judge_by.strip()
    goal = " ".join(build.split())[:160] if build else ""
    spec = {
        "title": title[:200], "goal": goal, "status": "setup", "round": 0, "max_rounds": rounds,
        "target": target, "base": _git_branch(project_path), "harness": "", "timeout_min": minutes,
        "roster": roster,
        "judges": [{"name": body.judge.capitalize(), "model": body.judge, "focus": judge_by[:500] or "everything"}],
        "started": None, "updated": None, "winner": None,
    }
    _write_yaml(folder, spec)
    with open(os.path.join(folder, "brief.md"), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n## What to build (draft, to be finished during setup)\n\n{build or '(not given)'}\n")
    with open(os.path.join(folder, "rubric.md"), "w", encoding="utf-8") as f:
        f.write(f"# Rubric (draft, to be finished during setup)\n\n## How to judge it\n\n{judge_by or '(not given)'}\n")
    with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as f:
        f.write("rounds/\nSTOP\n*.tmp\nrunner.pid\n.board.lock\n.feedback.lock\n")

    chat_id = None
    try:
        chat_id = chatmod.create_chat(chatmod.ChatIn(project_id=project_id, text=setup_prompt(slug, str(RUNNER.parent))),
                                      app)["id"]
    except HTTPException:
        chat_id = None
    if chat_id:
        spec["setup_chat"] = chat_id
        _write_yaml(folder, spec)
    return {"slug": slug, "setup_chat": chat_id}


# --- The runner ---------------------------------------------------------------------------

def _cmdline(pid: int) -> list[str]:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [p.decode(errors="replace") for p in f.read().split(b"\0") if p]
    except OSError:
        return []


def _is_runner(argv: list[str], project_path: str, slug: str) -> bool:
    if not any(a.endswith("compete.py") for a in argv) or "run" not in argv or not argv or argv[-1] != slug:
        return False
    proj = os.path.realpath(project_path)
    return any(os.path.realpath(os.path.expanduser(a)) == proj for a in argv)


def runner_pid(project_path: str, folder: str, slug: str) -> Optional[int]:
    """The live runner for this competition: the pid in runner.pid, else any compete.py
    run for it (one started by hand). None when there is none."""
    try:
        pid = int(Path(folder, "runner.pid").read_text().strip())
        if _is_runner(_cmdline(pid), project_path, slug):
            return pid
    except (OSError, ValueError):
        pass
    try:
        for name in os.listdir("/proc"):
            if name.isdigit() and _is_runner(_cmdline(int(name)), project_path, slug):
                return int(name)
    except OSError:
        pass
    return None


def runner_argv(project_path: str, slug: str) -> list[str]:
    return [shutil.which("python3") or sys.executable, str(RUNNER), "run", project_path, slug]


def _env(app: Party) -> dict:
    env = dict(os.environ)
    if app.config.gateway:
        env["COMPETE_GATEWAY"] = app.config.gateway.rstrip("/")
    return env


@router.post("/projects/{project_id}/competitions/{slug}/start")
def start(project_id: str, slug: str, app: Party = Depends(party)):
    project_path = comp._project_path(app, project_id)
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    status = str(spec.get("status") or "setup")
    if status == "setup":
        raise HTTPException(409, "it is still being set up: start it once its status is ready")
    if status == "done" and comp._int(spec.get("round")) >= comp._int(spec.get("max_rounds")):
        raise HTTPException(409, "it is done: add a round first (or keep going)")
    if runner_pid(project_path, folder, slug):
        raise HTTPException(409, "a runner is already running for this competition")
    if not str(spec.get("harness") or "").strip():
        raise HTTPException(409, "it has no harness yet: finish the setup first")
    os.makedirs(os.path.join(folder, "rounds"), exist_ok=True)
    try:
        os.unlink(os.path.join(folder, "STOP"))
    except OSError:
        pass
    log = open(os.path.join(folder, "rounds", "run.log"), "ab")
    try:
        log.write(f"\n--- started from Party at {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n".encode())
        log.flush()
        proc = subprocess.Popen(runner_argv(project_path, slug), cwd=project_path, env=_env(app),
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    finally:
        log.close()
    Path(folder, "runner.pid").write_text(f"{proc.pid}\n")
    return {"started": True, "pid": proc.pid}


@router.post("/projects/{project_id}/competitions/{slug}/stop")
def stop(project_id: str, slug: str, app: Party = Depends(party)):
    """Stop after this round: the runner checks for STOP after each round."""
    folder = comp._folder(app, project_id, slug)
    Path(folder, "STOP").touch()
    return {"stopping": True}


@router.post("/projects/{project_id}/competitions/{slug}/add-round")
def add_round(project_id: str, slug: str, app: Party = Depends(party)):
    """One more round: `max_rounds` + 1 (the runner reads it again every round)."""
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not spec:
        raise HTTPException(409, "its competition.yaml does not read: fix it first")
    spec["max_rounds"] = comp._int(spec.get("max_rounds")) + 1
    _write_yaml(folder, spec)
    return {"max_rounds": spec["max_rounds"]}


def runner_state(app: Party, project_path: str, folder: str, slug: str) -> dict:
    pid = runner_pid(project_path, folder, slug)
    return {"alive": pid is not None, "pid": pid, "stopping": os.path.exists(os.path.join(folder, "STOP"))}


class KeepGoingIn(BaseModel):
    rounds: int = 1


@router.post("/projects/{project_id}/competitions/{slug}/keep-going")
def keep_going(project_id: str, slug: str, body: KeepGoingIn, app: Party = Depends(party)):
    """More rounds for a finished (or stopped) competition, started at once: `max_rounds` goes
    up by `rounds` and the runner carries on from the next round, on the same branches, with
    each competitor's last verdict and your feedback in its prompt."""
    project_path = comp._project_path(app, project_id)
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not spec or str(spec.get("status") or "setup") == "setup":
        raise HTTPException(409, "it is still being set up")
    if runner_pid(project_path, folder, slug):
        raise HTTPException(409, "a runner is already running for this competition")
    n = max(1, min(10, int(body.rounds)))
    spec["max_rounds"] = max(comp._int(spec.get("max_rounds")), comp._int(spec.get("round"))) + n
    _write_yaml(folder, spec)
    got = start(project_id, slug, app)
    return {**got, "max_rounds": spec["max_rounds"]}


def winner_entry(folder: str, spec: dict) -> Optional[dict]:
    """The winning entry: the spec's winner on the board, else the best entry not disqualified."""
    board = comp._leaderboard(folder)
    if not board:
        return None
    entries = comp._ranked(board)
    w = str(spec.get("winner") or "")
    hit = next((e for e in entries if w and e.get("label") == w), None)
    return hit or next((e for e in entries if not e.get("dq")), None)


def ship_prompt(entry: dict, base: str, slug: str) -> str:
    branch = entry.get("branch") or f"compete/{slug}/{str(entry.get('label', '')).lower()}"
    return "\n".join([
        f"Open a pull request from {branch} to {base} for the {slug} competition's winning entry"
        f" ({entry.get('label')}, {entry.get('model')}, {comp._num(entry.get('score')) or 0:.2f} / 10,"
        f" commit {entry.get('sha') or 'its latest'}).",
        f"Put the leaderboard (.party/competitions/{slug}/leaderboard.json) and the judge's verdict"
        f" (.party/competitions/{slug}/rounds/<last round>/{entry.get('label')}/judge.json) in the description.",
        "Follow the project's shipping rules; don't merge without my approval.",
    ])


@router.post("/projects/{project_id}/competitions/{slug}/ship-winner")
def ship_winner(project_id: str, slug: str, app: Party = Depends(party)):
    """A chat in the project that opens a pull request from the winner's branch."""
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    entry = winner_entry(folder, spec)
    if entry is None:
        raise HTTPException(409, "there is no entry to ship: nothing scored, or every entry disqualified")
    text = ship_prompt(entry, str(spec.get("base") or "main"), slug)
    chat = chatmod.create_chat(chatmod.ChatIn(project_id=project_id, text=text), app)
    return {"chat_id": chat["id"], "branch": entry.get("branch"), "label": entry.get("label")}
