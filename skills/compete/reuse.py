"""Reuse a measurement for an identical entry, and the competitor's self-check command.

REUSE. When every harness run needs one scarce device, an entry identical to one already measured
should not queue for it again. The KEY of a measurement is a hash of:

  - what the harness reads of the entry: the git tree of `measure_paths` (yaml, a list of paths in
    the entry's worktree; default: the whole tree), taken from the worktree AS IT IS (committed or
    not; files git ignores are not part of it);
  - the harness itself: the `harness` command line, and the git tree of `harness_paths` (yaml, paths
    in the project's main checkout, the harness's own code; default: the whole main checkout except
    .party/), again as the files are on disk now. A changed harness never reuses an older result.

A judged run reuses an earlier JUDGED measurement with the same key (any competitor, any round)
that exited 0; a self-check reuses any. The evidence is copied into the new entry's folder, the
source's label, branch and worktree are rewritten to the new entry's in the copied text files (the
judges stay blind and a competitor never learns whose entry it matched), and the entry is judged as
usual. Event `reused` (private, events.jsonl) names the source. `reuse: false` in the yaml turns it
off. Index: measured.jsonl (private).

SELF-CHECKS go through `compete.py selfcheck <project> <slug>` (the prompt gives the exact line),
which: refuses when the build it belongs to has ended (its entry was submitted); prints the
competitor's urgent inbox (feed mode); reuses an identical measurement; refuses a run over
`selfchecks_per_build` (yaml, default unlimited; reused results do not count); otherwise runs the
harness into rounds/<n>/<label>/selfcheck[-k]/ in its own process group, registered in
rounds/<n>/<label>/.selfchecks/, and stops it if the build ends while it runs or waits. The runner
also stops every registered self-check of a build when the build ends, so a self-check started in
the background cannot outlive its build and queue for the device for nobody (in one competition, 14
of 26 self-checks ran hours after their build had been judged).
"""
import fcntl
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

INDEX = "measured.jsonl"


def _tree(repo, paths=None, exclude=()):
    """The git tree hash of `paths` (or everything) in `repo`'s working copy, staged in a throwaway
    index so the repo's own index is never touched."""
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=str(pathlib.Path(td) / "index"))
        # a listed path that does not exist is simply not part of the tree (git add would refuse them all)
        spec = [p for p in paths if (pathlib.Path(repo) / p).exists()] if paths else ["."]
        if spec:
            spec += [f":(exclude){x}" for x in exclude]
            r = subprocess.run(["git", "-C", str(repo), "add", "-A", "--", *spec], env=env, capture_output=True, text=True)
            if r.returncode:
                return None
        t = subprocess.run(["git", "-C", str(repo), "write-tree"], env=env, capture_output=True, text=True)
        return t.stdout.strip() or None


def key(c, s, wt):
    """The measurement key of the worktree `wt` as it is now, or None when it cannot be computed."""
    import hashlib
    entry = _tree(wt, s.get("measure_paths"))
    harness = _tree(c.project, s.get("harness_paths"), exclude=() if s.get("harness_paths") else (".party",))
    if not entry or not harness:
        return None
    blob = json.dumps({"entry": entry, "harness": harness, "cmd": s.get("harness", "")}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _lock(c):
    f = open(c.dir / ".measured.lock", "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def record(c, k, kind, label, rnd, folder, exit_code):
    """Note a measurement the harness actually made (not a copy)."""
    if not k:
        return
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "key": k, "kind": kind, "label": label,
           "round": rnd, "dir": str(pathlib.Path(folder).resolve().relative_to(c.dir)), "exit": exit_code}
    with _lock(c), open(c.dir / INDEX, "a") as f:
        f.write(json.dumps(row) + "\n")


def find(c, k, judged):
    """The newest earlier measurement with key `k` that exited 0 (judged ones only when `judged`) and
    whose folder is still there, or None."""
    if not k or not (c.dir / INDEX).exists():
        return None
    rows = []
    for line in (c.dir / INDEX).read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    for r in reversed(rows):
        if r.get("key") == k and r.get("exit") == 0 and (r.get("kind") == "judged" or not judged):
            d = c.dir / r["dir"]
            if d.is_dir() and any(d.iterdir()):
                return dict(r, path=d)
    return None


TEXT = {".json", ".md", ".txt", ".log", ".csv", ".yaml", ".yml", ".html"}


def _rewrite(text, swaps):
    for a, b in swaps:
        text = text.replace(a, b)
    return text


def copy_evidence(c, src, dst, src_label, dst_label):
    """Copy a measured folder to `dst`, the source's worktree, branch and label rewritten to the new
    entry's in its text files, so neither the judges nor the competitor see whose entry it was."""
    swaps = [(str(c.worktree(src_label)), str(c.worktree(dst_label))), (c.branch(src_label), c.branch(dst_label))]
    label_rx = re.compile(rf"\b(?:{re.escape(src_label)}|{re.escape(src_label.lower())})\b")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=True)
    for p in dst.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in TEXT or p.stat().st_size > 20 << 20:
            continue
        t = p.read_text(errors="replace")
        new = _rewrite(t, swaps)
        if p.suffix == ".json":
            try:
                j = json.loads(new)
                if isinstance(j, dict) and str(j.get("label", "")).lower() == src_label.lower():
                    j["label"] = dst_label.lower() if j["label"] == src_label.lower() else dst_label
                    new = json.dumps(j, indent=1)
            except ValueError:
                pass
        else:   # a heading that names the entry ("# p3: measured")
            head, _, rest = new.partition("\n")
            new = label_rx.sub(dst_label.lower(), head) + ("\n" + rest if rest or _ else "")
        if new != t:
            p.write_text(new)
    (dst / "REUSED.md").write_text(
        "An identical entry (the same files the harness reads, the same harness) was measured earlier in this "
        "competition, so its result is used here instead of measuring it again.\n")


def rewrite_log(c, text, src_label, dst_label):
    text = _rewrite(text, [(str(c.worktree(src_label)), str(c.worktree(dst_label))),
                           (c.branch(src_label), c.branch(dst_label))])
    return re.sub(rf"\b{re.escape(src_label)}\b", dst_label, re.sub(rf"\b{re.escape(src_label.lower())}\b", dst_label.lower(), text))


# -- the self-check command ---------------------------------------------------------------------------

def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True


def build_ended(bdir):
    return (bdir / "submission.md").exists() or (bdir / "harness.log").exists()


def stop_selfchecks(bdir, grace=10):
    """Stop every self-check registered for a build (rounds/<n>/<label>/.selfchecks/). Returns how many
    were still running."""
    reg = bdir / ".selfchecks"
    n = 0
    for f in sorted(reg.glob("*.json")) if reg.is_dir() else []:
        try:
            j = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        live = [p for p in (j.get("pgid"), j.get("pid")) if p and _alive(p)]
        if live:
            n += 1
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for g in [j.get("pgid")]:
                try:
                    if g:
                        os.killpg(int(g), sig)
                except (ProcessLookupError, PermissionError, ValueError):
                    pass
            for p in [j.get("pid")]:
                try:
                    if p and int(p) != os.getpid():
                        os.kill(int(p), sig)
                except (ProcessLookupError, PermissionError, ValueError):
                    pass
            if sig == signal.SIGTERM and live:
                time.sleep(grace if any(_alive(p) for p in live) else 0)
        f.unlink(missing_ok=True)
    return n


def selfcheck_runs(bdir):
    """Self-checks this build actually ran (not reused, not refused)."""
    p = bdir / "selfchecks.jsonl"
    if not p.exists():
        return 0
    return sum(1 for line in p.read_text().splitlines() if '"ran": true' in line)


def selfcheck(cm, c, deliver_inbox=None):
    """`compete.py selfcheck`: the competitor's own harness run (see the module doc). Returns an exit code."""
    s = c.spec()
    label, rnd = os.environ.get("COMPETE_LABEL", ""), os.environ.get("COMPETE_ROUND", "")
    if not label or not rnd.isdigit():
        print("selfcheck runs inside a competitor's build (COMPETE_LABEL and COMPETE_ROUND are set by the runner)")
        return 2
    bdir = c.dir / "rounds" / rnd / label
    wt = c.worktree(label)
    if build_ended(bdir):
        print(f"Your round {rnd} build has ended (its entry was submitted): a self-check now would measure for nobody. Not running.")
        return 3
    if deliver_inbox:
        text = deliver_inbox(label, int(rnd))
        if text:
            print(text + "\n")
    k = key(c, s, wt) if s.get("reuse", True) else None
    n = 1
    while (bdir / ("selfcheck" if n == 1 else f"selfcheck-{n}")).exists():
        n += 1
    out = bdir / ("selfcheck" if n == 1 else f"selfcheck-{n}")
    log = bdir / "selfchecks.jsonl"

    def note(**kw):
        with open(log, "a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "out": out.name, **kw}) + "\n")

    src = find(c, k, judged=False)
    if src:
        copy_evidence(c, src["path"], out, src["label"], label)
        note(ran=False, reused=True)
        c.event(int(rnd), "reused", label, f"self-check: identical to {src['label']} round {src['round']} "
                                                       f"({src['kind']}): {src['dir']} copied, nothing measured")
        print(f"An identical entry (the same files the harness reads, the same harness) was measured earlier: its result "
              f"is in {out}, nothing was measured again (this does not count as a self-check).\n")
        summ = out / "summary.md"
        print(summ.read_text() if summ.exists() else "(see the folder)")
        return 0
    cap = s.get("selfchecks_per_build")
    done = selfcheck_runs(bdir)
    if cap is not None and done >= int(cap):
        note(ran=False, refused=True)
        print(f"Refused: you have used your {int(cap)} self-check{'s' if int(cap) != 1 else ''} for this build "
              f"(selfchecks_per_build: {int(cap)}). The device is shared by every competitor and judged runs come first. "
              "Commit what you have and finish: the judged run measures it. (An entry identical to one already measured "
              "is reused for free and does not count.)")
        return 4
    out.mkdir(parents=True, exist_ok=True)
    cmd = f"cd {c.project} && " + s["harness"].format(worktree=wt, out=out, port=0)
    env = dict(os.environ)
    env.pop("COMPETE_RUN", None)
    note(ran=True)
    reg = bdir / ".selfchecks"
    reg.mkdir(exist_ok=True)
    p = subprocess.Popen(cmd, shell=True, env=env, start_new_session=True)
    regf = reg / f"{os.getpid()}.json"
    regf.write_text(json.dumps({"pid": os.getpid(), "pgid": p.pid, "out": out.name, "since": time.time()}))
    stopped = False
    try:
        while p.poll() is None:
            time.sleep(5)
            if build_ended(bdir):
                stopped = True
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                    p.wait(timeout=15)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                break
    finally:
        regf.unlink(missing_ok=True)
    if stopped:
        print("Stopped: your build ended while this self-check was running or queued.")
        return 3
    if p.returncode == 0:
        record(c, k, "selfcheck", label, int(rnd), out, 0)
    return p.returncode


def raw_harness_calls(s, log):
    """Bash calls in a competitor's log that ran the harness directly instead of `compete.py selfcheck`."""
    tokens = [t for t in str(s.get("harness", "")).split() if ("/" in t or t.endswith((".py", ".sh"))) and "{" not in t]
    if not tokens or not log.exists():
        return []
    run = re.compile(r"(?:python3?|bash|sh|\./)\s*\S*" + re.escape(tokens[0].lstrip("./")))
    hits = []
    for line in log.read_text(errors="replace").splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("type") != "assistant":
            continue
        for part in (j.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Bash":
                cmd = str((part.get("input") or {}).get("command", ""))
                if run.search(cmd) and "compete.py selfcheck" not in cmd and "--help" not in cmd:
                    hits.append(cmd[:200])
    return hits


if __name__ == "__main__":
    sys.exit("use compete.py selfcheck")
