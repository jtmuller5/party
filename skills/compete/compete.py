#!/usr/bin/env python3
"""Run a Kaggle-style agent competition in <project>/.party/competitions/<slug>/.

    compete.py init   <project> <slug>
    compete.py run    <project> <slug>
    compete.py status <project> <slug>
    compete.py stop   <project> <slug>
    compete.py archive <project> <slug>   # archive every judged round's traces (see traces.py)
    compete.py selfcheck <project> <slug> # a competitor's own harness run, inside its build (see reuse.py)

The folder format is the contract Party reads; it is described in SKILL.md.
"""
import concurrent.futures as cf
import contextlib
import datetime as dt
import json
import os
import pathlib
import re
import signal
import subprocess
import tempfile
import sys
import threading
import time
import types
import urllib.request

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board as board_mod  # noqa: E402
from board import Board  # noqa: E402
import traces  # noqa: E402
import reuse  # noqa: E402
import feed as feed_mod  # noqa: E402
import human  # noqa: E402
import bracket  # noqa: E402
import arena  # noqa: E402

CONTRIBUTION = "Contribution"

GATEWAY = os.environ.get("COMPETE_GATEWAY", "http://127.0.0.1:8180")
LOCK = threading.Lock()


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Comp:
    def __init__(self, project, slug):
        self.project = pathlib.Path(project).expanduser().resolve()
        self.slug = slug
        self.dir = self.project / ".party" / "competitions" / slug

    # -- files -----------------------------------------------------------------
    def spec(self):
        return yaml.safe_load((self.dir / "competition.yaml").read_text())

    @contextlib.contextmanager
    def spec_lock(self):
        """The lock Party's roster and settings edits take too: without it a save here could write back a spec read
        just before the owner's change (a disqualification lost)."""
        import fcntl
        with LOCK, open(self.dir / ".roster.lock", "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield                             # closing the file lets the lock go

    def save(self, **changes):
        with self.spec_lock():
            if "status" in changes and self.ended():
                changes["status"] = "ended"   # ended by the owner: final, whatever this runner was about to say
            s = self.spec()
            s.update(changes, updated=now())
            tmp = self.dir / "competition.yaml.tmp"
            tmp.write_text(yaml.safe_dump(s, sort_keys=False, allow_unicode=True))
            tmp.replace(self.dir / "competition.yaml")

    def unset(self, key):
        """Take a key out of competition.yaml (a one-shot setting once it is used)."""
        with self.spec_lock():
            s = self.spec()
            if key in s:
                s.pop(key)
                s["updated"] = now()
                tmp = self.dir / "competition.yaml.tmp"
                tmp.write_text(yaml.safe_dump(s, sort_keys=False, allow_unicode=True))
                tmp.replace(self.dir / "competition.yaml")

    def event(self, rnd, kind, who, text):
        line = json.dumps({"ts": now(), "round": rnd, "kind": kind, "who": who, "text": text})
        with LOCK, open(self.dir / "events.jsonl", "a") as f:
            f.write(line + "\n")
        print(f"[r{rnd}] {kind} {who}: {text}", flush=True)

    def board(self):
        p = self.dir / "leaderboard.json"
        return json.loads(p.read_text()) if p.exists() else {"entries": [], "history": []}

    def write_board(self, b):
        tmp = self.dir / "leaderboard.json.tmp"
        tmp.write_text(json.dumps(b, indent=1))
        tmp.replace(self.dir / "leaderboard.json")

    def stopped(self):
        return (self.dir / "STOP").exists() or self.ended()

    def ended(self):
        """Ended by the owner (Party's End competition writes ENDED): final, like done, until
        Keep going takes the marker away."""
        return (self.dir / "ENDED").exists()

    # -- git -------------------------------------------------------------------
    def worktree(self, label):
        return self.project.parent / f"{self.project.name}-{self.slug}-{label.lower()}"

    def branch(self, label):
        return f"compete/{self.slug}/{label.lower()}"

    def ensure_worktree(self, label, base):
        wt = self.worktree(label)
        if wt.exists():
            return wt
        br = self.branch(label)
        have = subprocess.run(["git", "-C", self.project, "rev-parse", "--verify", br],
                              capture_output=True).returncode == 0
        cmd = ["git", "-C", self.project, "worktree", "add", str(wt)]
        cmd += [br] if have else ["-b", br, base]
        with WORKTREE_LOCK:     # parallel builds: concurrent `worktree add`s race on git's config.lock
            subprocess.run(cmd, check=True, capture_output=True)
        return wt


WORKTREE_LOCK = threading.Lock()


def git(wt, *args):
    return subprocess.run(["git", "-C", str(wt), *args], capture_output=True, text=True).stdout.strip()


def gateway_limits(model):
    try:
        with urllib.request.urlopen(f"{GATEWAY}/models", timeout=10) as r:
            rows = json.load(r)
        rows = rows.get("models", rows)
        m = next(x for x in rows if x["id"] == model)
        return m.get("context", 128000), m.get("max_output", 8000)
    except Exception:
        return 128000, 8000


LEAN_PROMPT = ("You are a coding agent working in a git repository. Use the tools to read, run "
               "and change files. Make small, targeted edits. Keep your replies short.")


# Kinds run by another vendor's own agent CLI (agents.py): `codex` (Codex CLI) and
# `antigravity` (Antigravity CLI). Their model is a family (`sol`, `pro`) or a slug.
AGENT_KINDS = ("codex", "antigravity")


def claude_cmd(prompt, model, kind, app, cwd, add_dirs=(), tools=None, max_output=None, resume=None,
               lean=False, context=None, raw_log=None, deny=()):
    """argv + env for one headless Claude Code run.

    `lean` is for models with a small context window: Claude Code's own system prompt,
    skills, MCP servers and settings are left out, and only the file tools are offered."""
    env = dict(os.environ)
    if kind in AGENT_KINDS:
        # Another vendor's agent CLI, through agents.py, which prints Claude Code's stream.
        fd, prompt_file = tempfile.mkstemp(prefix="compete-prompt-", suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write(prompt)
        argv = [sys.executable, str(pathlib.Path(__file__).resolve().parent / "agents.py"), kind,
                "--model", model, "--prompt-file", prompt_file, "--app", app or "compete"]
        if resume:
            argv += ["--resume", resume]
        for d in add_dirs:
            argv += ["--add-dir", str(d)]
        if raw_log:
            argv += ["--raw-log", str(raw_log)]   # the CLI's own output, before translation
        env["COMPETE_GATEWAY"] = GATEWAY
        return argv, env
    # A competitor's Gradle daemon (an Android build) otherwise idles for 3 h holding 1-2 GB.
    env["GRADLE_OPTS"] = (env.get("GRADLE_OPTS", "") + " -Dorg.gradle.daemon.idletimeout=600000").strip()
    argv = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose"]
    if tools is None:
        argv += ["--permission-mode", "bypassPermissions"]
    else:
        argv += ["--allowedTools", *tools]
    if deny:   # deny rules hold even with bypassPermissions (Codex and Antigravity have none)
        argv += ["--disallowedTools", *deny]
    if resume:
        argv += ["--resume", resume]
    for d in add_dirs:
        argv += ["--add-dir", str(d)]
    if lean:
        argv += ["--tools", "Bash,Read,Edit,Write,Glob,Grep", "--strict-mcp-config",
                 "--setting-sources", "", "--disable-slash-commands", "--system-prompt", LEAN_PROMPT]
    if kind == "gateway":
        ctx, out = gateway_limits(model)
        env.update(ANTHROPIC_BASE_URL=f"{GATEWAY}/anthropic/{app}/{model}",
                   ANTHROPIC_AUTH_TOKEN="none", ANTHROPIC_MODEL=model,
                   ANTHROPIC_SMALL_FAST_MODEL=model,
                   CLAUDE_CODE_MAX_CONTEXT_TOKENS=str(context or ctx),
                   CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(max_output or out))
        env.pop("ANTHROPIC_API_KEY", None)
    else:
        argv += ["--model", model]
    return argv, env


BAIL_POLL = 5        # seconds between looks for a BAIL file
KILL_GRACE = 10      # seconds between SIGTERM and SIGKILL


def _stop(p):
    """End a claude run and every tool it started: it leads its own process group."""
    for sig, wait in ((signal.SIGTERM, KILL_GRACE), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            p.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


ARG_MAX_ONE = 100_000   # Linux refuses any single argument over 128 KiB (MAX_ARG_STRLEN) with E2BIG


def prompt_to_stdin(argv):
    """`claude -p <prompt>` -> (`claude -p`, a file holding the prompt for its stdin). A judge prompt in a
    10-competitor competition reached 131,126 bytes on 2026-12-11 and the runner died on E2BIG; claude
    reads the prompt from stdin when -p has none. Other commands are left alone: (argv, None)."""
    if not argv or os.path.basename(str(argv[0])) != "claude" or "-p" not in argv:
        return argv, None
    i = argv.index("-p")
    if i + 1 >= len(argv) or str(argv[i + 1]).startswith("--"):
        return argv, None
    f = tempfile.TemporaryFile("w+")
    f.write(argv[i + 1])
    f.seek(0)
    return argv[:i + 1] + argv[i + 2:], f


def run_agent(argv, env, cwd, log, timeout, append=False, bail=None):
    """Run one claude -p, streaming its output to `log` as it goes.

    The run has its own process group, so a timeout or a bail ends its tools too. With
    `bail` (a path), the owner can stop it early: when that file appears the run is ended
    and its work is handed in as it stands (not a failure, so it is not resumed).

    Returns (final result text, session id, whether the run ended in an error, whether it
    timed out, whether it was bailed)."""
    result, session, error, timed_out, bailed = "", None, False, False, False
    start = log.stat().st_size if append and log.exists() else 0
    argv, prompt_in = prompt_to_stdin(argv)
    with open(log, "a" if append else "w") as f, (prompt_in or open(os.devnull)) as stdin:
        p = subprocess.Popen(argv, env=env, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, stdin=stdin, text=True,
                             start_new_session=True)
        deadline = time.time() + timeout
        while True:
            try:
                p.wait(timeout=max(0.1, min(BAIL_POLL, deadline - time.time())))
                break
            except subprocess.TimeoutExpired:
                if bail is not None and pathlib.Path(bail).exists():
                    _stop(p)
                    f.write("\n[compete] bailed by the owner\n")
                    bailed = True
                    break
                if time.time() >= deadline:
                    _stop(p)
                    f.write("\n[compete] timed out\n")
                    timed_out = True
                    break
    with open(log, errors="replace") as f:
        f.seek(start)
        for line in f:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            session = j.get("session_id") or session
            if j.get("type") == "result":
                result = j.get("result") or ""
                error = bool(j.get("is_error")) or result.startswith("API Error")
    if bailed:
        error = False  # handed in as it stands, never resumed
    return result, session, error, timed_out, bailed


def mem_available_gb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1048576
    except OSError:
        pass
    return None


def wait_for_memory(c, rnd, who, what, need=None, give_up_min=30):
    """Hold heavy work (a build, a harness) until the machine has `need` GB available, so a
    busy machine slows a competition down instead of crashing its browsers. Gives up after
    `give_up_min` minutes and goes ahead."""
    need = float(need if need is not None else os.environ.get("COMPETE_MIN_FREE_GB", 8))
    told, start = False, time.time()
    while True:
        gb = mem_available_gb()
        if gb is None or gb >= need or time.time() - start > give_up_min * 60:
            if told:
                c.event(rnd, "memory", who, f"going ahead with {what}: {gb:.0f} GB available")
            return
        if not told:
            c.event(rnd, "memory", who, f"waiting for memory before {what}: {gb:.1f} GB available, needs {need:.0f}")
            told = True
        time.sleep(15)


HARNESS_LOCK = pathlib.Path(os.environ.get("COMPETE_HARNESS_LOCK", "~/.cache/compete/harness.lock")).expanduser()
CRASH_SIGNS = ("Target crashed", "Page crashed", "Browser closed", "out of memory", "Killed", "INFRASTRUCTURE")


def judged_waiting_dir():
    """Where judged runs waiting for the harness lock leave a marker (beside the lock)."""
    return HARNESS_LOCK.parent / "judged-waiting"


@contextlib.contextmanager
def judged_waiting(project, label):
    """A marker for a judged run that waits for the harness lock: {pid, project, label, since}.
    Harnesses that take the lock for their own self-checks, or that share a scarce device with
    other jobs, see it (any live file in judged-waiting/) and let the judged run go first: a
    judged run gates the competitor's next build, a self-check only informs the current one."""
    d = judged_waiting_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{os.getpid()}-{threading.get_ident()}.json"
    f.write_text(json.dumps({"pid": os.getpid(), "project": str(project), "label": label, "since": time.time()}))
    try:
        yield
    finally:
        f.unlink(missing_ok=True)


def run_harness(cmd, cwd, lock=True, label="", timeout_min=30):
    """Run the harness one at a time across every competition on this machine (a browser per
    entry at once ran the machine out of memory), and once more if it crashed rather than failed.

    While it waits for the lock it leaves a judged-waiting marker (see `judged_waiting`), and the
    harness runs with COMPETE_RUN=judged in its environment, so a harness can tell a judged run
    from a competitor's self-check without guessing from the output folder.

    `lock=False` (yaml `harness_lock: false`) skips the machine-wide lock, for a harness that is
    light on this machine and serialises its own scarce resource (a console, a device).
    `timeout_min` (yaml `harness_timeout_min`, default 30) is the wall clock of one harness run; a
    harness that queues for its own device counts that wait in it."""
    import fcntl
    HARNESS_LOCK.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, COMPETE_RUN="judged")
    with (open(HARNESS_LOCK, "a") if lock else contextlib.nullcontext()) as fh:
        if fh:
            with judged_waiting(cwd, label):
                fcntl.flock(fh, fcntl.LOCK_EX)
        for attempt in range(2):
            h = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=int(timeout_min * 60), env=env)
            if h.returncode == 0 or not any(x in h.stdout + h.stderr for x in CRASH_SIGNS):
                return h
            time.sleep(20)
        return h


# -- prompts -------------------------------------------------------------------

def feedback(c, to):
    """Notes from the person running this competition (feedback.jsonl) addressed to any of `to` ("all", a label, "judge")."""
    p = c.dir / "feedback.jsonl"
    if not p.exists():
        return ""
    lines = []
    for line in p.read_text().splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("to", "all") in to and j.get("text", "").strip():
            who = "everyone" if j.get("to", "all") == "all" else j["to"]
            lines.append(f"- ({j.get('ts', '')[:16]}, to {who}) {j['text'].strip()}")
    return "\n".join(lines)


# -- what a competitor may see ---------------------------------------------------------------------
#
# A competitor gets the brief, rubric and reference files as a read-only copy (shared/), its own
# round folders and its own notebook. Everything else in the competition folder (rivals' rounds,
# the judges' batches, board.jsonl, credits.jsonl, events, the leaderboard, other notebooks) and
# the rivals' worktrees are denied to Claude Code's file tools. Bash cannot be fenced without
# Claude Code's sandbox, so the runner also audits every tool call for those paths (`peeked`).

PRIVATE = {"rounds", "notes", "shared", "board.jsonl", "credits.jsonl", "events.jsonl", "leaderboard.json",
           "feedback.jsonl", "competition.yaml", "runner.pid", "STOP", "ENDED", "research_assignments.json",
           "measured.jsonl", "feed.jsonl", "inbox", "bracket", "bracket.json", "ffa", "arena.json"}
NOTES_MAX_LINES = 300


def stage_shared(c):
    """Copy the brief, rubric and reference files to shared/, read-only. Returns the folder."""
    import shutil
    dst = c.dir / "shared"
    tmp = c.dir / f".shared.{os.getpid()}.{threading.get_ident()}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for src in sorted(c.dir.iterdir()):
        if src.name in PRIVATE or src.name.startswith(".") or src.suffix in (".tmp", ".lock", ".pid"):
            continue
        if src.is_dir():
            shutil.copytree(src, tmp / src.name, symlinks=True)
        elif src.is_file():
            shutil.copy2(src, tmp / src.name)
    for f in [tmp, *tmp.rglob("*")]:
        if not f.is_symlink():
            f.chmod(0o555 if f.is_dir() else 0o444)
    with LOCK:   # builds stage at the same moment in rolling mode
        old = c.dir / f".shared.old.{os.getpid()}.{threading.get_ident()}"
        if dst.exists():
            for f in [dst, *dst.rglob("*")]:
                if f.is_dir() and not f.is_symlink():
                    f.chmod(0o755)
            dst.rename(old)
        tmp.rename(dst)
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)
    return dst


def notes_path(c, label):
    return c.dir / "notes" / f"{label}.md"


def ensure_private(c):
    """notes/ and shared/ stay out of git, like rounds/ (competitions made before they existed)."""
    gi = c.dir / ".gitignore"
    have = gi.read_text().splitlines() if gi.exists() else []
    add = [x for x in ("notes/", "shared/", ".shared*", "inbox/", "feed.jsonl", "measured.jsonl", ".measured.lock")
           if x not in have]
    if add:
        gi.write_text("\n".join(have + add) + "\n")


def rival_denies(c, s, label):
    """Claude Code deny rules (absolute paths start with //) for everything a competitor must not
    read or change: the rivals' round folders, notebooks and worktrees, the judges' batches, and
    the board and score files it gets only through its prompt and board.py."""
    d = f"/{c.dir}"
    paths = [f"{d}/rounds/batches/**", f"{d}/rounds/*/judge-*/**"]
    paths += [f"{d}/{n}" for n in ("board.jsonl", "credits.jsonl", "events.jsonl", "leaderboard.json",
                                   "feedback.jsonl", "competition.yaml", "research_assignments.json",
                                   "measured.jsonl", "feed.jsonl", "bracket.json", "arena.json")]
    # bracket and arena competitions: every game's replays (a competitor gets its own copies). Rooted at the
    # competition folder: the game project's own arena/ (match.py, gate.py) stays readable.
    paths += [f"{d}/bracket/**", f"{d}/ffa/**"]
    for w in s.get("roster", []):
        other = w["label"]
        if other == label:
            continue
        paths += [f"{d}/rounds/*/{other}/**", f"{d}/notes/{other}.md", f"{d}/inbox/{other}.jsonl", f"/{c.worktree(other)}/**"]
    return [f"{tool}({x})" for x in paths for tool in ("Read", "Edit")]


def peeks(c, s, label, log):
    """Tool calls in a competitor's log that name a path it must not read (Bash cannot be denied)."""
    import re as _re
    rivals = [w["label"] for w in s.get("roster", []) if w["label"] != label]
    if not rivals or not log.exists():
        return []
    base = _re.escape(f"competitions/{c.slug}/")
    alts = "|".join(_re.escape(x) for x in rivals)
    pat = _re.compile(base + rf"(?:rounds/(?:\d+|batches)/(?:{alts})\b|rounds/batches/|notes/(?:{alts})\.md|"
                      rf"inbox/(?:{alts})\.jsonl|(?:board|credits|events|feedback|measured|feed)\.jsonl|leaderboard\.json|bracket/|bracket\.json|ffa/|arena\.json)"
                      + "|" + "|".join(_re.escape(str(c.worktree(x))) + r"\b" for x in rivals)
                      + "|" + "|".join(_re.escape(c.branch(x)) + r"\b" for x in rivals))
    hits = []
    for line in log.read_text(errors="replace").splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("type") != "assistant":
            continue
        for part in (j.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and part.get("type") == "tool_use":
                text = json.dumps(part.get("input"))
                m = pat.search(text)
                if m:
                    hits.append(f"{part.get('name')}: {m.group(0)}")
    return hits


def last_submission(c, label, rnd):
    """The competitor's own most recent submission.md before round `rnd`, as (round, text)."""
    for r in range(rnd - 1, 0, -1):
        f = c.dir / "rounds" / str(r) / label / "submission.md"
        if f.exists():
            return r, f.read_text()
    return None, ""


def inbox_text(c, label, rnd):
    """Urgent posts waiting in `label`'s inbox (feed mode), rendered and marked delivered; '' otherwise."""
    bd = Board(c.dir)
    if bd.mode() != "feed":
        return ""
    posts = {p["id"]: p for p in bd.posts() if p["status"] in ("visible", "rewritten")}
    return feed_mod.deliver_inbox(bd, label, posts, rnd)


BOARD_RULES = (
    "\n## Findings board\nEvery competitor and the judge share this board. Post what you LEARN "
    "about the problem, never your solution: facts about the data, the harness or the "
    "rubric (`finding`), and things you tried that failed and why (`dead_end`). No code, "
    "no description of your own approach: the judge removes or rewrites posts that give a "
    "solution away. The others see your posts from the next round. If a post here helps "
    "you, say so: the judge confirms it against your diff (and spots uses you don't claim), "
    f"and confirmed uses of a competitor's posts by others score its {CONTRIBUTION} axis. "
    "Read the board only through the list below or the `list` command: reading board.jsonl "
    "directly for posts not yet shared is against the rules. Up to 5 posts a round.\n\n"
    "Give every post a category: `universal` for a fact about the task itself, the measurement, "
    "the harness, the rubric or the environment (useful to any approach); otherwise a short label "
    "for the approach it concerns, an existing one if it fits (the judge confirms or corrects it).\n\n")


def board_section(c, s, label, rnd):
    """(the FIRST instruction, the board section) of a competitor's prompt, by board_mode:
    categories (one approach category a build), feed (universal + the posts scored relevant to this
    competitor, urgent ones pushed) or broadcast (every moderated post)."""
    bd = Board(c.dir)
    cli = f"python3 {pathlib.Path(__file__).resolve().parent / 'board.py'} {c.dir}"
    mode = feed_mod.mode(s)
    # Rolling, rounds are per competitor: a build sees every post moderated before it starts.
    moderated = ([p for p in bd.posts() if p["status"] in ("visible", "rewritten")] if s.get("rolling")
                 else bd.visible_before(rnd))
    credits = bd.credits()
    cmds = (f"    {cli} post --as {label} --kind finding --category universal \"...\"\n"
            f"    {cli} post --as {label} --kind dead_end --category <approach> \"...\"\n"
            f"    {cli} used --as {label} <post id> \"how it helped\"\n\n")

    def shown(posts):
        short = bd.compact(posts, credits)
        text = bd.render(posts, credits, short=short)
        if short:
            text += (f"\n\n{len(short)} older posts (not used or liked) are shortened to their first 160 characters; "
                     f"`{cli} show <post id>` prints one in full.")
        return text

    if mode == "broadcast":
        seen = shown(moderated)
        return ("\nFIRST, before anything else: read your lab notebook (below).",
                BOARD_RULES + cmds + (f"Every post so far:\n{seen}" if seen else "No posts yet."))
    if mode == "feed":
        try:
            feed_mod.score_posts(c, s, moderated, [label], rnd=rnd)   # anything not yet scored for it
        except Exception as e:  # noqa: BLE001
            c.event(rnd, "error", "feed", f"scoring for {label} failed: {e!r}")
        uni, mine, sc = feed_mod.feed_for(c, label, moderated)
        urgent = inbox_text(c, label, rnd)
        lines = [BOARD_RULES + cmds,
                 (f"Universal posts so far:\n{shown(uni)}" if uni else "No universal posts yet."),
                 f"\nYour feed: the {len(mine)} other posts most relevant to your current work"
                 + (", picked for you by relevance to your notebook, diff and verdict:" if sc else
                    " (not scored yet: every other post):")]
        lines += [bd.render([p], credits) + (f"  [relevance {sc[p['id']]:.2f}/2]" if p["id"] in sc else "") for p in mine]
        if not mine:
            lines.append("(nothing above the relevance threshold for you yet)")
        lines.append(f"\nThe rest of the board is a recommendation away, not closed: `{cli} list --as {label} --all` "
                     f"or `{cli} show <post id>`. `{cli} feed --as {label}` shows your feed as it is now.\n"
                     f"URGENT posts for you arrive in your inbox while you work: run `{cli} inbox --as {label}` before "
                     "each self-check and before you finish (the self-check command prints it too).")
        if urgent:
            lines.append("\n" + urgent)
        return ("\nFIRST, before anything else: read your lab notebook (below), your last submission and verdict.",
                "\n".join(lines))
    readable = [p for p in moderated if board_mod.category_of(p) == board_mod.UNIVERSAL]   # the rest: by choice
    seen = shown(readable)
    cats = [r for r in bd.summary(credits) if r["name"] != board_mod.UNIVERSAL]
    text = BOARD_RULES + cmds + (f"Universal posts so far:\n{seen}" if seen else "No universal posts yet.")
    table = "\n".join(f"- {r['name']}: {r['description'] or '(no description yet)'} "
                      f"({r['posts']} posts, used {r['uses']} times)" for r in cats)
    choose = ("\nFIRST, before anything else: read your lab notebook (below), your last submission and "
              "verdict, then choose ONE approach category of the findings board to read this build, or "
              "none. Universal posts are always yours (they are in this prompt); the posts of the category "
              "you choose are not, and the others stay closed to you this build. You can pick another next "
              "build.\n\n" + table + "\n\n"
              f"    {cli} choose --as {label} <category>     (or: choose --as {label} none)\n"
              f"    {cli} list --as {label}                  (universal + your category)\n") if cats else \
             ("\nFIRST, before anything else: read your lab notebook (below). The findings board has no "
              "approach categories yet, only universal posts, which are in this prompt.")
    return choose, text


def harness_section(c, s, label, out, harness):
    """How a competitor runs the harness itself: through `compete.py selfcheck`, which reuses an identical
    measurement, applies selfchecks_per_build, delivers the urgent inbox and stops with the build."""
    cmd = f"python3 {pathlib.Path(__file__).resolve()} selfcheck {c.project} {c.slug}"
    cap = s.get("selfchecks_per_build")
    text = (f"\n## Harness\nThe judges see exactly what the harness produces. Run it yourself (it runs "
            f"`{harness}`, writing to {out / 'selfcheck'}, then selfcheck-2 and so on), look at every output "
            f"(open the images), and fix what you see:\n\n    {cmd}\n\n"
            "Run the harness only through this command: direct runs are logged and checked. An entry identical to "
            "one already measured in this competition (the same files the harness reads) is answered from that "
            "measurement at once. A self-check still queued or running when your build ends is stopped.")
    if cap is not None:
        n = int(cap)
        text += (f" You have {n} self-check{'s' if n != 1 else ''} this build (answers from an earlier identical "
                 "measurement do not count); a further one is refused. The device is shared and judged runs go first, "
                 "so spend it on the entry you mean to submit.")
    return text + "\n\nDo not edit the harness or anything the brief says is fixed."


def competitor_prompt(c, s, label, rnd, wt, out, who=None, bb=None):
    if arena.is_arena(s):       # agents write bots for an N-player free-for-all (arena.py)
        return arena.competitor_prompt(sys.modules.get(__name__) or types.SimpleNamespace(**globals()), c, s, label, rnd, wt, out, who)
    if bracket.is_bracket(s):   # agents write bots for a 1v1 game (bracket.py)
        return bracket.competitor_prompt(sys.modules.get(__name__) or types.SimpleNamespace(**globals()), c, s, label, rnd, wt, out, who)
    who = who or {}
    b = c.board()
    mine = next((e for e in b["entries"] if e["label"] == label), None)
    others = [f"- {e['label']}: {e['score']:.1f}{' (DQ)' if e['dq'] else ''} — {e.get('summary', '')}"
              for e in b["entries"] if e["label"] != label]
    harness = f"cd {c.project} && " + s["harness"].format(worktree=wt, out=out / "selfcheck", port=0)
    parts = [
        f"You are competitor {label} in a judged competition, round {rnd} of up to {s['max_rounds']}.",
        "{CHOOSE}",
        f"Your git worktree is {wt} (branch {c.branch(label)}); work only there.",
        f"The brief, rubric and reference files are in {c.dir / 'shared'} (a read-only copy). Your own "
        f"round folder is {out}. Nothing else in {c.dir} is yours to read: not the other competitors' "
        "folders, notebooks or worktrees, nor the board's files (use the board commands below). "
        "Every tool call is logged and checked.",
        "Other competitors are building the same thing in parallel. " + (human.prompt_note(s) if human.is_human(s) else
        "Blind judges score every entry from the harness output, your diff and your summary. Target: "
        f"{s['target']}/10 with no disqualification."),
        "\n## Brief\n" + (c.dir / "brief.md").read_text(),
        "\n## Rubric\n" + (c.dir / "rubric.md").read_text(),
        harness_section(c, s, label, out, harness),
    ]
    notes = notes_path(c, label)
    parts.append(
        f"\n## Your lab notebook\n{notes} is yours alone: private, kept across rounds (best ball and a "
        "change of model keep it), never on your branch. READ IT FIRST. Before you finish, append "
        "this build's entry: what you tried, the measured numbers, what failed and why, and what to "
        f"try next. Keep it under about {NOTES_MAX_LINES} lines: summarise older entries rather than "
        "letting it grow.")
    prev_round, prev = last_submission(c, label, rnd)
    if prev.strip():
        parts.append(f"\n## Your round {prev_round} submission\n" + (prev if len(prev) <= 6000 else prev[:6000] + "\n…"))
    if mine:
        parts.append(f"\n## Your last verdict: {mine['score']:.1f}/10"
                     + (f" — DISQUALIFIED: {'; '.join(mine['dq_reasons'])}" if mine["dq"] else ""))
        for k, v in mine.get("axes", {}).items():
            parts.append(f"- {k}: {v['score']}/10 — {v.get('why', '')}")
        parts.append("Judges' nudges (act on every one):\n" + "\n".join(f"- {n}" for n in mine.get("nudges", [])))
    if others:
        parts.append("\n## The rest of the board\n" + "\n".join(others))
    if bb:
        parts.append(best_ball_note(bb, label))
    choose, board_text = board_section(c, s, label, rnd)
    parts.append(board_text)
    parts[1] = choose
    notes = feedback(c, ("all", label))
    if notes:
        parts.append("\n## Feedback from the person running this competition (it outranks the "
                     "judges' nudges where they disagree)\n" + notes)
    if who.get("lean"):
        parts.append("\nYour context window is small, so spend it carefully: read big files in parts "
                     "(Read with offset and limit), open at most two images at a time and only the ones "
                     "you need, and pipe long command output through tail.")
    if who.get("kind") == "gateway":
        parts.append("\nYour replies are capped in length: change files with small Edit calls, "
                     "never by writing or rewriting a whole large file in one reply.")
    parts.append(
        "\n## Finish\nAppend this build's entry to your notebook. Commit all your work on your "
        "branch (git add -A && git commit) before you stop. Then reply with a short submission: approach, what changed this round, "
        "trade-offs, and the harness result. No stubs or TODOs.")
    return "\n".join(parts)


def judge_board(c, rnd, rolling=False, entries=()):
    bd = Board(c.dir)
    pending = [p for p in bd.posts() if p["status"] == "pending"]
    ids = {p["id"]: p for p in bd.posts()}
    confirmed = {(x["post"], x["by"]) for x in bd.credits() if x["kind"] == "confirmed"}
    claims = [x for x in bd.credits() if x["kind"] == "used" and x["post"] in ids
              and ((x["post"], x["by"]) not in confirmed if rolling else x["round"] == rnd)]
    out = ["\n## Findings board\nCompetitors share findings about the problem on a board; a post "
           "must never give away a solution (code, or a description of the poster's approach)."]
    if pending:
        out.append("Moderate these new posts: keep, rewrite (keep the fact, drop any solution "
                   "detail) or remove (no value, or a solution):\n"
                   + "\n".join(f"- [{p['id']}] {p['kind']} by {p['author']}: {p['text']}" for p in pending))
    shown = [p for p in bd.posts() if p["status"] in ("visible", "rewritten")] if rolling else bd.visible_before(rnd)
    readable = [p for p in shown if not p["author"].startswith("judge")]
    if readable:
        out.append("Competitors could read these posts this round. Crediting a rival costs a "
                   "competitor points, so do not wait for claims: for each entry, find the posts "
                   "whose fact its diff clearly acts on, and list them in confirmed_uses. Only a "
                   "clear, specific use counts, never a vague resemblance:\n" + "\n".join(
                       f"- [{p['id']}] {p['kind']} by {p['author']}: {p['text']}" for p in readable))
    if claims:
        out.append("Competitors also say they used these posts. Confirm a claim only if the "
                   "entry's diff really shows it:\n" + "\n".join(
                       f"- {x['by']} used [{x['post']}] ({ids[x['post']]['text'][:200]}): {x['how']}" for x in claims))
    cats = bd.summary()
    out.append("Categories: every post has one. `universal` is for facts about the task itself, the "
               "measurement, the harness, the rubric or the environment, useful to any approach; every "
               "other category is a short approach label (lowercase, dashes) that came from the work. "
               "Current categories:\n" + "\n".join(
                   f"- {r['name']}: {r['description'] or '(no description yet)'} ({r['posts']} posts)" for r in cats)
               + "\nFor every post you moderate, set `category` (keep the author's proposal if it fits, "
               "correct it if not). Name every category in `categories` with a one-line description, and "
               "merge near-duplicate labels with `merge`.")
    unfiled = [p for p in bd.posts() if p["status"] in ("visible", "rewritten") and not p.get("category")
               and not p["author"].startswith("judge")]
    if unfiled:
        out.append("These posts have no category yet (they count as universal until filed). Add a "
                   "moderation item {\"id\", \"action\": \"keep\", \"category\"} for each:\n"
                   + "\n".join(f"- [{p['id']}] {p['kind']} by {p['author']}: {p['text'][:300]}" for p in unfiled[:60]))
    picks = []
    for e in entries:
        made, cat = bd.choice(e["label"], e.get("round") or rnd)
        if made:
            picks.append(f"- {e['label']}: universal + {cat}" if cat else f"- {e['label']}: universal only")
    if picks:
        out.append("Each competitor could read only universal posts plus the one category it chose for "
                   "its build; confirm a use only of a post it could read:\n" + "\n".join(picks))
    out.append("Also post up to 3 open problems: what no entry gets right yet, stated as the "
               "problem, not the fix.")
    out.append(f"Do not score the {CONTRIBUTION} axis: it is counted from confirmed uses.")
    return "\n".join(out)


def judge_prompt(c, s, judge, rnd, entries, reference=None):
    axes = "\n".join(f"- {e['label']}: folder {e['dir']}" for e in entries)
    if reference:
        axes += ("\n\n## Reference entries (already judged; for calibration only, do NOT score them)\n"
                 "Score the entries above against the rubric. These are the other competitors' latest judged "
                 "entries, with the scores they got, so your scale stays the same across time:\n"
                 + "\n".join(f"- {r['label']}: folder {r['dir']}, scored {r['score']:.1f}{' (DQ)' if r.get('dq') else ''}"
                             for r in reference))
    names = [n for n in rubric_weights(c, s) if n != CONTRIBUTION]
    axis_list = ("Score exactly these axes, under exactly these names (the runner weighs them by name; "
                 "any other name counts for nothing): " + ", ".join(f'"{n}"' for n in names) + ".") if names else ""
    return f"""You are {judge['name']}, a blind judge in round {rnd} of a competition. Focus: {judge.get('focus', 'everything')}.

## Brief
{(c.dir / 'brief.md').read_text()}

## Rubric
{(c.dir / 'rubric.md').read_text()}

## Entries
Each folder has submission.md (the competitor's own claims — verify, don't trust), diff.patch
(their change), harness.log, and evidence/ (what the shared harness produced; a missing or
empty evidence folder means the harness failed, which is a DQ).
{axes}

{("## Feedback from the person running this competition" + chr(10) + feedback(c, ("judge", "all")) + chr(10) + "Weigh it in your scoring." + chr(10)) if feedback(c, ("judge", "all")) else ""}
{judge_board(c, rnd, bool(s.get('rolling')), entries)}

{axis_list}
Check every DQ gate first. Then check for benchmark gaming, which is always a DQ whatever
the rubric says: read the diff and ask whether the score could rise without the task really
being done better (caching or replaying earlier answers, special-casing or keying on the
harness's inputs, prompts, seeds or schedule, lowering quality the gates miss, touching the
measurement). If the gain comes from the benchmark rather than from doing the task better,
disqualify it and say exactly how, even if every listed gate passes and the number is high.
A suspiciously large jump over the other entries is a reason to look harder, not to reward it.
Open and look at EVERY image in every evidence folder before
scoring (use the Read tool on each PNG). Score each rubric axis 0-10 with concrete
evidence (file and image names, what you saw). Be ruthless: no grade inflation, nothing
for claims you could not verify. Compare entries against each other.

Reply with ONLY a JSON object, no prose around it:
{{"entries": [{{"label": "P1", "dq": false, "dq_reasons": [],
  "axes": {{"<axis name exactly as in the rubric>": {{"score": 7, "why": "..."}}}},
  "summary": "one line", "nudges": ["concrete fix", "idea worth taking from another entry"]}}],
 "moderation": [{{"id": "a1b2c3", "action": "keep|rewrite|remove", "text": "rewritten text if rewrite", "note": "why", "category": "universal"}}],
 "categories": [{{"name": "an-approach", "description": "one line"}}],
 "merge": [{{"from": "near-duplicate-label", "to": "an-approach"}}],
 "confirmed_uses": [{{"post": "a1b2c3", "by": "P2"}}],
 "open_problems": ["..."]}}"""


def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in judge reply")
    return json.loads(m.group(0))


def parse_rubric_weights(text):
    """Axis name -> weight from a rubric's axes, in any of the forms rubrics use:

        | Axis | Weight | ... |        a table whose header has a Weight column
        | Smoothness | 3.0 | ... |
        ### Net usefulness — 3        a heading with the weight after a dash
        ### Frame pacing (3.0)        a heading with the weight in brackets
        - Proportions (2.5): ...      a bullet with the weight in brackets

    Tables without a Weight column (metric tables, score scales) are never read as weights,
    and nothing before an axes heading counts when the rubric has one."""
    lines = text.splitlines()
    axes_at = next((i for i, ln in enumerate(lines) if re.match(r"\s*#+\s.*\b(axes|weights?)\b", ln, re.I)), None)
    if axes_at is not None:
        lines = lines[axes_at:]
    clean = lambda s: re.sub(r"[`*_]+", "", s).strip()
    w, wcol = {}, None
    for ln in lines:
        cells = [x.strip() for x in ln.strip().strip("|").split("|")] if ln.strip().startswith("|") else None
        if cells is not None:
            low = [clean(x).lower() for x in cells]
            if "weight" in low:
                wcol = low.index("weight")
                continue
            if wcol is not None and len(cells) > wcol and not set(cells[0]) <= set("-: "):
                m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)", clean(cells[wcol]))
                if m:
                    w[clean(cells[0])] = float(m.group(1))
            continue
        wcol = None   # a table ends at the first line that is not one
        m = (re.match(r"\s*#{2,6}\s+(.+?)\s+[—–-]\s*([0-9]+(?:\.[0-9]+)?)\s*$", ln)
             or re.match(r"\s*#{2,6}\s+(.+?)\s*\(\s*([0-9]+(?:\.[0-9]+)?)\s*\)\s*$", ln)
             or re.match(r"\s*[-*]\s*\**([^(*]+?)\**\s*\(([0-9]+(?:\.[0-9]+)?)\)", ln))
        if m:
            w[clean(m.group(1))] = float(m.group(2))
    return w


def rubric_weights(c, s=None):
    """Axis name -> weight: competition.yaml `axes` ({name: weight}) when it has them, the source
    of truth; otherwise parsed from rubric.md (parse_rubric_weights)."""
    s = c.spec() if s is None else s
    ax = s.get("axes")
    if isinstance(ax, dict) and ax:
        out = {}
        for k, v in ax.items():
            try:
                out[str(k)] = float(v)
            except (TypeError, ValueError):
                pass
        return out
    return parse_rubric_weights((c.dir / "rubric.md").read_text())


def axis_key(name):
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def weight_for(name, weights):
    """The weight of a judge's axis: by its exact name, or ignoring case and punctuation."""
    if name in weights:
        return weights[name]
    k = axis_key(name)
    return next((v for n, v in weights.items() if axis_key(n) == k), 0)


def weighted_score(axes):
    """(score, error): the weighted mean of {name: {score, weight}}; error when the weights sum to
    0 or below (then the plain mean, which the caller reports, never silently)."""
    total_w = sum(a["weight"] for a in axes.values())
    if total_w > 0:
        return sum(a["score"] * a["weight"] for a in axes.values()) / total_w, None
    return (sum(a["score"] for a in axes.values()) / max(len(axes), 1),
            "the judged axes' weights sum to 0: scored as their plain mean; set `axes` in competition.yaml")


# -- a round -------------------------------------------------------------------

# -- best ball ------------------------------------------------------------------

def own_tag(c, label, rnd):
    return f"compete/{c.slug}/{label.lower()}/r{rnd}-own"


def best_ball(c, s, rnd, roster):
    """Before a round's builds: start every other active competitor from one entry's code.

    The source is `start_from` (a one-shot choice, removed once used), else with
    `best_ball: true` the top entry of the last leaderboard not disqualified. Each other
    competitor's head is tagged `compete/<slug>/<label>/r<N>-own` (stray changes committed
    first), then its worktree is reset to the source branch's head. Applied once per round,
    before anyone builds: `rounds/<n>/best_ball.json` records it, so a restart reuses it.
    Returns that record, or None.
    """
    rdir = c.dir / "rounds" / str(rnd)
    mark = rdir / "best_ball.json"
    if mark.exists():
        return json.loads(mark.read_text())
    if rdir.exists() and any((rdir / w["label"] / "agent.log").exists() for w in s["roster"]):
        return None  # builds already began: never reset work mid-round
    labels = [w["label"] for w in roster]
    board = c.board()
    entries = board.get("entries", [])
    source, manual = s.get("start_from"), True
    if source not in labels:
        source, manual = None, False
        if s.get("best_ball"):
            top = next((e for e in entries if not e.get("dq")), None)
            source = top["label"] if top and top["label"] in labels else None
    if not source:
        return None
    br = c.branch(source)
    if subprocess.run(["git", "-C", c.project, "rev-parse", "--verify", br], capture_output=True).returncode:
        return None  # it has no branch yet (round 1): nothing to start from
    sha = git(c.project, "rev-parse", br)
    entry = next((e for e in entries if e["label"] == source), {})
    tags = {}
    for w in roster:
        label = w["label"]
        if label == source:
            continue
        wt = c.ensure_worktree(label, s.get("base", "main"))
        if git(wt, "status", "--porcelain"):
            git(wt, "add", "-A")
            git(wt, "commit", "-qm", f"compete {c.slug} {label}: kept before round {rnd} started from {source}")
        tag = own_tag(c, label, rnd)
        if subprocess.run(["git", "-C", wt, "rev-parse", "--verify", f"refs/tags/{tag}"], capture_output=True).returncode:
            git(wt, "tag", tag, "HEAD")
        git(wt, "reset", "-q", "--hard", sha)
        tags[label] = tag
    rec = {"round": rnd, "source": source, "manual": manual, "sha": sha, "score": entry.get("score"),
           "summary": entry.get("summary", ""), "tags": tags}
    rdir.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps(rec, indent=1))
    if manual:
        c.unset("start_from")
    score = f" ({entry['score']:.1f})" if isinstance(entry.get("score"), (int, float)) else ""
    c.event(rnd, "best_ball", source, f"everyone starts round {rnd} from {source}'s entry{score}")
    return rec


def best_ball_note(bb, label):
    """The prompt's section about this round's common start."""
    if not bb:
        return ""
    if label == bb["source"]:
        return ("\n## Best ball\nYour entry is the starting point for everyone this round; stay ahead.")
    score = f", which scored {bb['score']:.1f}" if isinstance(bb.get("score"), (int, float)) else ""
    summary = f" (the judge's summary: {bb['summary']})" if bb.get("summary") else ""
    return (f"\n## Best ball\nThis round every competitor starts from {bb['source']}'s entry{score}{summary}. "
            f"Your branch now holds that code; your own previous version is tagged {bb['tags'].get(label, '')}. "
            "Improve on it: fix what the judges' nudges say, and take it further than the others will.")


def build_entry(c, s, rnd, i, who, bb, timeout):
    """One competitor's build for round `rnd` in rounds/<rnd>/<label>/: its agent run (resumed after
    an error, nudged back to work if it quits early with nothing done), the commit, the diff and
    the harness. A build that already has its harness.log (before a restart) is reused."""
    rdir = c.dir / "rounds" / str(rnd)
    label = who["label"]
    out = rdir / label
    (out / "evidence").mkdir(parents=True, exist_ok=True)
    wt = c.ensure_worktree(label, s.get("base", "main"))
    done = out / "harness.log"
    if done.exists():  # built and tested before a restart: reuse it
        ok = done.read_text().splitlines()[1:2] == ["exit 0"]
        return {"label": label, "model": who["model"], "kind": who["kind"], "dir": str(out),
                "branch": c.branch(label), "sha": git(wt, "rev-parse", "--short", "HEAD"), "harness_ok": ok}
    if (out / "submission.md").exists() and (out / "diff.patch").exists():
        # It handed in before a restart (the runner died while the entry waited to be measured):
        # measure it, do not build it again.
        c.event(rnd, "resumed", label, "handed in before the restart: measuring it, not rebuilding")
        return measure_entry(c, s, rnd, i, who, out, wt, git(wt, "rev-parse", "--short", "HEAD"))
    wait_for_leftovers(c, rnd, label, wt, timeout)
    before = git(wt, "rev-parse", "HEAD")
    wait_for_memory(c, rnd, label, "building", s.get("min_free_gb"))
    c.event(rnd, "start", label, f"{who['kind']}:{who['model']} building")
    app = f"compete-{c.slug}-{label.lower()}"
    ensure_private(c)
    shared = stage_shared(c)
    notes = notes_path(c, label)
    notes.parent.mkdir(parents=True, exist_ok=True)
    if not notes.exists():
        notes.write_text(f"# {label}'s lab notebook\n\nPrivate to {label}, kept across rounds. Newest entry last.\n")
    prompt = competitor_prompt(c, s, label, rnd, wt, out, who, bb)
    (out / "prompt.md").write_text(prompt)
    raw = out / "agent.raw.log" if who["kind"] in AGENT_KINDS else None
    argv, env = claude_cmd(prompt, who["model"], who["kind"],
                           app, wt, add_dirs=[out, shared, notes.parent], max_output=who.get("max_output"), lean=bool(who.get("lean")), context=who.get("context"),
                           raw_log=raw, deny=rival_denies(c, s, label))
    env.update(COMPETE_LABEL=label, COMPETE_ROUND=str(rnd))   # board.py reads as this competitor, this build
    rec = traces.run_record(who["kind"], who["model"], argv, env, prompt, timeout, who)
    resumes = 0
    deadline = time.time() + timeout
    began = time.time()
    bail = out / "BAIL"
    res, session, error, timed_out, bailed = run_agent(argv, env, wt, out / "agent.log", timeout, bail=bail)
    nudges = 0
    for _ in range(7):  # a crash, or quitting early with nothing done, is not the end of a round
        left = deadline - time.time()
        if bailed or timed_out or not session or left < 300:
            break
        idle = not error and git(wt, "rev-parse", "HEAD") == before and not git(wt, "status", "--porcelain")
        if error:
            c.event(rnd, "resumed", label, f"after an error: {res[:160]}")
            prompt = (f"Your last step failed with: {res[:400]}\nCarry on from where you were. Make "
                      "smaller changes (small Edit calls, never a whole file at once), then finish as instructed.")
        elif idle and left > 900 and nudges < 2:
            # A run that stops with most of its time left and nothing changed (a garbled last
            # reply, or giving up) wastes the round: send it back to work, twice at most.
            nudges += 1
            c.event(rnd, "resumed", label, f"stopped early with nothing changed and {left / 60:.0f} min left: told to keep going")
            prompt = (f"You stopped with {left / 60:.0f} minutes of this round left and no changes made: "
                      "nothing is committed on your branch, so your entry would be judged as the starting "
                      "point. Keep going: make a concrete improvement, run the harness, commit, then finish.")
        else:
            break
        resumes += 1
        argv, env = claude_cmd(
            prompt,
            who["model"], who["kind"], app, wt, add_dirs=[out, shared, notes.parent],
            max_output=who.get("max_output"), resume=session, lean=bool(who.get("lean")), context=who.get("context"),
            raw_log=raw, deny=rival_denies(c, s, label))
        env.update(COMPETE_LABEL=label, COMPETE_ROUND=str(rnd))
        res, session, error, timed_out, bailed = run_agent(argv, env, wt, out / "agent.log", left, append=True, bail=bail)
    if notes.exists():   # the notebook as this build left it, archived with the round
        (out / "notes.md").write_text(notes.read_text())
    seen = peeks(c, s, label, out / "agent.log")
    if seen:
        (out / "peeks.json").write_text(json.dumps(seen, indent=1))
        c.event(rnd, "peeked", label, f"{len(seen)} tool calls named rivals' or private files: " + "; ".join(seen[:3]))
    raw_runs = reuse.raw_harness_calls(s, out / "agent.log")
    if raw_runs:
        c.event(rnd, "raw_selfcheck", label, f"{len(raw_runs)} harness runs bypassed `compete.py selfcheck`: {raw_runs[0][:120]}")
    traces.finish_record(rec, out, out / "agent.log",
                         "bailed" if bailed else "timed_out" if timed_out else "error" if error else "finished",
                         resumes, session)
    if bailed:
        c.event(rnd, "bailed", label, f"stopped by the owner after {max(1, round((time.time() - began) / 60))} min")
    if git(wt, "status", "--porcelain"):
        git(wt, "add", "-A")
        git(wt, "commit", "-qm", f"compete {c.slug} {label}: round {rnd} (uncommitted work)")
    if bailed and not res:
        res = "(the build was stopped before a final reply: judge the branch as it stands)"
    (out / "submission.md").write_text(res or "(no submission: the agent produced no final reply)")
    left_over = reuse.stop_selfchecks(out)   # the build is over: a self-check now would measure for nobody
    if left_over:
        c.event(rnd, "selfcheck_stopped", label, f"{left_over} self-check(s) still queued or running at the end of the build: stopped")
    sha = git(wt, "rev-parse", "--short", "HEAD")
    (out / "diff.patch").write_text(git(wt, "diff", f"{s.get('base', 'main')}...HEAD"))
    c.event(rnd, "submitted", label, f"{sha}" + (" (no new commits)" if git(wt, "rev-parse", "HEAD") == before else ""))
    return measure_entry(c, s, rnd, i, who, out, wt, sha)


AGENT_PROGRAMS = ("claude", "codex", "agy")


def _is_agent(pid):
    """An agent CLI (claude, codex, agy, or agents.py driving one), not a script an agent left running."""
    try:
        argv = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    words = [os.path.basename(a.decode(errors="replace")) for a in argv[:3] if a]
    return any(w in AGENT_PROGRAMS or w == "agents.py" for w in words[:2])


def leftover_runs(wt):
    """Pids of agent processes working in the worktree `wt` (their cwd is in it), other than this one: an
    agent left running by a runner that died. Background scripts an agent started are not counted (a
    competitor's 30-hour poller must not hold its next build)."""
    out, me = [], os.getpid()
    try:
        root = str(pathlib.Path(wt).resolve())
        for d in pathlib.Path("/proc").iterdir():
            if not d.name.isdigit() or int(d.name) == me:
                continue
            try:
                cwd = os.readlink(d / "cwd")
            except OSError:
                continue
            if (cwd == root or cwd.startswith(root + "/")) and _is_agent(d.name):
                out.append(int(d.name))
    except OSError:
        pass
    return out


def wait_for_leftovers(c, rnd, label, wt, timeout, poll=30):
    """A restart must not start a second agent in a worktree an earlier runner's agent is still working
    in (both would write the same files and the same agent.log): wait for it, up to one build's time."""
    told, start = False, time.time()
    while time.time() - start < timeout:
        pids = leftover_runs(wt)
        if not pids:
            return
        if not told:
            c.event(rnd, "waiting", label, f"an earlier run is still working in its worktree (pids {', '.join(map(str, pids[:5]))}): "
                                           "waiting for it to end before building")
            told = True
        time.sleep(poll)


def measure_entry(c, s, rnd, i, who, out, wt, sha):
    """The harness on a handed-in entry (or an earlier identical measurement reused): the entry row."""
    label = who["label"]
    port = 18700 + rnd * 10 + i
    cmd = s["harness"].format(worktree=wt, out=out / "evidence", port=port)
    entry = {"label": label, "model": who["model"], "kind": who["kind"], "dir": str(out),
             "branch": c.branch(label), "sha": sha, "category_rule": True}
    try:
        k = reuse.key(c, s, wt) if s.get("reuse", True) else None
    except Exception as e:  # noqa: BLE001 -- no reuse, never a failed build
        k = None
        c.event(rnd, "error", "compete", f"{label}: no measurement key ({e!r}); measuring")
    src = reuse.find(c, k, judged=True)
    if src:   # an identical entry was measured: copy its evidence, still judge it
        reuse.copy_evidence(c, src["path"], out / "evidence", src["label"], label)
        old = src["path"].parent / "harness.log"
        body = old.read_text(errors="replace").split("\n", 2)[2] if old.exists() else ""
        (out / "harness.log").write_text(
            f"$ {cmd}\nexit 0\n(an identical entry, with the same files the harness reads and the same harness, was measured "
            f"earlier in this competition: its result is used here and nothing was measured again)\n"
            + reuse.rewrite_log(c, body, src["label"], label))
        c.event(rnd, "reused", label, f"identical to {src['label']} round {src['round']}: {src['dir']} copied, harness not run")
        c.event(rnd, "harness", label, "exit 0 (reused)")
        return dict(entry, harness_ok=True, reused=src["label"])
    wait_for_memory(c, rnd, label, "its harness",
                    s.get("min_free_gb"))
    h = run_harness(cmd, c.project, lock=s.get("harness_lock", True), label=label,
                    timeout_min=float(s.get("harness_timeout_min") or 30))
    (out / "harness.log").write_text(f"$ {cmd}\nexit {h.returncode}\n{h.stdout}\n{h.stderr}")
    c.event(rnd, "harness", label, f"exit {h.returncode}")
    if h.returncode == 0:
        reuse.record(c, k, "judged", label, rnd, out / "evidence", 0)
    return dict(entry, harness_ok=h.returncode == 0)


def run_judges(c, s, rnd, entries, jroot, reference=None, what=None):
    """Every judge scores `entries` (blind: labels and folders), its prompt, log and run record
    in jroot/judge-<name>/. With `reference` (rolling rounds), already-judged entries are shown
    for calibration and not re-scored. Returns the verdicts; raises when no judge answered."""
    verdicts = []
    for j in s["judges"]:
        c.event(rnd, "judging", j["name"], what or "scoring entries")
        jdir = jroot / f"judge-{j['name'].lower()}"
        jdir.mkdir(parents=True, exist_ok=True)
        jprompt = judge_prompt(c, s, j, rnd, entries, reference)
        (jdir / "prompt.md").write_text(jprompt)
        argv, env = claude_cmd(jprompt, j["model"], "claude", "", c.project,
                               add_dirs=[c.dir / "rounds"], tools=["Read", "Glob", "Grep", "Bash(ls:*)", "Bash(cat:*)"])
        jrec = traces.run_record("claude", j["model"], argv, env, jprompt, 3600)
        for attempt in range(2):
            jrec["attempts"] = attempt + 1
            res = run_agent(argv, env, jroot, jdir / "judge.log", 3600)[0]
            traces.finish_record(jrec, jdir, jdir / "judge.log", "finished" if res else "error")
            try:
                verdicts.append(dict(parse_json(res), _judge=j["name"]))
                break
            except (ValueError, json.JSONDecodeError) as e:
                c.event(rnd, "error", j["name"], f"unreadable verdict ({e}), retrying")
    if not verdicts:
        raise RuntimeError("no judge returned a verdict")
    return verdicts


def score_entries(c, s, entries, verdicts, rnd, board):
    """The verdicts as scored rows (one per entry, its judge.json written), after the board's
    moderation, confirmed uses and open problems. `board` is the leaderboard before."""
    bd = Board(c.dir)
    bd.moderate([d for v in verdicts for d in (v.get("moderation") or [])])
    bd.update_categories([x for v in verdicts for x in (v.get("categories") or []) if isinstance(x, dict)],
                         [x for v in verdicts for x in (v.get("merge") or []) if isinstance(x, dict)])
    if feed_mod.mode(s) == "feed":   # shared (or rewritten) just now: route it to each competitor
        feed_mod.score_posts(c, s, bd.posts(), [w["label"] for w in s.get("roster", []) if not w.get("benched")], rnd=rnd)
    done = {(x["post"], x["by"]) for x in bd.credits() if x["kind"] == "confirmed"}
    rounds_of = {e["label"]: e.get("round") or rnd for e in entries}
    ruled = {e["label"] for e in entries if e.get("category_rule")}   # built under the category rule
    cat_of = {p["id"]: board_mod.category_of(p) for p in bd.posts()}
    for v in verdicts:
        for u in v.get("confirmed_uses") or []:
            key = (u.get("post"), u.get("by"))
            made, chose = bd.choice(key[1], rounds_of.get(key[1], rnd))
            if (feed_mod.mode(s) == "categories" and (made or key[1] in ruled)
                    and cat_of.get(key[0], board_mod.UNIVERSAL) not in (board_mod.UNIVERSAL, chose)):
                continue   # a post it could not read this build: not a use
            if key not in done:
                try:
                    bd.credit(key[0], key[1], "confirmed", f"confirmed by {v.get('_judge', 'the judge')}", rnd)
                    done.add(key)
                except SystemExit:
                    pass
        for t in (v.get("open_problems") or [])[:3]:
            bd.post(f"judge {v.get('_judge', '')}".strip(), "open_problem", t, rnd, status="visible")
    with_board = bool(bd.posts())
    contrib = bd.contribution([e["label"] for e in entries])
    weights = rubric_weights(c, s)
    prev = {e["label"]: e["score"] for e in board.get("entries", [])}
    rows = []
    for e in entries:
        vs = [next((x for x in v["entries"] if x["label"] == e["label"]), None) for v in verdicts]
        vs = [x for x in vs if x]
        dq_reasons = [] if e["harness_ok"] else ["harness failed"]
        for x in vs:
            if x.get("dq"):
                dq_reasons += x.get("dq_reasons") or ["judge disqualified it"]
        axes = {}
        for x in vs:
            for name, a in (x.get("axes") or {}).items():
                axes.setdefault(name, []).append(a)
        axes.pop(CONTRIBUTION, None)
        merged = {}
        if with_board and CONTRIBUTION in weights:
            n = contrib.get(e["label"], 0)
            merged[CONTRIBUTION] = {"score": min(10.0, 3.0 * n), "weight": weights[CONTRIBUTION],
                                    "why": f"{n} confirmed use(s) of its board posts by other competitors"}
        for name, lst in axes.items():
            sc = sum(float(a.get("score", 0)) for a in lst) / len(lst)
            merged[name] = {"score": round(sc, 2), "weight": weight_for(name, weights),
                            "why": " / ".join(a.get("why", "") for a in lst)}
        unweighted = [n for n, a in merged.items() if not a["weight"]]
        if unweighted:
            c.event(e.get("round") or rnd, "error", "compete",
                    f"{e['label']}: the judge scored {', '.join(unweighted)} with no weight in the rubric "
                    f"({', '.join(weights) or 'no weights found'}): those axes do not count")
        score, werr = weighted_score(merged)
        if werr:
            c.event(e.get("round") or rnd, "error", "compete", f"{e['label']}: {werr}")
        dq = bool(dq_reasons)
        ev = sorted(str(p.relative_to(c.dir)) for p in (pathlib.Path(e["dir"]) / "evidence").rglob("*.png"))
        rows.append({"label": e["label"], "model": e["model"], "kind": e["kind"],
                     "score": 0.0 if dq else round(score, 2), "raw_score": round(score, 2),
                     "previous": prev.get(e["label"]), "dq": dq, "dq_reasons": dq_reasons,
                     "axes": merged, "summary": " / ".join(x.get("summary", "") for x in vs),
                     "nudges": [n for x in vs for n in x.get("nudges", [])],
                     "branch": e["branch"], "sha": e["sha"], "evidence": ev})
        (pathlib.Path(e["dir"]) / "judge.json").write_text(json.dumps(rows[-1], indent=1))
    return rows


def compete_round(c, s, rnd):
    rdir = c.dir / "rounds" / str(rnd)
    # A benched competitor sits this round out; its earlier rounds stay on the board.
    roster = [w for w in s["roster"] if not w.get("benched")]
    if not roster:
        raise RuntimeError("every competitor is benched: bring one back")
    bb = best_ball(c, s, rnd, roster)
    timeout = int(s.get("timeout_min", 60)) * 60

    def one(i, who):
        return build_entry(c, s, rnd, i, who, bb, timeout)

    with cf.ThreadPoolExecutor(len(roster)) as ex:
        entries = list(ex.map(lambda a: one(*a), enumerate(roster)))
    if c.stopped():
        return None

    if human.is_human(s):
        # A person judges: wait (durably) for their verdict file, then score from it (human.py).
        verdict = human.wait_for_verdict(c, s, rnd, entries, now)
        if verdict is None:
            return None
        c.save(status="judging")
        human.publish_board(c)
        board = c.board()
        rows = human.rows(c, s, entries, verdict, board)
        c.event(rnd, "judged", human.judge_name(s), f"round {rnd} scored by {verdict.get('by') or human.judge_name(s)}")
    else:
        c.save(status="judging")
        # Blind: judges see labels and folders only, in a shuffled-but-stable order.
        blind = sorted(entries, key=lambda e: hash((c.slug, rnd, e["label"])) % 997)
        verdicts = run_judges(c, s, rnd, blind, rdir)
        board = c.board()
        rows = score_entries(c, s, entries, verdicts, rnd, board)
        rows.sort(key=lambda r: -r["score"])
    # Which model produced each round's score: a competitor's model can change between rounds.
    hist = board.get("history", []) + [{"round": rnd, "label": r["label"], "score": r["score"], "dq": r["dq"],
                                        "model": r["model"], "kind": r["kind"],
                                        **({"judge": "human"} if r.get("judge") == "human" else {})}
                                       for r in rows]
    c.write_board({"round": rnd, "updated": now(), "target": s["target"], "entries": rows, "history": hist})
    for r in rows:
        c.event(rnd, "scored", r["label"], f"{r['score']:.2f}" + (" DQ" if r["dq"] else ""))
    # Keep the round: its entries' commits tagged, its traces archived outside the repo.
    try:
        traces.archive(c, c.spec(), c.board(), rounds=[rnd])
    except Exception as e:  # noqa: BLE001 -- archiving never stops a competition
        c.event(rnd, "error", "compete", f"archiving the round failed: {e!r}")
    return rows


def cmd_run(c):
    s = c.spec()
    if c.ended():
        # Never restart an ended competition (a reboot, a hand-started runner): Keep going clears ENDED first.
        print(f"{c.slug} was ended by its owner: not running it (Keep going in Party starts it again)", flush=True)
        return
    (c.dir / "STOP").unlink(missing_ok=True)
    try:
        human.check(s)
    except RuntimeError as e:
        c.save(status="failed")
        c.event(int(s.get("round") or 0), "error", "compete", str(e))
        raise
    c.save(status="running", started=s.get("started") or now())
    if bracket.is_bracket(s) or arena.is_arena(s):
        # Agents write bots; the bots play a knockout bracket (bracket.py) or free-for-all rounds (arena.py).
        try:
            (arena if arena.is_arena(s) else bracket).run(sys.modules.get(__name__) or types.SimpleNamespace(**globals()), c)
        except Exception as e:
            c.save(status="failed")
            c.event(c.spec().get("round", 0), "error", "compete", repr(e))
            raise
        return
    if s.get("rolling"):
        # Each competitor at its own pace (rolling.py).
        import rolling
        try:
            # This module's functions as `cm` (a namespace over its globals: loaded by path or not).
            rolling.run(sys.modules.get(__name__) or types.SimpleNamespace(**globals()), c)
        except Exception as e:
            c.save(status="failed")
            c.event(c.spec().get("round", 0), "error", "compete", repr(e))
            raise
        return
    rnd = int(s.get("round") or 0)
    start = rnd if rnd and int(c.board().get("round") or 0) < rnd else rnd + 1
    try:
        rnd = start
        while rnd <= int(c.spec()["max_rounds"]):  # re-read: max_rounds and target may change mid-run
            c.save(status="running", round=rnd)
            s = c.spec()
            rows = compete_round(c, s, rnd)
            if rows is None or c.stopped():
                c.save(status="stopped")
                c.event(rnd, "stopped", "compete", "stopped by request")
                return
            top = rows[0]
            if not top["dq"] and top["score"] >= float(s["target"]):
                c.save(status="done", winner=top["label"])
                c.event(rnd, "winner", top["label"], f"{top['score']:.2f} ≥ {s['target']}")
                return
            rnd += 1
        top = c.board()["entries"][0]
        c.save(status="done", winner=None if top["dq"] else top["label"])
        c.event(rnd - 1, "finished", "compete",
                f"max rounds reached; best {top['label']} {top['score']:.2f}")
    except Exception as e:
        c.save(status="failed")
        c.event(c.spec().get("round", 0), "error", "compete", repr(e))
        raise


TEMPLATE = {
    "title": "", "goal": "", "status": "setup", "round": 0, "max_rounds": 3, "target": 9.0,
    "base": "main", "harness": "", "timeout_min": 60,
    "roster": [{"label": "P1", "kind": "claude", "model": "opus"},
               {"label": "P2", "kind": "gateway", "model": "local"}],
    "judges": [{"name": "Fable", "model": "fable", "focus": "everything"}],
    "started": None, "updated": None, "winner": None,
}


def rescore(c, write=True):
    """Re-score every judged entry from its saved judge.json with the weights rubric_weights gives
    now (competition.yaml `axes`, else the rubric), Contribution included where the rubric has
    it: each judge.json, the leaderboard's entries and history, and the traces manifest. The old
    files go to rounds/.rescore-<time>/ first. Returns [(round, label, old, new)]."""
    import shutil
    s, board = c.spec(), c.board()
    weights = rubric_weights(c, s)
    if sum(weights.values()) <= 0:
        raise SystemExit(f"no weights for {c.slug}: set `axes` in competition.yaml")
    bd = Board(c.dir)
    posts = {p["id"]: p for p in bd.posts()}
    changes, files = [], {}
    for f in sorted((c.dir / "rounds").glob("*/*/judge.json")):
        if not f.parent.parent.name.isdigit() or f.parent.name.startswith("judge-"):
            continue
        rnd, label = int(f.parent.parent.name), f.parent.name
        j = json.loads(f.read_text())
        axes = {k: dict(v) for k, v in (j.get("axes") or {}).items() if isinstance(v, dict)}
        if CONTRIBUTION in weights and CONTRIBUTION not in axes and any(int(x["round"]) <= rnd for x in posts.values()):
            pairs = {(x["post"], x["by"]) for x in bd.credits()
                     if x["kind"] == "confirmed" and x["post"] in posts and int(x.get("round", 0)) <= rnd
                     and x["by"] != posts[x["post"]]["author"] and posts[x["post"]]["author"] == label
                     and int(x.get("round", 0)) > int(posts[x["post"]]["round"])}
            axes[CONTRIBUTION] = {"score": min(10.0, 3.0 * len(pairs)), "weight": 0,
                                  "why": f"{len(pairs)} confirmed use(s) of its board posts by other competitors"}
        for name, a in axes.items():
            a["weight"] = weight_for(name, weights)
        raw, _ = weighted_score(axes)
        new = dict(j, axes=axes, raw_score=round(raw, 2), score=0.0 if j.get("dq") else round(raw, 2))
        changes.append((rnd, label, j.get("score"), new["score"]))
        files[f] = (j, new)
    if not write:
        return changes
    backup = c.dir / "rounds" / f".rescore-{time.strftime('%Y%m%dT%H%M%S')}"
    backup.mkdir(parents=True)
    for name in ("leaderboard.json", "competition.yaml"):
        if (c.dir / name).exists():
            shutil.copy2(c.dir / name, backup / name)
    for f, (old, new) in files.items():
        dst = backup / f.relative_to(c.dir / "rounds")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        f.write_text(json.dumps(new, indent=1))
    by_round = {(int(f.parent.parent.name), f.parent.name): (old, new) for f, (old, new) in files.items()}
    for h in board.get("history", []):
        got = by_round.get((int(h.get("round") or 0), h.get("label")))
        if got:
            h["score"] = got[1]["score"]
    entries = []
    for e in board.get("entries", []):
        # the judged entry it shows: same label and commit (and round, rolling), the closest old score
        cands = [(abs(float(o.get("score") or 0) - float(e.get("score") or 0)), -r, n)
                 for (r, lab), (o, n) in by_round.items()
                 if lab == e["label"] and o.get("sha") == e.get("sha") and e.get("round") in (None, r)]
        if cands:
            n = min(cands, key=lambda x: (x[0], x[1]))[2]
            e = dict(e, score=n["score"], raw_score=n["raw_score"], axes=n["axes"])
        entries.append(e)
    board["entries"] = sorted(entries, key=lambda r: -r.get("score", 0))
    c.write_board(board)
    moved = [x for x in changes if x[2] != x[3]]
    c.event(int(board.get("round") or s.get("round") or 0), "rescored", "compete",
            f"re-scored with the rubric's weights ({', '.join(f'{k} {v:g}' for k, v in weights.items())}): "
            f"{len(moved)} of {len(changes)} entries changed; old files in {backup.relative_to(c.dir)}")
    try:
        traces.archive(c, c.spec(), c.board())
    except Exception as ex:  # noqa: BLE001
        c.event(int(board.get("round") or 0), "error", "compete", f"archiving after the re-score failed: {ex!r}")
    return changes


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("init", "run", "status", "stop", "archive", "rescore", "rescore-dry",
                                                  "selfcheck"):
        sys.exit(__doc__)
    c = Comp(sys.argv[2], sys.argv[3])
    op = sys.argv[1]
    if op == "selfcheck":
        sys.exit(reuse.selfcheck(sys.modules[__name__], c, deliver_inbox=lambda label, rnd: inbox_text(c, label, rnd)))
    if op == "init":
        c.dir.mkdir(parents=True, exist_ok=True)
        if not (c.dir / "competition.yaml").exists():
            base = git(c.project, "branch", "--show-current") or "main"
            (c.dir / "competition.yaml").write_text(yaml.safe_dump(dict(TEMPLATE, base=base), sort_keys=False))
        for f in ("brief.md", "rubric.md"):
            (c.dir / f).touch()
        (c.dir / ".gitignore").write_text("rounds/\nnotes/\nshared/\n.shared*\nSTOP\nENDED\n*.tmp\nrunner.pid\n.board.lock\n.feedback.lock\n"
                                          "inbox/\nfeed.jsonl\nmeasured.jsonl\n.measured.lock\n")
        print(c.dir)
    elif op == "run":
        cmd_run(c)
    elif op == "archive":
        root = traces.archive(c, c.spec(), c.board())
        size = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
        print(f"{root} ({size / 1048576:.1f} MB)")
    elif op in ("rescore", "rescore-dry"):
        for rnd, label, old, new in rescore(c, write=op == "rescore"):
            print(f"round {rnd} {label}: {old} -> {new}")
    elif op == "stop":
        (c.dir / "STOP").touch()
        print("will stop after the current step")
    else:
        s, b = c.spec(), c.board()
        print(f"{s['title']} — {s['status']}, round {s['round']}/{s['max_rounds']}, target {s.get('target')}"
              + (f", bracket: {(bracket.Bracket(None, c).load() or {}).get('phase', 'building')}" if bracket.is_bracket(s) else "")
              + (f", arena: {(arena.Arena(None, c).load() or {}).get('phase', 'building')}" if arena.is_arena(s) else ""))
        for i, e in enumerate(b.get("entries", []), 1):
            print(f"{i}. {e['label']} {e['model']:<10} {e['score']:5.2f}{'  DQ' if e['dq'] else ''}  {e['summary'][:80]}")


if __name__ == "__main__":
    main()
