"""Watched folders ("roots"): parent folders whose project subfolders become projects.

A root is scanned when it is added, when the server starts, every `scan_interval`
seconds, and on `POST /roots/{id}/scan`.

THE SCAN RULE, kept simple on purpose:
- Look at the root's subfolders, `depth` levels down (1 = direct children only, max 3).
- Mode `git`: a folder is a project when it is a git repo or has a known manifest
  (detect.MANIFESTS, *.xcodeproj). Mode `any`: every subfolder is a project.
- The scan never goes INSIDE a project: folders within a found project are never
  separate projects, at any depth. A folder that is not a project is descended into
  while levels are left.
- Skipped: hidden folders, SKIP_DIRS (node_modules, build dirs, virtualenvs...), names or
  root-relative paths matching an `exclude` glob, and a folder already visited by its
  real path (symlink loops).

WHAT A SCAN CHANGES:
- A new folder becomes a project with `source: "root:<id>"`, its name, kind and color
  detected (detect.py).
- A path any project already has (manual, archived, or another root's) is left alone, so
  a path is never registered twice and a manual project always wins. Archiving a found
  project is how you hide it: the rescan sees the path and does nothing.
- Nothing is deleted. A project whose folder is gone shows `missing: true` (computed live
  in projects.py) and comes back when the folder does.

Deleting a root archives its projects that have chats (they become manual, so they no
longer belong to any root) and deletes the rest.
"""
from __future__ import annotations

import fnmatch
import json
import os
import secrets
import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import detect
from .projects import find_by_path, insert_project
from .state import Party, party

router = APIRouter()

MODES = ("git", "any")
DEPTH_MAX = 3
SKIP_DIRS = {"node_modules", "build", "dist", "out", "target", "vendor", "Pods", "DerivedData",
             "venv", "env", "__pycache__", "site-packages", "bower_components", "coverage"}
VISIT_MAX = 20_000   # folders looked at per scan, a backstop for huge trees


def allowed_bases(app: Party) -> list[str]:
    return [os.path.realpath(os.path.expanduser("~"))] + [
        os.path.realpath(p) for p in app.config.allowed_paths]


def is_allowed(app: Party, path: str) -> bool:
    real = os.path.realpath(path)
    return any(real == b or real.startswith(b.rstrip("/") + "/") for b in allowed_bases(app))


def root_row(r) -> dict:
    return {"id": r["id"], "path": r["path"], "depth": r["depth"], "mode": r["mode"],
            "exclude": json.loads(r["exclude"]), "created_at": r["created_at"],
            "last_scan": r["last_scan"], "found": r["found"],
            "missing": not os.path.isdir(r["path"])}


def _excluded(name: str, rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p) for p in patterns)


def find_projects(path: str, depth: int, mode: str, exclude: list[str]) -> list[str]:
    """The project folders under `path`, by the rule in the module docstring."""
    found: list[str] = []
    seen = {os.path.realpath(path)}
    budget = [VISIT_MAX]

    def walk(folder: str, level: int) -> None:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            if budget[0] <= 0:
                return
            name = e.name
            if name.startswith(".") or name in SKIP_DIRS:
                continue
            try:
                if not e.is_dir(follow_symlinks=True):
                    continue
            except OSError:
                continue
            rel = os.path.relpath(e.path, path)
            if _excluded(name, rel, exclude):
                continue
            real = os.path.realpath(e.path)
            if real in seen:
                continue
            seen.add(real)
            budget[0] -= 1
            if mode == "any" or detect.is_project(e.path):
                found.append(e.path)
            elif level < depth:
                walk(e.path, level + 1)

    walk(path, 1)
    return found


def _get(conn, root_id: str):
    r = conn.execute("SELECT * FROM roots WHERE id = ?", (root_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such root")
    return r


class Scanner:
    """One scan at a time, from the API or the background thread."""

    def __init__(self, app: Party):
        self.app = app
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def scan(self, root_id: str) -> dict:
        with self._lock:
            with self.app.conn() as conn:
                r = _get(conn, root_id)
            paths = (find_projects(r["path"], r["depth"], r["mode"], json.loads(r["exclude"]))
                     if os.path.isdir(r["path"]) else [])
            with self.app.conn() as conn:
                for path in paths:
                    if find_by_path(conn, path) is None:
                        insert_project(conn, path, self.app.config.machine, source=f"root:{root_id}")
                conn.execute("UPDATE roots SET last_scan = ?, found = ? WHERE id = ?",
                             (time.time(), len(paths), root_id))
                conn.commit()
                return root_row(_get(conn, root_id))

    def scan_all(self) -> None:
        with self.app.conn() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM roots ORDER BY created_at")]
        for root_id in ids:
            if self._stop.is_set():
                return
            try:
                self.scan(root_id)
            except HTTPException:
                pass  # deleted meanwhile

    def seed(self) -> None:
        """Add each root named in the config, once: deleting one through the API sticks."""
        for path in self.app.config.roots:
            key = f"seeded_root:{path}"
            with self.app.conn() as conn:
                if conn.execute("SELECT 1 FROM meta WHERE key = ?", (key,)).fetchone():
                    continue
                if os.path.isdir(path) and not conn.execute(
                        "SELECT 1 FROM roots WHERE path = ?", (path,)).fetchone():
                    _insert(conn, path, 1, "git", [])
                conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (key, str(time.time())))
                conn.commit()

    def start(self) -> None:
        self.seed()

        def loop():
            while not self._stop.is_set():
                self.scan_all()
                interval = self.app.config.scan_interval
                if interval <= 0:
                    return
                self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, daemon=True, name="root-scanner")
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()


def _insert(conn, path: str, depth: int, mode: str, exclude: list[str]) -> str:
    root_id = "r_" + secrets.token_hex(3)
    conn.execute("INSERT INTO roots (id, path, depth, mode, exclude, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (root_id, path, depth, mode, json.dumps(exclude), time.time()))
    return root_id


# --- Endpoints -----------------------------------------------------------------------

@router.get("/roots")
def list_roots(app: Party = Depends(party)):
    with app.conn() as conn:
        return [root_row(r) for r in conn.execute("SELECT * FROM roots ORDER BY created_at")]


class RootIn(BaseModel):
    path: str
    depth: int = 1
    mode: str = "git"
    exclude: list[str] = []


@router.post("/roots")
def add_root(body: RootIn, app: Party = Depends(party)):
    path = os.path.abspath(os.path.expanduser(body.path.strip())).rstrip("/") or "/"
    if not os.path.isdir(path):
        raise HTTPException(400, f"no such folder on this server: {path}")
    if not is_allowed(app, path):
        raise HTTPException(403, "roots must be under your home folder or an allowed_paths entry")
    if not 1 <= body.depth <= DEPTH_MAX:
        raise HTTPException(400, f"depth must be 1 to {DEPTH_MAX}")
    if body.mode not in MODES:
        raise HTTPException(400, f"mode must be one of {', '.join(MODES)}")
    exclude = [e.strip() for e in body.exclude if isinstance(e, str) and e.strip()][:50]
    with app.conn() as conn:
        if conn.execute("SELECT 1 FROM roots WHERE path = ?", (path,)).fetchone():
            raise HTTPException(409, f"{path} is already watched")
        root_id = _insert(conn, path, body.depth, body.mode, exclude)
        conn.commit()
    return app.scanner.scan(root_id)


@router.post("/roots/{root_id}/scan")
def rescan(root_id: str, app: Party = Depends(party)):
    return app.scanner.scan(root_id)


@router.delete("/roots/{root_id}", status_code=204)
def delete_root(root_id: str, app: Party = Depends(party)):
    source = f"root:{root_id}"
    with app.conn() as conn:
        _get(conn, root_id)
        now = time.time()
        conn.execute("UPDATE projects SET archived = 1, source = 'manual', updated_at = ?"
                     " WHERE source = ? AND id IN (SELECT project_id FROM chats)", (now, source))
        conn.execute("DELETE FROM projects WHERE source = ?", (source,))
        conn.execute("DELETE FROM roots WHERE id = ?", (root_id,))
        conn.commit()
    return Response(status_code=204)
