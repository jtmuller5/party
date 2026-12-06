"""Loaders: scripts a loop keeps in `.party/loops/<slug>/load/`, run before each of its runs.

2026-11-20: "I want to update loops so they can have loading scripts that run before
the main loop content. The output should be passed into the session context when the run
begins." A run used to spend its first tool calls fetching the same things every time (a
feed, a queue, a status page); a loader fetches it with no model and the run starts with
the answer in its prompt.

THE CONTRACT
- Every file directly in `load/` is a loader, run in name order (so `10-feed.sh` before
  `20-queue.py`). An executable runs as itself (its shebang); otherwise `.sh` runs with
  bash and `.py` with python3. Anything else (README.md, a data file) is skipped.
- It runs in the RUN DIRECTORY, the folder the run stands in, on the loop's machine, with
  `GUS_LOOP_DIR` (its folder), `GUS_RUN_DIR`, `GUS_LOOP_ID` and `GUS_LOOP_NAME` set and
  nothing on stdin.
- Its stdout and stderr go into the run's prompt, cut at OUT_MAX characters each, with its
  exit code and how long it took. A loader that fails or times out is reported and the run
  still starts: a dead feed is worth knowing about, not worth losing a run to.
- Each has STEP_TIMEOUT seconds (where the machine has `timeout`), and all of them
  together TOTAL_TIMEOUT.

Runs in the prompt build, which is already off the request thread (`_prepare_and_queue`),
so a slow loader delays the run, never the Run now button.
"""
from __future__ import annotations

import shlex
import subprocess

from fastapi import APIRouter, HTTPException

from .goals import _ssh_argv
from . import loopdir

router = APIRouter()

DIR = "load"
STEP_TIMEOUT = 120
TOTAL_TIMEOUT = 600
OUT_MAX = 6000
HEAD = "loaded before this run"
_START = "__GUS_LOAD__"
_END = "__GUS_LOAD_END__"
_NONE = "__GUS_LOAD_NONE__"


def _script(workdir: str, slug: str, loop_id: str, name: str) -> str:
    d = shlex.quote(loopdir.rel(slug) + "/" + DIR)
    return f"""
cd {shlex.quote(workdir)} 2>/dev/null || exit 9
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 8
[ -d {d} ] || {{ echo {_NONE}; exit 0; }}
export GUS_RUN_DIR="$PWD" GUS_LOOP_DIR="$PWD/{loopdir.rel(slug)}"
export GUS_LOOP_ID={shlex.quote(loop_id)} GUS_LOOP_NAME={shlex.quote(name)}
t=""; command -v timeout >/dev/null 2>&1 && t="timeout {STEP_TIMEOUT}"
for p in {d}/*; do
  [ -f "$p" ] || continue
  f="${{p##*/}}"
  if [ -x "$p" ]; then cmd="$p"
  else case "$f" in *.sh) cmd="bash $p";; *.py) cmd="python3 $p";; *) continue;; esac
  fi
  echo "{_START} $f"
  out=$(mktemp); s=$(date +%s)
  $t $cmd </dev/null >"$out" 2>&1; rc=$?
  head -c {OUT_MAX} "$out"; size=$(wc -c <"$out" | tr -d ' '); rm -f "$out"
  echo; echo "{_END} $rc $(( $(date +%s) - s )) $size"
done
"""


def run(machine, workdir: str, slug: str, loop_id: str = "", name: str = "") -> list[dict]:
    """Run the loop's loaders; one dict per loader (name, code, seconds, size, output).

    [] when there is no load/ folder, the folder is not a git repo, or it cannot be
    reached (the folder block is missing from the prompt then too). A whole-batch
    timeout comes back as one entry with code None.
    """
    try:
        pr = subprocess.run(_ssh_argv(machine, _script(workdir, slug, loop_id, name)),
                            capture_output=True, text=True, timeout=TOTAL_TIMEOUT,
                            errors="replace")
    except subprocess.TimeoutExpired:
        return [{"name": "(all loaders)", "code": None, "seconds": TOTAL_TIMEOUT,
                 "size": 0, "output": f"stopped after {TOTAL_TIMEOUT} s in total"}]
    out = pr.stdout or ""
    if pr.returncode != 0 or _NONE in out:
        return []
    found = []
    for chunk in out.split(_START + " ")[1:]:
        head, _, rest = chunk.partition("\n")
        body, _, tail = rest.rpartition(_END + " ")
        bits = (tail.split() + ["", "", ""])[:3]
        try:
            code, secs, size = int(bits[0]), int(bits[1]), int(bits[2])
        except ValueError:  # cut off mid-loader
            code, secs, size = None, 0, 0
        found.append({"name": head.strip(), "code": code, "seconds": secs,
                      "size": size, "output": body.rstrip("\n")})
    return found


def block(slug: str, results: list[dict]) -> str:
    """The prompt's section for what the loaders printed; "" when there were none."""
    if not results:
        return ""
    where = loopdir.rel(slug) + "/" + DIR
    lines = [f"--- {HEAD} ({where}/) ---",
             "Party ran this loop's loaders in the run directory just now, before this run "
             "started. Their output is current: use it rather than fetching the same "
             f"thing again. To change what is loaded, edit the scripts in {where}/."]
    for r in results:
        code = r["code"]
        state = ("timed out" if code == 124 else "did not finish" if code is None
                 else f"exit {code}")
        lines += ["", f"### {r['name']} ({state}, {r['seconds']} s)"]
        lines.append(r["output"] or "(no output)")
        if r["size"] > OUT_MAX:
            lines.append(f"[cut: {r['size']:,} characters, the first {OUT_MAX:,} shown]")
    return "\n".join(lines)


def for_run(machine, workdir: str, slug: str, loop) -> str:
    """Run them and return the block. Never raises: a loader must not cost a run."""
    try:
        keys = loop.keys()
        return block(slug, run(machine, workdir, slug,
                               loop["id"] if "id" in keys else "",
                               loop["name"] if "name" in keys else ""))
    except Exception as exc:  # noqa: BLE001
        return f"--- {HEAD} ---\nThe loaders could not be run: {exc}"


# ------------------------------------------------------------------ the app's page
# "Setup scripts" in a loop's settings (2026-11-21: "setup scripts that run before
# every loop session ... in the loop folder ... the output sent as additional context").
# That is this module; the app lists them and runs them on demand, to see what the next
# run will be handed. Writing one is the builder chat's job.

RUNNABLE = (".sh", ".py")


@router.get("/loops/{loop_id}/loaders")
def list_loaders(loop_id: str):
    """The scripts in load/, in the order they run. [] with no load/ folder."""
    from . import loop_folder
    try:
        d = loop_folder.list_folder(loop_id, DIR)
    except HTTPException as e:
        if e.status_code == 404:
            return {"dir": None, "scripts": [], "skipped": []}
        raise
    files = sorted(d["files"], key=lambda f: f["name"])
    return {"dir": d["root"] + "/" + DIR,
            "scripts": [f for f in files if f["name"].endswith(RUNNABLE)],
            # An executable with no .sh/.py runs too; the listing cannot see the +x bit,
            # so other files are named as "may be skipped" rather than guessed at.
            "skipped": [f["name"] for f in files if not f["name"].endswith(RUNNABLE)]}


@router.post("/loops/{loop_id}/loaders/run")
def run_loaders(loop_id: str):
    """Run them now, exactly as before a run, and return what each printed."""
    from . import loop_files
    from . import loops
    from contextlib import closing
    m, wd, _ = loop_files._where(loop_id)
    with closing(loops._db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        slug = loopdir.slug_for(conn, loop)
        name = loop["name"]
    return {"results": run(m, wd, slug, loop_id, name), "max": OUT_MAX}
