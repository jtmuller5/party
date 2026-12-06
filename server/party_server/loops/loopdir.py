"""Each loop's own folder: `.party/loops/<slug>/` in the folder its runs stand in.

A LOOP IS A SMALL AGENT OF ITS OWN (2026-10-19), and an agent needs somewhere to keep
what it knows between runs. Until now a loop had its focus text in the database, the
project's shared .party/LOOP.md, and nowhere of its own: a job-search loop made itself an
`jobs/` folder in its project by hand, and the other loops of a project had nothing.

So every loop gets a folder, and its focus lives there:

    .party/loops/<slug>/LOOP.md     what this loop is for and how it works. THE SOURCE of
                                 the loop's prompt: `loops.prompt` is a cache of it, the
                                 way `projects.goal` caches .party/GOAL.md. A run edits it
                                 to improve the next run; the phone's edit writes it.
    .party/loops/<slug>/...         whatever the loop keeps: NOTES.md, lists, logs, scripts.

COMMITTED, NOT GITIGNORED (2026-10-19): a loop changing its own instructions shows
up as a diff that can be read and reverted. .party/LOOP.md stays as the project-wide "how
to work this repo" that hand sessions load too.

THE SLUG IS STORED (`loops.dir_slug`), set once from the name. Renaming a loop does not
move its folder, which would orphan everything in it. Two loops of one project with the
same name (one project had two "Job Search" loops) get the id's first six characters added.

Everything goes through `goals._ssh_argv`, content on stdin, paths quoted -- the same
rules as projfiles, so it works for a project on another machine.
"""
from __future__ import annotations

import re
import shlex
from pathlib import Path
import subprocess

from .goals import _ssh_argv

ROOT = ".party/loops"
TIMEOUT = 15
_MARK = "__GUS_LOOPDIR__"
_LIST = "__GUS_LOOPDIR_LS__"
_NOTES = "__GUS_LOOPDIR_NOTES__"
# How many entries the listing a prompt carries may have. A loop that keeps a file per
# day would otherwise list hundreds; the run can `ls` the rest.
LIST_MAX = 40
# How many paths are read back to build that listing. Generous, because the listing is
# grouped AFTER reading: a head cut on the sorted paths kept only the first 40 by name,
# so a folder with emails/ and candidates/ (a job-search loop, 72 files, 2026-10-31) was
# told about its dated output and not its NOTES.md, scan.py or send.py.
READ_MAX = 2000
# A subfolder with more files than this shows as one line: name, count, last by name.
DIR_FOLD = 3
# The loop's own NOTES.md, the same cap as a project's. Until 2026-11-03 the block said
# only "NOTES.md for where things stand", and a job-search loop's grew to 607 lines, most of
# them dated "State (run N)" sections a fresh run reads whole and mostly cannot use.
NOTES_MAX = 300
# The loop's LOOP.md is its prompt, sent whole to every fresh run and every new session,
# so its size is what costs, and lines do not measure it: a job-search loop's was 16 lines
# and 16k characters (2026-11-04), long paragraphs the 150-line cap never caught.
# 8,000 characters is about 2,000 tokens; the biggest live ones are ~7k.
LOOP_MAX_LINES = 150
LOOP_MAX_CHARS = 8000


class Unreachable(Exception):
    """The loop's folder could not be read or written."""


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:48].strip("-") or "loop"


def slug_for(conn, loop) -> str:
    """This loop's folder name, assigned and stored the first time it is asked."""
    have = loop["dir_slug"] if "dir_slug" in loop.keys() else ""
    if have:
        return have
    base = slugify(loop["name"])
    if loop["project_id"]:
        taken = {r["dir_slug"] for r in conn.execute(
            "SELECT dir_slug FROM loops WHERE project_id = ? AND id != ? "
            "AND dir_slug != ''", (loop["project_id"], loop["id"]))}
    else:
        taken = {r["dir_slug"] for r in conn.execute(
            "SELECT dir_slug FROM loops WHERE project_id IS NULL AND machine_id = ? "
            "AND workdir = ? AND id != ? AND dir_slug != ''",
            (loop["machine_id"], loop["workdir"] or "", loop["id"]))}
    slug = base if base not in taken else "%s-%s" % (base, loop["id"][:6])
    conn.execute("UPDATE loops SET dir_slug = ? WHERE id = ?", (slug, loop["id"]))
    conn.commit()
    return slug


def rel(slug: str) -> str:
    return "%s/%s" % (ROOT, slug)


def open_folder(machine, workdir: str, slug: str,
                seed: str) -> tuple[str, list[str], int]:
    """Make sure the folder and its LOOP.md exist; return (LOOP.md text, file names,
    lines in its NOTES.md, 0 when there is none).

    A missing LOOP.md is written from `seed` (the loop's prompt as the database holds
    it), so the first run of an existing loop finds its instructions where it is told
    they are. Raises Unreachable when the folder cannot be reached.
    """
    d = shlex.quote(rel(slug))
    f = shlex.quote(rel(slug) + "/LOOP.md")
    # ONLY IN A GIT REPO: the folder is meant to be committed, and a test's scratch
    # directory or a job standing in $HOME should not grow a .party/loops/ tree.
    script = (f"cd {shlex.quote(workdir)} 2>/dev/null || exit 9; "
              f"git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 8; "
              f"mkdir -p {d} || exit 7; "
              f"[ -f {f} ] || cat > {f}; "
              f"echo {_LIST}; (cd {d} && find . -type f -not -path './.*' "
              f"-not -path '*/__pycache__/*' "
              f"| sed 's|^\\./||' | LC_ALL=C sort | head -n {READ_MAX}); "
              f"echo {_NOTES}; cat {d}/NOTES.md {d}/notes.md 2>/dev/null | wc -l; "
              f"echo {_MARK}; cat {f}")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), input=seed.rstrip() + "\n",
                            capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise Unreachable("timed out") from exc
    out = pr.stdout or ""
    if pr.returncode != 0 or _MARK not in out or _LIST not in out or _NOTES not in out:
        raise Unreachable((pr.stderr or "").strip() or "exit %d" % pr.returncode)
    listing, text = out.split(_LIST, 1)[1].split(_MARK, 1)
    listing, count = listing.split(_NOTES, 1)
    files = [x for x in listing.strip().splitlines() if x.strip()]
    try:
        notes = int(count.strip() or 0)
    except ValueError:
        notes = 0
    return text.strip(), files, notes


def write_loop_md(machine, workdir: str, slug: str, text: str) -> bool:
    """Write the loop's LOOP.md (the phone's edit of its focus). False when the folder
    is not a git repo, which has no loop folder (see open_folder). Raises Unreachable."""
    d = shlex.quote(rel(slug))
    f = shlex.quote(rel(slug) + "/LOOP.md")
    script = (f"cd {shlex.quote(workdir)} 2>/dev/null || exit 9; "
              f"git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 8; "
              f"mkdir -p {d} && cat > {f}")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), input=text.rstrip() + "\n",
                            capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise Unreachable("timed out") from exc
    if pr.returncode == 8:
        return False
    if pr.returncode != 0:
        raise Unreachable((pr.stderr or "").strip() or "exit %d" % pr.returncode)
    return True


def _listing(files: list[str]) -> list[str]:
    """The folder's own files by name, then each subfolder: small ones file by file, a
    big one (a file per day or per run) as one line, so it never crowds out the rest."""
    files = [f for f in files if "__pycache__/" not in f]
    top = sorted((f for f in files if "/" not in f), key=str.lower)
    dirs: dict[str, list[str]] = {}
    for f in files:
        if "/" in f:
            dirs.setdefault(f.split("/", 1)[0], []).append(f)
    out = list(top)
    for name in sorted(dirs, key=str.lower):
        inside = sorted(dirs[name])
        if len(inside) <= DIR_FOLD:
            out += inside
        else:
            out.append(f"{name}/ ({len(inside)} files, last by name: "
                       f"{inside[-1].split('/', 1)[1]})")
    return out


def prompt_block(slug: str, files: list[str], notes_lines: int = 0,
                 focus: str = "") -> str:
    """What a run is told about its folder, right under its focus (`focus` is its
    LOOP.md text, measured for the size line)."""
    where = rel(slug)
    lines = _listing(files)
    shown = lines[:LIST_MAX]
    listing = "\n".join("  " + f for f in shown) if shown else "  (only LOOP.md)"
    if len(lines) > LIST_MAX or len(files) >= READ_MAX:
        listing += "\n  ... and more; ls the folder"
    return "\n".join([
        f"--- this loop's own folder: {where}/ ---",
        f"The focus above IS {where}/LOOP.md. It is what the next run is given, so "
        "when you learn something that would make the next run better (a sharper "
        "procedure, a source that works, a trap to avoid), edit it. Keep it under "
        f"{LOOP_MAX_LINES} lines and {LOOP_MAX_CHARS:,} characters, and keep it "
        "instructions, not a log.",
        *([f"LOOP.md is {len(focus):,} characters and {len(focus.splitlines())} lines, "
           f"over the cap: tighten it before anything else this run. Cut repetition "
           "and history, and move reference detail (lists, examples, past results) to "
           "NOTES.md or a file beside it that LOOP.md points to."]
          if len(focus) > LOOP_MAX_CHARS
          or len(focus.splitlines()) > LOOP_MAX_LINES else []),
        f"Everything else this loop needs to remember goes in {where}/ too: NOTES.md for "
        "where things stand and what you learned, and any lists, logs, seen-before "
        "records or scripts the job wants. Read what is there before you start.",
        f"Keep NOTES.md under {NOTES_MAX} lines and organised by topic, not by run: "
        "replace a stale fact in place, and put the story of a run in "
        f"{where}/journal/YYYY-MM-DD-<slug>.md (this loop's journal, in place of "
        "the project's journal/).",
        *([f"NOTES.md is {notes_lines} lines, over {NOTES_MAX}: trim it into shape "
           "before anything else this run. Fold durable facts from dated sections into "
           "the topic sections, move the rest to journal/, and keep every record the "
           "job dedupes against."] if notes_lines > NOTES_MAX else []),
        f"{where}/db/ holds this loop's DATABASES (a schema file and a data file "
        "each); when it has any, the databases block says how to add to them.",
        f"{where}/files/ holds files the user attached to this loop (documents, data, "
        "examples): read the ones that bear on the job. Leave them in place.",
        f"Scripts in {where}/load/ are LOADERS: Party runs them in name order, in the "
        "run directory, before every run of this loop, and puts what they print in the "
        "prompt (see the loaded block when there is one). When each run starts by "
        "fetching or checking the same thing, write a loader for it (a .sh or .py, or "
        "any executable; it gets GUS_LOOP_DIR and GUS_RUN_DIR; keep its output short, "
        "it is cut at 6,000 characters).",
        "Commit your changes to the folder with the rest of your work, by path. "
        "Knowledge about the whole project still belongs in .party/PROJECT.md and "
        ".party/NOTES.md, not here.",
        "Files in it now:",
        listing,
    ])


# WHERE THE ENGINE IS WRITTEN DOWN, for a run standing in some other project. The user,
# 2026-10-23: the loops should know the loop docs exist. Since 2026-11 a scheduled watch
# is a check script, not a cron job (loop_checks.py), so that is what a run is told.
PARTY_REPO = str(Path(__file__).resolve().parents[3])
GUS_REPO = PARTY_REPO   # the name older callers use
API = ""                # set by loops.setup


def gus_block(machine_name: str = "") -> str:
    """What every run is told about the loop docs and about check scripts."""
    return "\n".join([
        "--- how Party runs you, and check scripts ---",
        f"How Party runs a loop is written down in {PARTY_REPO}/docs/loop-engine.md: this "
        "folder, the review run, persistent sessions, the update each run writes, the "
        "failure streak, the clock. Read the section you need before you change how "
        "this loop works, or when the prompt above does something you do not "
        "understand.",
        "A loop is for work that needs judgement. When part of what this loop does every "
        "run is mechanical (run a command, compare a number, check something appeared), "
        "or the loop is mostly waiting for something to happen, write a CHECK SCRIPT "
        "instead of spending a run on it: a script in this loop's folder under checks/, "
        "headed `# schedule: <cron>`, which runs with no model and starts the loop only "
        "when it fires (exit 10, or its `# fire:` rule). The same doc explains them. "
        "Name it in your reply and note in this loop's NOTES.md what it now does.",
    ])
