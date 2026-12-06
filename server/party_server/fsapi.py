"""The folder browser for the app's picker, and project suggestions.

THE BROWSER (`GET /fs/dirs`) lists folders on the server's machine for a phone that
cannot see them. It answers only under the server user's home and the configured
`allowed_paths`, checked on the REAL path, so a symlink out to /proc or /etc is a 403.

SUGGESTIONS (`GET /projects/suggestions`) are folders where Claude Code sessions on this
machine ran in the last `SUGGEST_DAYS` days that no project (archived ones included)
covers: the git toplevel of each session's cwd, or the cwd itself outside git. The home
folder itself and paths dismissed with `POST /projects/suggestions/dismiss` are left out.
Sessions on other machines are not suggested: their folders cannot be checked here.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import detect
from .projects import all_projects, project_of
from .roots import allowed_bases, is_allowed
from .state import Party, party

router = APIRouter()

DIRS_MAX = 2000
SUGGEST_DAYS = 14
TOPLEVEL_TTL = 600

_toplevel_cache: dict[str, tuple[str, float]] = {}
_cache_lock = threading.Lock()


def git_toplevel(cwd: str) -> str:
    """`git rev-parse --show-toplevel` for `cwd`, cached; '' outside git."""
    now = time.time()
    with _cache_lock:
        hit = _toplevel_cache.get(cwd)
        if hit and now - hit[1] < TOPLEVEL_TTL:
            return hit[0]
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=2)
        top = out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        top = ""
    with _cache_lock:
        _toplevel_cache[cwd] = (top, now)
    return top


@router.get("/fs/dirs")
def list_dirs(path: str = "", hidden: int = 0, app: Party = Depends(party)):
    home = os.path.expanduser("~")
    path = os.path.abspath(os.path.expanduser(path.strip() or home))
    if not is_allowed(app, path):
        raise HTTPException(403, "outside the folders this server lets you browse")
    if not os.path.isdir(path):
        raise HTTPException(404, f"no such folder: {path}")
    try:
        entries = list(os.scandir(path))
    except OSError as e:
        raise HTTPException(403, f"cannot read {path}: {e.strerror or e}")
    with app.conn() as conn:
        registered = {}
        for p in all_projects(conn):
            registered[p["path"]] = p["id"]
            registered.setdefault(os.path.realpath(p["path"]), p["id"])
    dirs = []
    for e in sorted(entries, key=lambda e: e.name.lower()):
        if e.name.startswith(".") and not hidden:
            continue
        try:
            if not e.is_dir(follow_symlinks=True):
                continue
        except OSError:
            continue
        git = detect.is_git(e.path)
        dirs.append({"name": e.name, "path": e.path, "is_git": git,
                     "is_project": git or detect.has_manifest(e.path),
                     "registered": registered.get(e.path) or registered.get(os.path.realpath(e.path))})
        if len(dirs) >= DIRS_MAX:
            break
    parent = os.path.dirname(path)
    real = os.path.realpath(path)
    at_top = real in allowed_bases(app) or parent == path
    return {"path": path, "parent": None if at_top or not is_allowed(app, parent) else parent,
            "dirs": dirs}


@router.get("/projects/suggestions")
def suggestions(app: Party = Depends(party)):
    since = time.time() - SUGGEST_DAYS * 86400
    home = os.path.realpath(os.path.expanduser("~"))
    with app.conn() as conn:
        projects = all_projects(conn)
        dismissed = {r["path"] for r in conn.execute("SELECT path FROM dismissed_suggestions")}
        agents = conn.execute("SELECT cwd, machine, seen_at FROM agents WHERE seen_at >= ?",
                              (since,)).fetchall()
    groups: dict[str, dict] = {}
    for a in agents:
        cwd = (a["cwd"] or "").rstrip("/")
        if (not cwd or a["machine"] != app.config.machine or not os.path.isdir(cwd)
                or project_of(cwd, a["machine"], projects)):
            continue
        top = git_toplevel(cwd)
        folder = top or cwd
        if (os.path.realpath(folder) in (home, "/") or folder in dismissed
                or project_of(folder, a["machine"], projects)):
            continue
        g = groups.setdefault(folder, {"path": folder, "is_git": bool(top), "sessions": 0,
                                       "last_seen": 0})
        g["sessions"] += 1
        g["last_seen"] = max(g["last_seen"], a["seen_at"])
    out = sorted(groups.values(), key=lambda g: -g["last_seen"])
    for g in out:
        g["name"] = detect.name_of(g["path"])
        g["kind"] = detect.kind_of(g["path"])
    return out


class DismissIn(BaseModel):
    path: str


@router.post("/projects/suggestions/dismiss", status_code=204)
def dismiss(body: DismissIn, app: Party = Depends(party)):
    path = body.path.strip().rstrip("/")
    if not path:
        raise HTTPException(400, "path is empty")
    with app.conn() as conn:
        conn.execute("INSERT OR REPLACE INTO dismissed_suggestions (path, created_at) VALUES (?, ?)",
                     (path, time.time()))
        conn.commit()
    return Response(status_code=204)
