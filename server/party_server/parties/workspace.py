"""Where an agent works, in git.

AN ENGINEER GETS ITS OWN WORKTREE, on its own branch, beside the project's folder. Several
engineers at once in one folder overwrite each other's files and commit each other's
half-done work, and nobody could tell the checker which change is whose. The coordinator
merges a branch when it is satisfied (`merge`).

Without git, or before the first commit, there is nothing to branch from: the engineer
works in the project's folder itself, and engine.py runs one engineer at a time.

NOTHING HERE DISCARDS WORK. A worktree is removed only by plain `git worktree remove` and
`git branch -d`, which refuse when there is anything uncommitted or unmerged.
"""
from __future__ import annotations

import hashlib
import os
import subprocess

DIFF_MAX = 30_000


def git(folder: str, *args: str, timeout: float = 120) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return r.returncode, (r.stdout + (r.stderr if r.returncode else "")).strip()


def head(folder: str) -> str:
    """The commit a branch can start from, or '' (no git, no commit yet)."""
    code, out = git(folder, "rev-parse", "--verify", "-q", "HEAD")
    return out if code == 0 else ""


def owns_repo(folder: str) -> bool:
    """Is [folder] the top of its repository? A project inside a bigger one is not branched:
    its worktree would hold the whole repository and the agent would start in the wrong place."""
    code, out = git(folder, "rev-parse", "--show-toplevel")
    return code == 0 and os.path.realpath(out) == os.path.realpath(folder)


def can_branch(folder: str) -> bool:
    return owns_repo(folder) and bool(head(folder))


def create(folder: str, slug: str) -> tuple[str, str, str]:
    """(worktree, branch, base commit). Raises RuntimeError with git's own words."""
    base = head(folder)
    path = f"{folder.rstrip('/')}-{slug}"
    branch = f"party/{slug}"
    if os.path.isdir(path) and git(path, "rev-parse", "--abbrev-ref", "HEAD") == (0, branch):
        return path, branch, git(folder, "merge-base", "HEAD", branch)[1]   # made just before a restart
    code, out = git(folder, "worktree", "add", "-b", branch, path, base, timeout=600)
    if code:
        raise RuntimeError(f"could not make a git worktree: {out[-500:]}")
    return path, branch, base


def changes(workdir: str, base: str) -> str:
    """What the agent changed since [base], committed or not, for its checker to read."""
    if not workdir or not head(workdir):
        return ""
    parts = []
    for title, args in (("git status --short", ("status", "--short")),
                        ("commits", ("log", "--oneline", f"{base}..HEAD") if base else ("log", "--oneline", "-5")),
                        ("diff", ("diff", base or "HEAD"))):
        code, out = git(workdir, *args)
        if code == 0 and out:
            cut = f"\n[cut: the diff is {len(out)} characters; read the files for the rest]" if len(out) > DIFF_MAX else ""
            parts.append(f"### {title}\n{out[:DIFF_MAX]}{cut}")
    return "\n\n".join(parts)


def unmerged(folder: str, branch: str) -> bool:
    code, out = git(folder, "rev-list", "--count", f"HEAD..{branch}")
    return code == 0 and out != "0"


def dirty(workdir: str) -> str:
    return git(workdir, "status", "--short")[1]


def activity(folder: str) -> str:
    """A fingerprint of commits and working-tree changes, for the silence watcher."""
    sha = head(folder) if folder else ""
    if not sha:
        return ""
    # No optional locks: this runs beside an agent at work, whose own commit must not fail.
    status = git(folder, "--no-optional-locks", "status", "--porcelain")[1]
    diff = git(folder, "--no-optional-locks", "diff", "HEAD")[1]
    _, untracked = git(folder, "--no-optional-locks", "ls-files", "--others", "--exclude-standard", "-z")
    stamps = []
    for rel in untracked.split("\0"):
        if not rel:
            continue
        try:
            stamps.append(str(os.stat(os.path.join(folder, rel)).st_mtime_ns))
        except OSError:
            pass
    return hashlib.sha256("\0".join((sha, status, diff, *stamps)).encode()).hexdigest()


def merge(folder: str, branch: str, message: str) -> tuple[bool, str]:
    """Merge into what the project's folder has checked out. A conflict is undone."""
    if git(folder, "rev-parse", "--verify", "-q", "MERGE_HEAD")[0] == 0:
        return False, "the project's folder is in the middle of another merge, which is not yours to touch"
    code, out = git(folder, "merge", "--no-ff", "-m", message, branch)
    if code == 0:
        return True, out[-1500:]
    conflicts = git(folder, "diff", "--name-only", "--diff-filter=U")[1]
    if conflicts:
        git(folder, "merge", "--abort")
        return False, f"conflicts in: {', '.join(conflicts.split())}. The merge was undone."
    return False, out[-1500:]


def remove(folder: str, workdir: str, branch: str) -> bool:
    """Drop a finished worktree and its branch, unless either still holds work."""
    if not branch or not workdir:
        return True
    if os.path.isdir(workdir) and (unmerged(folder, branch) or git(folder, "worktree", "remove", workdir)[0]):
        return False
    git(folder, "branch", "-d", branch)
    return True
