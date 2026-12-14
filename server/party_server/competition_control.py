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
reads again every round. A BRACKET's rounds are its levels: for it, Keep going and Add a round
raise `max_seasons` instead (a new season: everyone reviews, then a new bracket; bracket.py).
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import contextmanager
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
AGENT_KINDS = ("codex", "antigravity")
CLAUDE_ALIASES = ("opus", "sonnet", "fable", "haiku")
MAX_COMPETITORS = 12
LABELS = tuple(f"P{i}" for i in range(1, MAX_COMPETITORS + 1))
# The judge choice for a person scoring every entry with a slider (skills/compete/human.py).
HUMAN = "human"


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


# Other vendors' agent CLIs the runner drives (skills/compete/agents.py): the gateway's ids
# for them, and the families each CLI knows when no gateway lists them.
AGENT_PREFIXES = {"codex:": "codex", "gemini:": "antigravity", "agy:": "antigravity"}
AGENT_DEFAULTS = {"codex": ("codex", ("sol", "astra", "terra", "luna"), "GPT {} · Codex"),
                  "antigravity": ("agy", ("pro", "flash"), "Gemini {} · Antigravity")}
GROUPS = {"claude": "Claude", "codex": "Codex", "antigravity": "Gemini", "gateway": "Local"}


def options(gateway: str) -> dict:
    """Competitors, grouped by provider as the gateway lists them: Claude through its CLI
    (`kind: claude`, the CLI's alias), OpenAI's Codex CLI (`kind: codex`, a family such as
    `sol`), Google's Antigravity CLI (`kind: antigravity`, `pro` or `flash`), each on its own
    plan login, and every local model the gateway lists as served (`kind: gateway`, its id).
    Judges: Claude only (they must read images)."""
    claude = [{"kind": "claude", "model": a, "label": f"Claude {a.capitalize()}", "group": "Claude"} for a in CLAUDE_ALIASES]
    agents: list[dict] = []
    local = []
    for m in _gateway_models(gateway):
        mid = str(m.get("id") or "")
        if m.get("kind") == "cli" and mid.startswith("claude:"):
            alias = mid.split(":", 1)[1]
            if alias in CLAUDE_ALIASES:
                for c in claude:
                    if c["model"] == alias and m.get("label"):
                        c["label"] = str(m["label"])
        # One row per model: a role (swarm, role:fast) reaches a server already on the list
        # as `local:*`, and a model its machine is not serving cannot compete.
        elif m.get("kind") == "cli" and any(mid.startswith(p) for p in AGENT_PREFIXES):
            prefix = next(p for p in AGENT_PREFIXES if mid.startswith(p))
            kind = AGENT_PREFIXES[prefix]
            family = mid[len(prefix):]
            if family and not any(a["kind"] == kind and a["model"] == family for a in agents):
                agents.append({"kind": kind, "model": family, "label": str(m.get("label") or mid), "group": GROUPS[kind]})
        elif m.get("kind") == "openai" and mid and m.get("provider") != "role" and not m.get("unavailable"):
            local.append({"kind": "gateway", "model": mid, "label": str(m.get("label") or mid),
                          "context": int(m["context"]) if m.get("context") else None, "group": "Local"})
    # No gateway to list them: the CLIs this machine has, at their usual families.
    for kind, (binary, families, label) in AGENT_DEFAULTS.items():
        if not any(a["kind"] == kind for a in agents) and shutil.which(binary):
            agents += [{"kind": kind, "model": f, "label": label.format(f.capitalize()), "group": GROUPS[kind]} for f in families]
    agents.sort(key=lambda a: (a["kind"] != "codex", 0))
    return {"competitors": claude + agents + local, "judges": [{"model": c["model"], "label": c["label"]} for c in claude]
            + [{"model": HUMAN, "label": "Me (I'll rank them)"}],
            "defaults": {"judge": "fable", "rounds": 3, "target": 9.0, "minutes": 60}}


@router.get("/projects/{project_id}/competitions-options")
def read_options(project_id: str, app: Party = Depends(party)):
    from . import competition_bracket as cb
    path = comp._project_path(app, project_id)
    # `games`: the project's games (games/<name>/), for a bracket or arena competition; `max_players`
    # above 2 means it has a free-for-all (an arena).
    return {**options(app.config.gateway), "games": cb.games(path)}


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
    best_ball: bool = False
    auto_start: bool = True
    rolling: bool = False
    # A researcher maps the idea space before round 1 and each competitor starts from a
    # different approach on the map (the compete skill's research.py).
    research: bool = False
    # The researcher, picked from the gateway's list like a competitor.
    research_model: str = "opus"
    research_kind: str = "claude"
    # `bracket`: the competitors write bots for a 1v1 game in the project's games/<game>/, and the bots
    # play a knockout bracket (competition_bracket.py, the compete skill's bracket.py). No judge.
    # `arena`: the same bots, but every game is a free-for-all of all of them, `games_per_round` games a
    # round for `rounds` rounds, a review window for everyone between rounds (the skill's arena.py).
    format: str = "standard"
    game: str = ""
    best_of: int = 3
    review_minutes: int = 30
    games_per_round: int = 4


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


def setup_prompt(slug: str, skill: str, human: bool = False) -> str:
    if human:
        return human_setup_prompt(slug, skill)
    return "\n".join([
        f"Use the compete skill ({skill}) to finish setting up competition `{slug}` in this project"
        f" (`.party/competitions/{slug}/`):",
        "",
        "1. Turn the draft in brief.md into a full brief: goal, scope (which files), what done looks like,"
        " and what must not change.",
        "2. Turn the draft criteria in rubric.md into a weighted rubric: hard DQ gates (always including"
        " \"the gain comes from gaming the benchmark rather than doing the task better\"), and axes whose"
        " weights sum to 10 (keep 0.5 of 10 for Contribution, which the runner counts). Then write the same"
        " axes into competition.yaml as `axes: {<axis name>: <weight>}` (Contribution included), the exact"
        " names the judges will score under: the runner weighs by these names.",
        "3. Build, test and commit a harness that turns one worktree into the evidence the judges need for"
        " this task (screenshots, metrics, test output) in an output folder. Run it once on the current code."
        " Make it resistant to gaming (the compete skill's \"Anti-gaming\" section): fresh, unpredictable inputs"
        " every run (no repeated prompts, no inputs or seeds a competitor can predict or key on), held-out"
        " checks the entry cannot see, correctness gates next to every speed or score metric, and the"
        " measurement code outside the competitor's reach.",
        "3b. Red-team it before it goes live: list the cheapest ways an entry could raise the score without"
        " really doing the task better (caching or replaying answers, special-casing the bench's inputs,"
        " lowering quality, editing the meter, exploiting timing or seeds), and for each one either make the"
        " harness detect it or write it into rubric.md as a named DQ. Put the list in the brief's"
        " \"Out of bounds\" section so competitors know.",
        "4. Set `harness:` (with {worktree}, {out} and {port} as needed) and `status: ready` in"
        " competition.yaml. Edit it with a YAML library, never sed.",
        "",
        "Do not start the competition yourself. When everything is ready, set status: ready; the competition"
        " starts on its own (if auto_start is off, it waits for Start in Party). Then tell me it is ready.",
    ])


def human_setup_prompt(slug: str, skill: str) -> str:
    """The setup for a competition the owner judges themselves (skills/compete/human.py)."""
    return "\n".join([
        f"Use the compete skill ({skill}) to finish setting up competition `{slug}` in this project"
        f" (`.party/competitions/{slug}/`). It is judged by ME, by taste, with a 0-10 slider per entry"
        " (judges: kind human): read the skill's \"Human judge\" section first.",
        "",
        "1. Turn the draft in brief.md into a full brief: goal, scope, what done looks like, what must not"
        " change, and an \"Out of bounds\" section. If what I asked for is genuinely unclear, ask me with the"
        " party skill (party-ask) rather than guessing, and say in the brief what I answered.",
        "2. rubric.md: the hard DQ gates (pass/fail) and what I will look for. No weighted axes: the score is"
        " my slider (competition.yaml already has `axes: {Overall: 10}`; leave it).",
        "3. Build, test and commit a harness that turns one worktree into evidence in its output folder:"
        " the entry built to `<out>/site/` (index.html plus assets, the live page I open), 2-3 screenshots"
        " (and a short recording if it helps) taken with Playwright, and gates: the page loads offline with"
        " no console errors while served by `python3 <skill>/human.py serve <site> <port>` (Party's preview"
        " headers, connect-src 'none'), the site stays under a size cap, and any accuracy check the task"
        " needs (a DQ only when blatantly wrong; taste is mine). A failed gate exits non-zero (a DQ).",
        "4. Red-team it: the cheapest ways to look good without doing the task, each detected or named as a DQ.",
        "5. Set `harness:` (with {worktree}, {out} and {port}) and `status: ready` in competition.yaml. Edit it"
        " with a YAML library, never sed.",
        "",
        "Do not start the competition yourself. When everything is ready, set status: ready; the competition"
        " starts on its own (if auto_start is off, it waits for Start in Party). Then tell me it is ready.",
    ])


@router.post("/projects/{project_id}/competitions")
def create_competition(project_id: str, body: CompetitionIn, app: Party = Depends(party)):
    """Scaffold a competition from the form and start the chat that finishes its setup."""
    project_path = comp._project_path(app, project_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "give it a title")
    if not 2 <= len(body.competitors) <= len(LABELS):
        raise HTTPException(400, f"pick 2 to {len(LABELS)} competitors")
    allowed = {(c["kind"], c["model"]) for c in options(app.config.gateway)["competitors"]}
    roster = []
    for label, c in zip(LABELS, body.competitors):
        if c.kind == "claude" and c.model not in CLAUDE_ALIASES:
            raise HTTPException(400, f"{c.model} is not a Claude model")
        if c.kind == "gateway" and (c.kind, c.model) not in allowed:
            raise HTTPException(400, f"{c.model} is not on the gateway's list")
        if c.kind in AGENT_KINDS and (c.kind, c.model) not in allowed:
            raise HTTPException(400, f"{c.kind}:{c.model} is not offered here")
        if c.kind not in ("claude", "gateway", *AGENT_KINDS):
            raise HTTPException(400, "kind must be claude, codex, antigravity or gateway")
        roster.append({"label": label, "kind": c.kind, "model": c.model})
    if body.format == "bracket":
        return _create_bracket(project_path, title, body, roster)
    if body.format == "arena":
        return _create_arena(project_path, title, body, roster)
    if body.format not in ("standard", ""):
        raise HTTPException(400, "format must be standard, bracket or arena")
    human = body.judge == HUMAN
    if not human and body.judge not in CLAUDE_ALIASES:
        raise HTTPException(400, "the judge must be a Claude model, or human")
    if human and body.rolling:
        raise HTTPException(400, "a human judge needs synchronous rounds: turn rolling rounds off")
    if body.research and (body.research_kind not in ("claude", "gateway", *AGENT_KINDS) or not body.research_model.strip()):
        raise HTTPException(400, "the researcher: kind must be claude, codex, antigravity or gateway, with a model")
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
        "judges": ([{"name": "Me", "kind": "human", "focus": judge_by[:500] or "everything"}] if human else
                   [{"name": body.judge.capitalize(), "model": body.judge, "focus": judge_by[:500] or "everything"}]),
        "started": None, "updated": None, "winner": None,
    }
    if human:
        spec["axes"] = {"Overall": 10.0}   # the slider is the score (human.py)
    if body.best_ball:
        spec["best_ball"] = True
    if body.auto_start:
        spec["auto_start"] = True
    if body.rolling:
        spec["rolling"] = True
    if body.research:
        spec["research"] = True
        spec["research_model"] = body.research_model.strip()
        spec["research_kind"] = body.research_kind
    _write_yaml(folder, spec)
    with open(os.path.join(folder, "brief.md"), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n## What to build (draft, to be finished during setup)\n\n{build or '(not given)'}\n")
    with open(os.path.join(folder, "rubric.md"), "w", encoding="utf-8") as f:
        f.write(f"# Rubric (draft, to be finished during setup)\n\n## How to judge it\n\n{judge_by or '(not given)'}\n")
    with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as f:
        f.write("rounds/\nSTOP\nENDED\n*.tmp\nrunner.pid\n.board.lock\n.feedback.lock\n")

    chat_id = None
    try:
        chat_id = chatmod.create_chat(chatmod.ChatIn(project_id=project_id, text=setup_prompt(slug, str(RUNNER.parent), human)),
                                      app)["id"]
    except HTTPException:
        chat_id = None
    if chat_id:
        spec["setup_chat"] = chat_id
        _write_yaml(folder, spec)
    return {"slug": slug, "setup_chat": chat_id}


def _create_bracket(project_path: str, title: str, body: CompetitionIn, roster: list[dict]) -> dict:
    from . import competition_bracket as cb
    game = next((g for g in cb.games(project_path) if g["name"] == body.game), None)
    if not game:
        raise HTTPException(400, f"no game {body.game!r} in this project's games/ folder")
    if body.rolling:
        raise HTTPException(400, "a bracket runs its own phases: turn rolling rounds off")
    best_of = int(body.best_of)
    if best_of not in (1, 3, 5, 7):
        raise HTTPException(400, "best of 1, 3, 5 or 7")
    minutes = max(5, min(600, int(body.minutes)))
    review = max(5, min(240, int(body.review_minutes)))
    root = comp._root(project_path)
    os.makedirs(root, exist_ok=True)
    base = slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(root, slug)):
        slug, n = f"{base}-{n}", n + 1
    folder = os.path.join(root, slug)
    os.makedirs(folder)
    _write_yaml(folder, cb.spec_for(title, game, roster, _git_branch(project_path), minutes, review, best_of,
                                    body.auto_start))
    cb.write_files(folder, title, game, best_of, minutes, review, len(roster))
    return {"slug": slug, "setup_chat": None}


def fresh(app: Party, project_id: str, slug: str) -> dict:
    """The competition as the board reads it, after a change: the app replaces its copy at
    once instead of waiting for its next poll."""
    return comp.read_competition(project_id, slug, app)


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


def _user_bus() -> bool:
    """A user systemd to ask for a scope: its bus socket in XDG_RUNTIME_DIR."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.exists(os.path.join(run, "bus"))


def scope_unit(project_path: str, slug: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"compete-{Path(project_path).name}-{slug}-{int(time.time())}")
    return name[:200]


def spawn_argv(project_path: str, slug: str) -> tuple[list[str], Optional[str]]:
    """How to start a runner so that RESTARTING THE SERVER NEVER STOPS A COMPETITION
    (2026-12-07: a restart of party.service killed two runners, which lived in its cgroup;
    setsid does not leave a cgroup). With a user systemd, the runner gets its own transient
    scope: systemd-run moves itself into it and then becomes the runner (same pid). Else
    (macOS, no user bus) the plain spawn, and the scope is None."""
    argv = runner_argv(project_path, slug)
    sr = shutil.which("systemd-run")
    if sys.platform.startswith("linux") and sr and _user_bus():
        unit = scope_unit(project_path, slug)
        return [sr, "--user", "--scope", "--quiet", "--collect", f"--unit={unit}", "--", *argv], unit
    return argv, None


def _env(app: Party) -> dict:
    env = dict(os.environ)
    if app.config.gateway:
        env["COMPETE_GATEWAY"] = app.config.gateway.rstrip("/")
    return env


@router.post("/projects/{project_id}/competitions/{slug}/start")
def start(project_id: str, slug: str, app: Party = Depends(party)):
    got = start_runner(app, project_id, slug)
    return {**got, "competition": fresh(app, project_id, slug)}


def start_runner(app: Party, project_id: str, slug: str) -> dict:
    """Start the competition's runner (the Start button, and auto-start). Raises
    HTTPException(409) when it cannot start."""
    project_path = comp._project_path(app, project_id)
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    status = str(spec.get("status") or "setup")
    if status == "setup":
        raise HTTPException(409, "it is still being set up: start it once its status is ready")
    if ended(folder) is not None or status == "ended":
        raise HTTPException(409, "it was ended: keep going to start it again")
    if status == "done" and comp._format(spec) == "bracket":
        if comp._int(spec.get("season"), 1) >= comp._int(spec.get("max_seasons"), 1):
            raise HTTPException(409, "it is done: add a season first (or keep going)")
    elif status == "done" and comp._int(spec.get("round")) >= comp._int(spec.get("max_rounds")):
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
    # Running from now: a poll before the runner's first write must not show it finished.
    with _roster_lock(folder):
        spec = comp._spec(folder)
        spec["status"] = "running"
        spec.pop("winner", None)
        _write_yaml(folder, spec)
    log = open(os.path.join(folder, "rounds", "run.log"), "ab")
    try:
        log.write(f"\n--- started from Party at {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n".encode())
        log.flush()
        argv, unit = spawn_argv(project_path, slug)
        env = _env(app)
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")

        def spawn(a):
            return subprocess.Popen(a, cwd=project_path, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        proc = spawn(argv)
        note = None
        if unit:
            # systemd-run that cannot make the scope exits at once: then the plain spawn.
            try:
                if proc.wait(timeout=1.5) != 0:
                    unit, note = None, "systemd-run could not make a scope: started inside the server's cgroup"
                    proc = spawn(runner_argv(project_path, slug))
            except subprocess.TimeoutExpired:
                pass
        else:
            note = "no user systemd here: the runner stops if the server's service is restarted"
    finally:
        log.close()
    Path(folder, "runner.pid").write_text(f"{proc.pid}\n")
    return {"started": True, "pid": proc.pid, "scope": unit, "note": note}


@router.post("/projects/{project_id}/competitions/{slug}/stop")
def stop(project_id: str, slug: str, app: Party = Depends(party)):
    """Stop after this round: the runner checks for STOP after each round."""
    folder = comp._folder(app, project_id, slug)
    Path(folder, "STOP").touch()
    return {"stopping": True, "competition": fresh(app, project_id, slug)}


# --- End: stop it now and mark it finished ------------------------------------------------------

def ended(folder: str) -> Optional[dict]:
    """The ENDED marker ({"at", "reason", "by"}), or None. Ended is final, like done: nothing
    starts it again until Keep going clears it."""
    path = os.path.join(folder, "ENDED")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _scope_of(pid: int) -> Optional[str]:
    """The systemd scope a runner lives in (`compete-….scope`), from its cgroup."""
    try:
        with open(f"/proc/{pid}/cgroup", encoding="utf-8") as f:
            for line in f:
                name = line.strip().rsplit("/", 1)[-1]
                if name.startswith("compete-") and name.endswith(".scope"):
                    return name
    except OSError:
        pass
    return None


def _scopes(project_path: str, slug: str) -> list[str]:
    """This competition's live runner scopes: `compete-<project>-<slug>-<time>.scope` exactly,
    so another competition whose slug starts the same (foo, foo-bar) never matches."""
    stem = scope_unit(project_path, slug).rsplit("-", 1)[0]
    pat = re.compile(re.escape(stem) + r"-\d+\.scope$")
    sc = shutil.which("systemctl")
    if not sc or not _user_bus():
        return []
    try:
        out = subprocess.run([sc, "--user", "list-units", "--type=scope", "--plain", "--no-legend", "compete-*"],
                             capture_output=True, text=True, timeout=10, env=_systemctl_env()).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [w[0] for w in (line.split() for line in out.splitlines()) if w and pat.match(w[0])]


def _systemctl_env() -> dict:
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return env


def _stop_scope(unit: str) -> bool:
    sc = shutil.which("systemctl")
    if not sc:
        return False
    try:
        return subprocess.run([sc, "--user", "stop", unit], capture_output=True, timeout=KILL_GRACE + 20,
                              env=_systemctl_env()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _ancestors() -> set[int]:
    """This server and the processes above it: never signalled."""
    out, pid = set(), os.getpid()
    while pid > 1 and pid not in out:
        out.add(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return out


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def competition_processes(project_path: str, folder: str, slug: str, labels) -> list[int]:
    """Every process working for this competition and no other: the runner, the competitors'
    builds and harness runs (their cwd, or an argument, is one of its worktrees), and judges
    and self-checks working in its folder. Matched by exact paths, so `foo` never takes
    `foo-bar`'s processes."""
    roots = [os.path.realpath(worktree(project_path, slug, lab)) for lab in labels]
    home = os.path.realpath(folder)
    runner = runner_pid(project_path, folder, slug)
    skip = _ancestors()
    out = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in skip:
            continue
        pid = int(name)
        if pid == runner:
            out.append(pid)
            continue
        try:
            cwd = os.path.realpath(os.readlink(f"/proc/{name}/cwd"))
        except OSError:
            continue
        argv = _cmdline(pid)
        if any(_inside(cwd, r) for r in roots) or _inside(cwd, home):
            out.append(pid)
        elif any(a.startswith("/") and any(_inside(os.path.normpath(a), r) for r in roots) for a in argv):
            out.append(pid)
    return out


def stop_all(pids: list[int]) -> None:
    """SIGTERM every process (its group when it leads one, else it and its descendants), wait
    once for all of them, then SIGKILL what is left."""
    def signal_one(pid: int, sig) -> None:
        try:
            if os.getpgid(pid) == pid:
                os.killpg(pid, sig)
                return
        except OSError:
            pass
        for p in _tree(pid):
            try:
                os.kill(p, sig)
            except OSError:
                pass
    for pid in pids:
        signal_one(pid, signal.SIGTERM)
    deadline = time.time() + KILL_GRACE
    while time.time() < deadline:
        if all(not os.path.exists(f"/proc/{p}") or _zombie(p) for p in pids):
            return
        time.sleep(0.2)
    for pid in pids:
        if os.path.exists(f"/proc/{pid}") and not _zombie(pid):
            signal_one(pid, signal.SIGKILL)


def _drop_notifications(project_id: str, slug: str) -> int:
    """Take the competition's "ready to judge" rows out of For you."""
    try:
        from .loops import loop_notify
    except ImportError:
        return 0
    if loop_notify._db is None:
        return 0
    from contextlib import closing
    with closing(loop_notify._db()) as conn:
        n = conn.execute("DELETE FROM loop_notifications WHERE loop_id LIKE ? ESCAPE '\\'",
                         ("competition:" + f"{project_id}:{slug}:".replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",)).rowcount
        conn.commit()
    return n


class EndIn(BaseModel):
    reason: str = Field(default="ended by the owner", max_length=500)


@router.post("/projects/{project_id}/competitions/{slug}/end")
def end(project_id: str, slug: str, body: Optional[EndIn] = None, app: Party = Depends(party)):
    """End the competition now and mark it finished (`status: ended`): every build in progress
    is stopped and not judged, the runner is stopped, and the board and everything judged so
    far are kept. Safe to call again, and on one that is already stopped or done. Keep going
    starts it again (and clears ENDED)."""
    project_path = comp._project_path(app, project_id)
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not spec:
        raise HTTPException(409, "its competition.yaml does not read: fix it first")
    if str(spec.get("status") or "setup") == "setup":
        raise HTTPException(409, "it is still being set up: there is nothing to end")
    reason = (body.reason if body else "").strip() or "ended by the owner"
    was = ended(folder)
    if was is not None and str(spec.get("status")) == "ended" and not runner_pid(project_path, folder, slug):
        return {"ended": True, "already": True, "stopped": [], "competition": fresh(app, project_id, slug)}
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rnd = comp._int(spec.get("round"))
    marker = os.path.join(folder, "ENDED")
    if was is None:
        tmp = marker + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": at, "reason": reason, "by": "owner", "round": rnd,
                       "status_before": str(spec.get("status") or "")}, f)
        os.replace(tmp, marker)
    Path(folder, "STOP").touch()
    # A BAIL for each build in progress (a runner that is still alive hands in and stops at
    # once); taken away again below, so a later Keep going builds the round afresh.
    labels = set(LABELS) | {str(r.get("label")) for r in (spec.get("roster") or []) if isinstance(r, dict) and r.get("label")}
    events = comp._events(folder, keep=5000)
    bails = []
    for lab in sorted(labels):
        if comp._state_of(events, rnd, lab)["state"] == "building":
            out = Path(folder, "rounds", str(rnd), lab)
            out.mkdir(parents=True, exist_ok=True)
            if not (out / "BAIL").exists():
                (out / "BAIL").write_text(at + "\n")
                bails.append(out / "BAIL")
    # The runner first (its scope takes its whole cgroup with it), then whatever is left.
    runner = runner_pid(project_path, folder, slug)
    scopes = set(_scopes(project_path, slug))
    if runner and _scope_of(runner):
        scopes.add(_scope_of(runner))
    for unit in sorted(scopes):
        _stop_scope(unit)
    runner = runner_pid(project_path, folder, slug)
    if runner:
        stop_all([runner])
    left = competition_processes(project_path, folder, slug, labels)
    if left:
        stop_all(left)
    for b in bails:
        try:
            b.unlink()
        except OSError:
            pass
    # A human-judged round's notification goes, and comes back once if it is resumed.
    try:
        os.unlink(os.path.join(folder, "rounds", str(rnd), "notified"))
    except OSError:
        pass
    _drop_notifications(project_id, slug)
    with _roster_lock(folder):
        spec = comp._spec(folder)
        spec["status"] = "ended"
        spec["ended"] = {"at": (was or {}).get("at") or at, "reason": (was or {}).get("reason") or reason, "round": rnd}
        _write_yaml(folder, spec)
    if was is None:
        _event(folder, rnd, "ended", "owner", reason)
    stopped = sorted(set(left) | ({runner} if runner else set()))
    return {"ended": True, "already": was is not None, "stopped": stopped, "scopes": sorted(scopes),
            "competition": fresh(app, project_id, slug)}


@router.post("/projects/{project_id}/competitions/{slug}/add-round")
def add_round(project_id: str, slug: str, app: Party = Depends(party)):
    """One more round: `max_rounds` + 1 (the runner reads it again every round). A bracket's rounds are its
    levels, so for a bracket this adds a SEASON: `max_seasons` + 1 (skills/compete/bracket.py)."""
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not spec:
        raise HTTPException(409, "its competition.yaml does not read: fix it first")
    if comp._format(spec) == "bracket":
        spec["max_seasons"] = max(comp._int(spec.get("max_seasons"), 1), comp._int(spec.get("season"), 1)) + 1
        _write_yaml(folder, spec)
        return {"max_seasons": spec["max_seasons"], "max_rounds": spec.get("max_rounds"),
                "competition": fresh(app, project_id, slug)}
    spec["max_rounds"] = comp._int(spec.get("max_rounds")) + 1
    _write_yaml(folder, spec)
    return {"max_rounds": spec["max_rounds"], "competition": fresh(app, project_id, slug)}


def runner_state(app: Party, project_path: str, folder: str, slug: str) -> dict:
    pid = runner_pid(project_path, folder, slug)
    return {"alive": pid is not None, "pid": pid, "stopping": os.path.exists(os.path.join(folder, "STOP"))}


class KeepGoingIn(BaseModel):
    rounds: int = 1                       # a bracket: seasons
    review_min: Optional[int] = None      # a bracket: the review between seasons (`season_review_min`)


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
    # Ended is final until now: Keep going takes it back.
    try:
        os.unlink(os.path.join(folder, "ENDED"))
    except OSError:
        pass
    spec.pop("ended", None)
    if str(spec.get("status")) == "ended":
        spec["status"] = "stopped"
    if comp._format(spec) == "bracket":
        # A bracket ends with its champion: more of it is more SEASONS (a whole new bracket each, everyone
        # reviewing first). Its rounds are its levels, so max_rounds goes back to that.
        if body.review_min is not None:
            if not 5 <= body.review_min <= 240:
                raise HTTPException(400, "the review between seasons must be between 5 and 240 minutes")
            spec["season_review_min"] = int(body.review_min)
        b = comp._bracket(folder) or {}
        if comp._int(b.get("levels")):
            spec["max_rounds"] = comp._int(b.get("levels"))
        # Stopped or ended mid-season: carry on with it. Finished (a champion): n more seasons.
        more = n if b.get("champion") or not b else 0
        spec["max_seasons"] = max(comp._int(spec.get("max_seasons"), 1), comp._int(spec.get("season"), 1)) + more
        _write_yaml(folder, spec)
        got = start(project_id, slug, app)
        return {**got, "max_seasons": spec["max_seasons"], "max_rounds": spec.get("max_rounds")}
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
        # Ship it now (Joe, 2026-12-07: "Most of the time these are for my own personal projects,
        # and so everything should ship immediately"), unless the project's own docs say otherwise.
        "Then merge it and ship it right away, following the project's own release and deploy steps"
        " (its CLAUDE.md, .party/DEPLOY.md or README), and say what went out. Don't wait for my approval,"
        " unless the project's own instructions say a merge or a release needs it: then stop and ask.",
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
    # Remembered, so the board can show the outcome as handled (and the chat a tap away).
    shipping = {"chat": chat["id"], "label": entry.get("label"), "sha": entry.get("sha"),
                "branch": entry.get("branch"), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with _roster_lock(folder):
        spec = comp._spec(folder)
        if spec:
            spec["shipping"] = shipping
            _write_yaml(folder, spec)
    return {"chat_id": chat["id"], "branch": entry.get("branch"), "label": entry.get("label"),
            "shipping": shipping, "competition": fresh(app, project_id, slug)}


# --- The roster, mid-competition -------------------------------------------------------------



@contextmanager
def _roster_lock(folder: str):
    with open(os.path.join(folder, ".roster.lock"), "a") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def _event(folder: str, rnd: int, kind: str, who: str, text: str) -> None:
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "round": rnd,
                       "kind": kind, "who": who, "text": text})
    with open(os.path.join(folder, "events.jsonl"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def next_round(spec: dict) -> int:
    """The first round a roster change reaches: the runner reads the roster when a round starts,
    so a change made now counts from the round after the current one (round 1 before any)."""
    return comp._int(spec.get("round")) + 1


def _choice(model: str, gateway: str) -> dict:
    """A model id from the picker as a roster entry's kind and model, with the gateway's limits."""
    m = (model or "").strip()
    alias = m.split(":", 1)[1] if m.startswith("claude:") else m
    if alias in CLAUDE_ALIASES:
        return {"kind": "claude", "model": alias}
    for prefix, kind in AGENT_PREFIXES.items():
        if m.startswith(prefix):
            family = m[len(prefix):]
            if any(o["kind"] == kind and o["model"] == family for o in options(gateway)["competitors"]):
                return {"kind": kind, "model": family}
            raise HTTPException(400, f"{m} is not offered here")
    for g in _gateway_models(gateway):
        if g.get("kind") == "openai" and g.get("id") == m:
            out = {"kind": "gateway", "model": m}
            if g.get("context"):
                out["context"] = int(g["context"])
            if g.get("max_output"):
                out["max_output"] = int(g["max_output"])
            return out
    raise HTTPException(400, f"{m or 'that'} is neither a Claude model nor on the gateway's list")


class JoinIn(BaseModel):
    model: str
    lean: Optional[bool] = None
    context: Optional[int] = None
    max_output: Optional[int] = None


@router.post("/projects/{project_id}/competitions/{slug}/roster")
def add_competitor(project_id: str, slug: str, body: JoinIn, app: Party = Depends(party)):
    """One more competitor, from the next round: the next free label, the model's kind, and
    (for a gateway model) the gateway's context and output limits unless given."""
    folder = comp._folder(app, project_id, slug)
    entry = _choice(body.model, app.config.gateway)
    if body.context:
        entry["context"] = int(body.context)
    if body.max_output:
        entry["max_output"] = int(body.max_output)
    lean = body.lean if body.lean is not None else (entry["kind"] == "gateway" and int(entry.get("context") or 10**9) <= 65536)
    if lean:
        entry["lean"] = True
    with _roster_lock(folder):
        spec = comp._spec(folder)
        if not spec:
            raise HTTPException(409, "its competition.yaml does not read: fix it first")
        roster = spec.get("roster") if isinstance(spec.get("roster"), list) else []
        labels = [str(r.get("label")) for r in roster if isinstance(r, dict)]
        if len(labels) != len(set(labels)):
            raise HTTPException(409, "the roster has duplicate labels: fix competition.yaml first")
        if len([r for r in roster if isinstance(r, dict) and not r.get("dq")]) >= MAX_COMPETITORS:
            raise HTTPException(409, f"it already has {MAX_COMPETITORS} competitors")
        n = 1
        while f"P{n}" in labels:
            n += 1
        label = f"P{n}"
        fmt = comp._format(spec)
        if fmt == "arena":
            most = _arena_max_players(folder, spec)
            playing = [r for r in roster if isinstance(r, dict) and not r.get("benched")]
            if most and len(playing) >= most:
                raise HTTPException(409, f"its game takes at most {most} players: bench one first")
        # When it plays: a bracket's roster changes apply at the next season, an arena's at the next round
        # boundary, anything else's at the next round (comp.join_note says which, in words).
        note = comp.join_note(folder, spec)
        new = {"label": label, **entry}
        if fmt == "bracket":
            if comp._bracket(folder):
                new["joined_season"] = note["season"]
        elif comp._int(spec.get("round")) > 0 or (fmt == "arena" and comp._arena(folder)):
            new["joined"] = note["round"]
        spec["roster"] = roster + [new]
        _write_yaml(folder, spec)
        text = f"{entry['kind']}:{entry['model']} {note['when']}" + (f". {note['wait']}" if note.get("wait") else "")
        _event(folder, comp._int(spec.get("round")), "joined", label, text)
    return {**new, "joins": note["round"], "joins_season": note["season"], "joins_text": note["when"],
            "wait": note.get("wait"), "competition": fresh(app, project_id, slug)}


def _arena_max_players(folder, spec: dict) -> int:
    """The most players the arena's game takes (game.yaml `players: [2, N]`), 0 if it does not say."""
    try:
        project = Path(folder).parents[2]
        g = yaml.safe_load((project / "games" / str(spec.get("game")) / "game.yaml").read_text()) or {}
        players = g.get("players")
        return int(players[-1]) if isinstance(players, list) and players else 0
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        return 0


class CompetitorPatch(BaseModel):
    benched: Optional[bool] = None
    model: Optional[str] = None
    lean: Optional[bool] = None
    context: Optional[int] = None
    max_output: Optional[int] = None


def _name(entry: dict) -> str:
    kind = entry.get("kind")
    if kind == "gateway":
        return entry["model"]
    return f"{'gemini' if kind == 'antigravity' else kind or 'claude'}:{entry['model']}"


@router.patch("/projects/{project_id}/competitions/{slug}/roster/{label}")
def configure(project_id: str, slug: str, label: str, body: CompetitorPatch, app: Party = Depends(party)):
    """Change a competitor from the next round: its model (the label, branch and history stay;
    the new model carries on from the branch as it stands), lean mode, its limits, or sit it
    out / bring it back. Each change is an event: `config` for its setup, `benched` or
    `unbenched` for sitting out."""
    folder = comp._folder(app, project_id, slug)
    with _roster_lock(folder):
        spec = comp._spec(folder)
        roster = spec.get("roster") if isinstance(spec.get("roster"), list) else []
        hit = next((r for r in roster if isinstance(r, dict) and str(r.get("label")) == label), None)
        if hit is None:
            raise HTTPException(404, "no such competitor")
        if hit.get("dq"):
            raise HTTPException(409, f"{label} is disqualified for good")
        rnd = next_round(spec)
        # Where the change lands: the next season for a bracket, the next round boundary for an arena.
        note = comp.join_note(folder, spec)
        when = note["from"]
        changes = []
        before = dict(hit)
        if body.model is not None:
            got = _choice(body.model, app.config.gateway)
            if (got["kind"], got["model"]) != (hit.get("kind"), hit.get("model")):
                for k in ("kind", "model", "context", "max_output"):
                    hit.pop(k, None)
                hit.update(got)
                if got["kind"] != "gateway":
                    hit.pop("lean", None)
                changes.append(f"model {_name(before) if before.get('model') else '?'} → {_name(hit)}")
        if hit.get("kind") == "gateway":
            for key in ("context", "max_output"):
                v = getattr(body, key)
                if v is not None:
                    if not 1024 <= int(v) <= 2_000_000:
                        raise HTTPException(400, f"{key} must be between 1024 and 2000000")
                    prev = hit.get(key)
                    if int(v) != prev:
                        hit[key] = int(v)
                        changes.append(f"{key.replace('_', ' ')} {prev or 'default'} → {int(v)}")
        if body.lean is not None and hit.get("kind") == "gateway" and bool(hit.get("lean")) != body.lean:
            if body.lean:
                hit["lean"] = True
            else:
                hit.pop("lean", None)
            changes.append("lean on" if body.lean else "lean off")
        bench_event = None
        if body.benched is not None and bool(hit.get("benched")) != body.benched:
            active = [r for r in roster if isinstance(r, dict) and not r.get("benched") and not r.get("dq")]
            if body.benched and len(active) <= 2:
                raise HTTPException(409, "at least two competitors must keep playing")
            if body.benched:
                hit["benched"] = True
            else:
                hit.pop("benched", None)
            bench_event = ("benched", f"sits out from {when}") if body.benched else ("unbenched", f"is back from {when}")
        if changes or bench_event:
            _write_yaml(folder, spec)
        now_rnd = comp._int(spec.get("round"))
        if changes:
            _event(folder, now_rnd, "config", label, f"{'; '.join(changes)} from {when}")
        if bench_event:
            _event(folder, now_rnd, bench_event[0], label, bench_event[1])
    return {"competition": fresh(app, project_id, slug),
            "label": label, "benched": bool(hit.get("benched")), "from": rnd if (changes or bench_event) else None,
            "from_text": when if (changes or bench_event) else None,
            "changes": changes, "entry": hit}


# --- Competition settings and best ball ---------------------------------------------------------

class SettingsPatch(BaseModel):
    best_ball: Optional[bool] = None
    rolling: Optional[bool] = None
    timeout_min: Optional[int] = None
    target: Optional[float] = None
    max_rounds: Optional[int] = None
    max_seasons: Optional[int] = None           # a bracket: how many seasons (skills/compete/bracket.py)
    season_review_min: Optional[int] = None     # a bracket: the review between seasons
    board_mode: Optional[str] = None             # categories | feed | broadcast (skills/compete/feed.py)
    selfchecks_per_build: Optional[int] = None   # 0: unlimited


@router.patch("/projects/{project_id}/competitions/{slug}")
def settings(project_id: str, slug: str, body: SettingsPatch, app: Party = Depends(party)):
    """Minutes per round, target, rounds and best ball, each from the next round (the runner
    reads them when a round starts). A `settings` event lists what changed."""
    folder = comp._folder(app, project_id, slug)
    with _roster_lock(folder):
        spec = comp._spec(folder)
        if not spec:
            raise HTTPException(409, "its competition.yaml does not read: fix it first")
        changes = []
        if body.timeout_min is not None:
            if not 10 <= body.timeout_min <= 240:
                raise HTTPException(400, "minutes per round must be between 10 and 240")
            if body.timeout_min != comp._int(spec.get("timeout_min"), 60):
                changes.append(f"minutes per round {comp._int(spec.get('timeout_min'), 60)} → {body.timeout_min}")
                spec["timeout_min"] = body.timeout_min
        if body.target is not None:
            if not 1 <= body.target <= 10:
                raise HTTPException(400, "the target must be between 1 and 10")
            if body.target != comp._num(spec.get("target")):
                changes.append(f"target {comp._num(spec.get('target'))} → {body.target:g}")
                spec["target"] = float(body.target)
        bracket = comp._format(spec) == "bracket"
        if body.max_rounds is not None and bracket and body.max_rounds != comp._int(spec.get("max_rounds")):
            raise HTTPException(400, "a bracket's rounds are its levels: set its seasons instead")
        if body.max_seasons is not None:
            if not bracket:
                raise HTTPException(400, "only a bracket has seasons")
            low = max(1, comp._int(spec.get("season"), 1))
            if not low <= body.max_seasons <= 50:
                raise HTTPException(400, f"seasons must be between {low} (played so far) and 50")
            if body.max_seasons != comp._int(spec.get("max_seasons"), 1):
                changes.append(f"seasons {comp._int(spec.get('max_seasons'), 1)} → {body.max_seasons}")
                spec["max_seasons"] = body.max_seasons
        if body.season_review_min is not None:
            if not bracket:
                raise HTTPException(400, "only a bracket has seasons")
            if not 5 <= body.season_review_min <= 240:
                raise HTTPException(400, "the review between seasons must be between 5 and 240 minutes")
            if body.season_review_min != comp._int(spec.get("season_review_min")):
                changes.append(f"review between seasons → {body.season_review_min} min")
                spec["season_review_min"] = body.season_review_min
        if body.max_rounds is not None:
            low = max(1, comp._int(spec.get("round")))
            if not low <= body.max_rounds <= 50:
                raise HTTPException(400, f"rounds must be between {low} (played so far) and 50")
            if body.max_rounds != comp._int(spec.get("max_rounds")):
                changes.append(f"rounds {comp._int(spec.get('max_rounds'))} → {body.max_rounds}")
                spec["max_rounds"] = body.max_rounds
        if body.best_ball is not None and bool(spec.get("best_ball")) != body.best_ball:
            changes.append("best ball on" if body.best_ball else "best ball off")
            if body.best_ball:
                spec["best_ball"] = True
            else:
                spec.pop("best_ball", None)
        if body.rolling and comp.human_judged(spec):
            raise HTTPException(400, "a human judge needs synchronous rounds: rolling rounds stay off")
        if body.rolling and str(spec.get("format") or "").lower() in ("bracket", "arena"):
            raise HTTPException(400, f"a{'n' if str(spec.get('format')).lower() == 'arena' else ''} "
                                     f"{str(spec.get('format')).lower()} runs its own rounds: rolling rounds stay off")
        if body.rolling is not None and bool(spec.get("rolling")) != body.rolling:
            # The runner picks its loop when it starts, so a running one would mix the two.
            if str(spec.get("status")) in ("running", "judging", "awaiting_judge"):
                raise HTTPException(409, "stop the competition before switching rolling rounds")
            changes.append("rolling rounds on" if body.rolling else "rolling rounds off")
            if body.rolling:
                spec["rolling"] = True
            else:
                spec.pop("rolling", None)
        if body.board_mode is not None:
            mode = body.board_mode.strip().lower()
            if mode not in ("categories", "feed", "broadcast"):
                raise HTTPException(400, "the board mode is categories, feed or broadcast")
            if mode != str(spec.get("board_mode") or "categories"):
                changes.append(f"board {spec.get('board_mode') or 'categories'} → {mode}")
                if mode == "categories":
                    spec.pop("board_mode", None)
                else:
                    spec["board_mode"] = mode
        if body.selfchecks_per_build is not None:
            n = body.selfchecks_per_build
            if not 0 <= n <= 20:
                raise HTTPException(400, "self-checks per build must be between 0 (unlimited) and 20")
            have = spec.get("selfchecks_per_build")
            if (n or None) != have:
                changes.append(f"self-checks per build {have or 'unlimited'} → {n or 'unlimited'}")
                if n:
                    spec["selfchecks_per_build"] = n
                else:
                    spec.pop("selfchecks_per_build", None)
        if changes:
            _write_yaml(folder, spec)
            _event(folder, comp._int(spec.get("round")), "settings", "you", f"{'; '.join(changes)} from round {next_round(spec)}")
    return {"competition": fresh(app, project_id, slug), "changes": changes, "best_ball": bool(spec.get("best_ball")),
            "rolling": bool(spec.get("rolling")), "timeout_min": spec.get("timeout_min"),
            "target": spec.get("target"), "max_rounds": spec.get("max_rounds"), "max_seasons": spec.get("max_seasons"),
            "board_mode": spec.get("board_mode") or "categories", "selfchecks_per_build": spec.get("selfchecks_per_build")}


class StartFromIn(BaseModel):
    label: str


@router.post("/projects/{project_id}/competitions/{slug}/start-from")
def set_start_from(project_id: str, slug: str, body: StartFromIn, app: Party = Depends(party)):
    """Everyone starts the next round from this competitor's code, once (best ball by hand).
    Each other competitor's own version is kept as a tag."""
    folder = comp._folder(app, project_id, slug)
    with _roster_lock(folder):
        spec = comp._spec(folder)
        roster = [r for r in comp._roster(spec) if not r["benched"]]
        if body.label not in {r["label"] for r in roster}:
            raise HTTPException(400, "pick a competitor that is playing")
        spec["start_from"] = body.label
        _write_yaml(folder, spec)
    return {"start_from": body.label, "round": next_round(spec), "competition": fresh(app, project_id, slug)}


@router.delete("/projects/{project_id}/competitions/{slug}/start-from")
def clear_start_from(project_id: str, slug: str, app: Party = Depends(party)):
    folder = comp._folder(app, project_id, slug)
    with _roster_lock(folder):
        spec = comp._spec(folder)
        if "start_from" in spec:
            spec.pop("start_from")
            _write_yaml(folder, spec)
    return {"start_from": None, "competition": fresh(app, project_id, slug)}


# --- Bail: stop a competitor's build now, and hand in what it has -----------------------------

BAIL_WAIT = 7.0     # a runner that polls for BAIL (every 5 s) gets this long to act on it first
KILL_GRACE = 10.0   # SIGTERM, then SIGKILL after this


def worktree(project_path: str, slug: str, label: str) -> str:
    p = Path(project_path)
    return str(p.parent / f"{p.name}-{slug}-{label.lower()}")


def _children(pid: int) -> list[int]:
    out = []
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(f"/proc/{name}/stat") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            if ppid == pid:
                out.append(int(name))
    except OSError:
        pass
    return out


def _tree(pid: int) -> list[int]:
    seen, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.append(p)
        todo.extend(_children(p))
    return seen


def builds(project_path: str, slug: str, label: str) -> list[int]:
    """The competitor's live `claude -p` processes: those working in its worktree."""
    wt = os.path.realpath(worktree(project_path, slug, label))
    out = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            cwd = os.path.realpath(os.readlink(f"/proc/{name}/cwd"))
        except OSError:
            continue
        argv = _cmdline(int(name))
        # `claude -p …`, or through an interpreter (`node …/claude -p …`).
        at = next((i for i, x in enumerate(argv[:2]) if os.path.basename(x) == "claude"), None)
        if cwd == wt and at is not None and "-p" in argv[at + 1:at + 3]:
            out.append(int(name))
    return out


def stop_build(pid: int) -> None:
    """End one claude run and the tools it started. A run started by an older runner shares
    the RUNNER's process group, so its group is never signalled: the process and its
    descendants are. A run that leads its own group (the current runner's) gets its group."""
    def signal_all(sig) -> None:
        try:
            if os.getpgid(pid) == pid:
                os.killpg(pid, sig)
                return
        except OSError:
            pass
        for p in _tree(pid):
            try:
                os.kill(p, sig)
            except OSError:
                pass
    signal_all(signal.SIGTERM)
    deadline = time.time() + KILL_GRACE
    while time.time() < deadline:
        if not os.path.exists(f"/proc/{pid}") or _zombie(pid):
            return
        time.sleep(0.2)
    signal_all(signal.SIGKILL)


def _zombie(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


def _bail_later(folder: str, project_path: str, slug: str, rnd: int, label: str, started: Optional[str]) -> None:
    """After BAIL_WAIT, stop whatever build is still running (an older runner never looks for
    BAIL) and say so in the events. A runner that acted on BAIL itself logged it already."""
    time.sleep(BAIL_WAIT)
    pids = builds(project_path, slug, label)
    if not pids:
        return
    for pid in pids:
        stop_build(pid)
    mins = max(1, round((time.time() - comp._iso_seconds(started or "")) / 60)) if started else None
    _event(folder, rnd, "bailed", label, f"stopped by the owner after {mins} min" if mins else "stopped by the owner")


@router.post("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/{label}/bail")
def bail(project_id: str, slug: str, rnd: int, label: str, app: Party = Depends(party)):
    """Stop a competitor's build now, for this round only: its work so far is committed,
    handed in and judged (not a disqualification). Writes BAIL for the runner; a build still
    running a few seconds later (an older runner) is stopped from here."""
    project_path = comp._project_path(app, project_id)
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if rnd != comp._int(spec.get("round")) or str(spec.get("status") or "") != "running":
        raise HTTPException(409, "that round is not being built")
    events = comp._events(folder, keep=5000)
    st = comp._state_of(events, rnd, label)
    if st["state"] != "building":
        raise HTTPException(409, f"{label} is not building (it is {st['state'].replace('_', ' ')})")
    out = Path(folder, "rounds", str(rnd), label)
    out.mkdir(parents=True, exist_ok=True)
    (out / "BAIL").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
    pids = builds(project_path, slug, label)
    threading.Thread(target=_bail_later, args=(folder, project_path, slug, rnd, label, st["since"]), daemon=True).start()
    return {"bailing": label, "round": rnd, "builds": pids}


# --- Auto-start: a competition starts on its own once its setup is done -------------------------

AUTO_START_EVERY = 15.0


def auto_start_once(app: Party) -> list[str]:
    """Start every competition that is `ready` with `auto_start: true` and has no live runner
    (its setup just finished, or the server restarted in between). Returns what it started."""
    from .projects import all_projects
    started = []
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    for p in projects:
        root = comp._root(p["path"])
        try:
            slugs = sorted(os.listdir(root))
        except OSError:
            continue
        for slug in slugs:
            folder = os.path.join(root, slug)
            if not comp.SLUG.match(slug) or not os.path.isdir(folder):
                continue
            spec = comp._spec(folder)
            if spec.get("status") != "ready" or not spec.get("auto_start"):
                continue
            if runner_pid(p["path"], folder, slug):
                continue
            try:
                start_runner(app, p["id"], slug)
            except HTTPException:
                continue  # no harness yet, or the like: next pass
            _event(folder, 0, "autostart", "party", "started automatically after setup")
            started.append(f"{p['id']}/{slug}")
    return started


class AutoStarter:
    """Looks for competitions to auto-start: once at startup, then every AUTO_START_EVERY s."""

    def __init__(self, app: Party, every: float = AUTO_START_EVERY):
        self.app, self.every = app, every
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.every <= 0:
            return
        self._thread = threading.Thread(target=self._loop, name="competition-autostart", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                auto_start_once(self.app)
            except Exception:  # noqa: BLE001 -- a bad folder must not end the loop
                pass
            try:
                from . import competition_human
                competition_human.notify_once(self.app)
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(self.every)

    def shutdown(self) -> None:
        self._stop.set()


def _create_arena(project_path: str, title: str, body: CompetitionIn, roster: list[dict]) -> dict:
    from . import competition_bracket as cb
    game = next((g for g in cb.games(project_path) if g["name"] == body.game), None)
    if not game:
        raise HTTPException(400, f"no game {body.game!r} in this project's games/ folder")
    if game.get("max_players", 2) < 3:
        raise HTTPException(400, f"{game['title']} has no free-for-all (its game.yaml lists at most 2 players)")
    if body.rolling:
        raise HTTPException(400, "an arena runs its own rounds: turn rolling rounds off")
    if not 3 <= len(roster) <= game["max_players"]:
        raise HTTPException(400, f"an arena of {game['title']} takes 3 to {game['max_players']} competitors")
    per = int(body.games_per_round)
    if not 1 <= per <= 20:
        raise HTTPException(400, "games per round: 1 to 20")
    rounds = max(1, min(10, int(body.rounds)))
    minutes = max(5, min(600, int(body.minutes)))
    review = max(5, min(240, int(body.review_minutes)))
    root = comp._root(project_path)
    os.makedirs(root, exist_ok=True)
    base = slugify(title)
    slug, n = base, 2
    while os.path.exists(os.path.join(root, slug)):
        slug, n = f"{base}-{n}", n + 1
    folder = os.path.join(root, slug)
    os.makedirs(folder)
    _write_yaml(folder, cb.arena_spec_for(title, game, roster, _git_branch(project_path), minutes, review, rounds, per,
                                          body.auto_start))
    cb.write_arena_files(folder, title, game, rounds, per, minutes, review, len(roster))
    return {"slug": slug, "setup_chat": None}
