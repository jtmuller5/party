"""Projects (a named folder on the server's machine), their looks, and the settings.

AN AGENT BELONGS TO THE DEEPEST PROJECT WHOSE FOLDER HOLDS ITS CWD, on the same machine
(`project_of`). A session in `~/projects/app/server` belongs to `~/projects/app/server` if
that is a project, else to `~/projects/app`. A machine the session names and the project
does not share is another box with the same folder layout, so it does not match.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import threading
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import detect, icons, models, xp
from .state import Party, party

router = APIRouter()

KINDS = ("app", "site", "service", "files", "other")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
LOOK_MAX = 4096
LOOK_ENUMS = {"job": ("machinist", "archer", "knight", "chemist", "mage", "whiteMage", "squire"),
              "hair_style": ("short", "long", "spiky", "tied")}
LOOK_COLORS = ("skin", "hair", "outfit", "trim")
SETTING_DEFAULTS = {"default_project": "", "chat_model": ""}


# --- Agent -> project ----------------------------------------------------------------

def _same_machine(a: str, b: str) -> bool:
    if not a or not b:
        return True
    a, b = a.lower(), b.lower()
    return a.startswith(b) or b.startswith(a)


_real: dict[str, tuple[float, str]] = {}   # path -> (when, where its links lead)
REAL_FOR = 60


def _paths(p: dict) -> list[str]:
    """A project's path, and where it really is when that is another place. The disk is asked
    once a minute: this runs for every session of every project (2026-12-27: 2 s a read)."""
    path = p["path"].rstrip("/") or "/"
    now = time.monotonic()
    hit = _real.get(path)
    if hit is None or now - hit[0] > REAL_FOR:
        try:
            real = os.path.realpath(path)
        except OSError:
            real = path
        if len(_real) > 5000:
            _real.clear()
        hit = _real[path] = (now, real)
    return [path] if hit[1] == path else [path, hit[1]]


def locator(projects: list[dict]):
    """`project_of` for many sessions at once: each folder is looked up once, by walking up
    from it, instead of being held against every project."""
    at: dict[str, list[dict]] = {}
    for p in projects:
        if p.get("path"):
            for path in _paths(p):
                at.setdefault(path, []).append(p)
    known: dict[tuple[str, str], Optional[dict]] = {}

    def find(cwd: str, machine: str) -> Optional[dict]:
        key = (cwd or "", machine or "")
        if key not in known:
            known[key] = _climb(*key)
        return known[key]

    def _climb(cwd: str, machine: str) -> Optional[dict]:
        here = cwd.rstrip("/") or ("/" if cwd else "")
        while here:
            for p in at.get(here, ()):
                if _same_machine(machine, p.get("machine", "")):
                    return p
            if here == "/" or "/" not in here:
                return None
            here = here.rsplit("/", 1)[0] or "/"
        return None

    return find


def project_of(cwd: str, machine: str, projects: list[dict]) -> Optional[dict]:
    """The deepest project whose path contains `cwd`, on the same machine, or None."""
    return locator(projects)(cwd, machine) if cwd else None


# --- Rows ----------------------------------------------------------------------------

def _row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "path": r["path"], "machine": r["machine"],
            "kind": r["kind"], "color": r["color"], "pinned": bool(r["pinned"]),
            "archived": bool(r["archived"]), "created_at": r["created_at"],
            "updated_at": r["updated_at"], "look": json.loads(r["look"]) if r["look"] else None,
            "source": r["source"], "xp": r["xp"], "icon_path": r["icon_path"],
            # Live, never stored: the folder comes back, the flag clears.
            "missing": not os.path.isdir(r["path"])}


def find_by_path(conn, path: str):
    """The project row at `path` (or at the same real folder), or None."""
    r = conn.execute("SELECT * FROM projects WHERE path = ?", (path,)).fetchone()
    if r:
        return r
    real = os.path.realpath(path)
    for r in conn.execute("SELECT * FROM projects"):
        if r["path"] == real or os.path.realpath(r["path"]) == real:
            return r
    return None


def insert_project(conn, path: str, machine: str, source: str = "manual", name: str = "",
                   kind: str = "", color: str = "") -> str:
    """Add a project, detecting what was not given. The caller commits."""
    pid = "p_" + secrets.token_hex(3)
    now = time.time()
    conn.execute(
        "INSERT INTO projects (id, name, path, machine, kind, color, source, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (pid, (name or detect.name_of(path))[:120], path, machine, kind or detect.kind_of(path),
         color or detect.color_for(path), source, now, now))
    _give_folder(pid)
    return pid


def _give_folder(pid: str) -> None:
    """A new project gets its `.party/` folder (loops/projfiles.py) in a moment, once the
    caller has committed: that folder is what makes it a Party project."""
    from .loops import host, projfiles
    if host.APP is not None and host.APP.config.loops:
        t = threading.Timer(2.0, projfiles.sync_project_async, (pid,))
        t.daemon = True
        t.start()


def all_projects(conn, archived: Optional[bool] = None) -> list[dict]:
    sql = "SELECT * FROM projects"
    args: tuple = ()
    if archived is not None:
        sql += " WHERE archived = ?"
        args = (1 if archived else 0,)
    return [_row(r) for r in conn.execute(sql, args)]


def decorate(app: Party, conn, projects: list[dict]) -> list[dict]:
    """Add the live fields: the icon, level and XP, chat count, busy, working, last_active, requests_open, requests_deferred, needs_you."""
    from .agents import STALE_AFTER, _interactive  # agents imports this module
    if not projects:
        return projects
    every = all_projects(conn)  # mapping considers archived projects too
    counts = {r["project_id"]: r["n"] for r in conn.execute(
        "SELECT project_id, COUNT(*) n FROM chats WHERE archived = 0 AND source = 'user'"
        " AND loop_id IS NULL AND loop_session = 0 GROUP BY project_id")}
    last_msg = {r["project_id"]: r["t"] for r in conn.execute(
        "SELECT c.project_id, MAX(m.created_at) t FROM messages m JOIN chats c ON c.id = m.chat_id"
        " GROUP BY c.project_id")}
    last_agent: dict[str, float] = {}
    where = locator(every)
    for a in conn.execute("SELECT cwd, machine, MAX(seen_at) seen_at FROM agents GROUP BY cwd, machine"):
        p = where(a["cwd"], a["machine"])
        if p:
            last_agent[p["id"]] = max(last_agent.get(p["id"], 0), a["seen_at"])
    requests_open = app.requests.open_counts()
    requests_deferred = app.requests.deferred_counts()
    request_change = app.requests.last_change()
    drops_waiting = app.drops.waiting_counts()
    drop_change = app.drops.last_change()
    agents_needing = {p["id"] for p in (where(a["cwd"], a["machine"]) for a in conn.execute(
        "SELECT cwd, machine FROM agents WHERE status = 'needs_you'")) if p}
    from .parties import store as party_store
    parties_waiting = party_store.projects_waiting(conn)
    busy_chats = app.runner.busy_chats()
    busy_projects: dict[str, int] = {}
    if busy_chats:
        marks = ",".join("?" * len(busy_chats))
        for r in conn.execute(f"SELECT project_id FROM chats WHERE id IN ({marks})", tuple(busy_chats)):
            busy_projects[r["project_id"]] = busy_projects.get(r["project_id"], 0) + 1
    # Sessions mid-turn, counted as GET /agents lists them: interactive and heard from lately.
    # Party's own chat turns are headless runs, so they are not counted twice.
    sessions_working: dict[str, int] = {}
    fresh = time.time() - STALE_AFTER
    for a in conn.execute("SELECT * FROM agents WHERE status = 'working' AND seen_at > ?", (fresh,)):
        p = where(a["cwd"], a["machine"]) if _interactive(a) else None
        if p:
            sessions_working[p["id"]] = sessions_working.get(p["id"], 0) + 1
    failed = {r["project_id"]: r["n"] for r in conn.execute(
        "SELECT project_id, COUNT(*) n FROM chats WHERE archived = 0 AND error_unseen = 1 AND error != ''"
        " AND source = 'user' AND loop_id IS NULL GROUP BY project_id")}   # a loop shows its own
    for p in projects:
        p["chats"] = counts.get(p["id"], 0)
        # Chats whose last turn failed and that were not opened since: the red dot.
        p["chats_failed"] = 0 if p["id"] in busy_projects else failed.get(p["id"], 0)
        p.update(xp.level_of(p.pop("xp", 0)))
        p["icon"] = icons.version(p["path"], p["icon_path"])
        p["busy"] = p["id"] in busy_projects
        p["working"] = busy_projects.get(p["id"], 0) + sessions_working.get(p["id"], 0)
        p["last_active"] = max(last_msg.get(p["id"]) or 0, last_agent.get(p["id"]) or 0,
                               request_change.get(p["id"]) or 0, drop_change.get(p["id"]) or 0)
        p["requests_open"] = requests_open.get(p["id"], 0)
        p["requests_deferred"] = requests_deferred.get(p["id"], 0)   # not in requests_open
        p["drops_waiting"] = drops_waiting.get(p["id"], 0)
        # Something waits on the user: an open request or drop, a session stuck on a prompt,
        # or a party with a question for them.
        p["needs_you"] = (bool(p["requests_open"]) or bool(p["drops_waiting"])
                          or p["id"] in agents_needing or p["id"] in parties_waiting)
    return projects


def get_project(app: Party, conn, project_id: str) -> dict:
    r = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such project")
    return decorate(app, conn, [_row(r)])[0]


def _clean_path(path: str) -> str:
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    if not os.path.isdir(path):
        raise HTTPException(400, f"no such folder on this server: {path}")
    return path.rstrip("/") or "/"


def _check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(KINDS)}")
    return kind


def _check_color(color: str) -> str:
    if not COLOR.match(color or ""):
        raise HTTPException(400, "color must be #rrggbb")
    return color.lower()


def check_look(look: Any) -> Optional[dict]:
    if look is None:
        return None
    if not isinstance(look, dict):
        raise HTTPException(400, "look must be an object or null")
    for k, v in look.items():
        if k in LOOK_ENUMS:
            if v not in LOOK_ENUMS[k]:
                raise HTTPException(400, f"look.{k} must be one of {', '.join(LOOK_ENUMS[k])}")
        elif k in LOOK_COLORS:
            if not isinstance(v, str) or not COLOR.match(v):
                raise HTTPException(400, f"look.{k} must be #rrggbb")
        elif k == "cape":
            if not isinstance(v, bool):
                raise HTTPException(400, "look.cape must be true or false")
        else:
            raise HTTPException(400, f"look has no field {k!r}")
    if len(json.dumps(look)) > LOOK_MAX:
        raise HTTPException(400, "look is over 4 KB")
    return look


# --- Projects ------------------------------------------------------------------------

@router.get("/projects")
def list_projects(archived: int = 0, app: Party = Depends(party)):
    with app.conn() as conn:
        out = decorate(app, conn, all_projects(conn, archived=bool(archived)))
    out.sort(key=lambda p: (not p["pinned"], not p["needs_you"], -p["last_active"], p["name"].lower()))
    return out


class ProjectIn(BaseModel):
    path: str
    # null means "not given", the same as leaving the field out (a client copying
    # projects from elsewhere sends null for a project with no colour).
    name: Optional[str] = None   # default: the package's name, else the folder's
    kind: Optional[str] = None   # default: detected from the folder (detect.py)
    color: Optional[str] = None  # default: a stable color from the path
    machine: Optional[str] = None
    # A NEW project: make the folder (its parent must exist), and with `git` a repository.
    create: bool = False
    git: bool = True


def _make_folder(app: Party, raw: str, git: bool) -> str:
    """Make a new project's folder, under the home folder or an allowed_paths entry. A
    folder that is already there and not empty is refused: that is Add, not New."""
    from .roots import is_allowed
    path = os.path.abspath(os.path.expanduser((raw or "").strip())).rstrip("/")
    name = os.path.basename(path)
    if not name or name.startswith(".") or not re.fullmatch(r"[\w.\- ]{1,100}", name):
        raise HTTPException(400, "name: letters, digits, dots, dashes, underscores and spaces only")
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        raise HTTPException(400, f"no such folder on this server: {parent}")
    if not is_allowed(app, parent):
        raise HTTPException(403, "a new project goes under your home folder or an allowed_paths entry")
    if os.path.exists(path) and (not os.path.isdir(path) or os.listdir(path)):
        raise HTTPException(409, f"{path} is already there: add it as an existing folder instead")
    os.makedirs(path, exist_ok=True)
    if git and not os.path.isdir(os.path.join(path, ".git")):
        try:
            subprocess.run(["git", "init", "-q", "-b", "main", path], check=True, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise HTTPException(500, f"the folder was made, but git init failed: {e}")
    return path


@router.post("/projects")
def create_project(body: ProjectIn, app: Party = Depends(party)):
    """Add a standalone project. A path a watched folder already found is ADOPTED: the
    project becomes manual (and unarchived), so a rescan never touches it again. With
    `create`, the folder is made first (a new project, not one already on disk)."""
    if body.create:
        _make_folder(app, body.path, body.git)
    path = _clean_path(body.path)
    name = (body.name or "").strip()[:120]
    kind = _check_kind(body.kind) if body.kind else ""
    color = _check_color(body.color) if body.color else ""
    with app.conn() as conn:
        r = find_by_path(conn, path)
        if r is not None and r["source"] == "manual":
            what = "an archived project" if r["archived"] else "a project"
            raise HTTPException(409, f"{what} ({r['id']}) already has {path}")
        if r is not None:
            sets = {"source": "manual", "archived": 0, "updated_at": time.time()}
            sets.update({k: v for k, v in (("name", name), ("kind", kind), ("color", color)) if v})
            conn.execute(f"UPDATE projects SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
                         (*sets.values(), r["id"]))
            pid = r["id"]
        else:
            pid = insert_project(conn, path, (body.machine or "").strip() or app.config.machine,
                                 name=name, kind=kind, color=color)
        conn.commit()
        return get_project(app, conn, pid)


@router.get("/projects/{project_id}")
def project_page(project_id: str, app: Party = Depends(party)):
    from .agents import list_agents_for, project_secrets
    from .chats import list_chats_rows
    with app.conn() as conn:
        p = get_project(app, conn, project_id)
        chats = list_chats_rows(app, conn, project_id=project_id, archived=False)
    agents = list_agents_for(app, project_id=project_id)
    return {"project": p, "chats": chats, "agents": agents,
            "requests": app.requests.for_project(project_id, refresh=False),
            "deferred": app.requests.deferred(project_id),
            "secrets": project_secrets(app, project_id),
            "drops": app.drops.list(project_id=project_id)}


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    path: Optional[str] = None
    kind: Optional[str] = None
    color: Optional[str] = None
    pinned: Optional[bool] = None
    archived: Optional[bool] = None
    look: Optional[dict] = None
    # '' the best icon found, 'none' the letter tile, or a path GET .../icons lists.
    icon_path: Optional[str] = None


@router.patch("/projects/{project_id}")
def patch_project(project_id: str, body: ProjectPatch, app: Party = Depends(party)):
    given = body.model_fields_set
    sets: dict[str, Any] = {}
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "name is empty")
        sets["name"] = body.name.strip()[:120]
    if body.kind is not None:
        sets["kind"] = _check_kind(body.kind)
    if body.color is not None:
        sets["color"] = _check_color(body.color)
    if body.pinned is not None:
        sets["pinned"] = int(body.pinned)
    if body.archived is not None:
        sets["archived"] = int(body.archived)
        # The loop engine reads `archived_at`, and an archived project's loops stop.
        sets["archived_at"] = time.time() if body.archived else None
    if "look" in given:
        look = check_look(body.look)
        sets["look"] = json.dumps(look) if look else None
    with app.conn() as conn:
        p = get_project(app, conn, project_id)
        if body.path is not None:
            path = _clean_path(body.path)
            if path != p["path"]:
                if conn.execute("SELECT 1 FROM chats WHERE project_id = ?",
                                (project_id,)).fetchone():
                    raise HTTPException(409, "the path cannot change once the project has chats")
                sets["path"] = path
        if body.icon_path is not None:
            sets["icon_path"] = icons.check_choice(sets.get("path", p["path"]), body.icon_path)
        if sets:
            sets["updated_at"] = time.time()
            conn.execute(f"UPDATE projects SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
                         (*sets.values(), project_id))
            if body.archived is not None and bool(body.archived) != bool(p["archived"]):
                from .loops import loops as engine
                (engine.archive_project_loops if body.archived else engine.restore_project_loops)(conn, project_id)
            conn.commit()
        return get_project(app, conn, project_id)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        get_project(app, conn, project_id)
        if conn.execute("SELECT 1 FROM chats WHERE project_id = ?", (project_id,)).fetchone():
            raise HTTPException(409, "this project has chats: archive it instead")
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        conn.commit()
    return Response(status_code=204)


# --- Settings ------------------------------------------------------------------------
# Defaults live in code; saving a value equal to its default deletes the row.

def get_settings(conn) -> dict:
    out = dict(SETTING_DEFAULTS)
    for r in conn.execute("SELECT key, value FROM settings"):
        if r["key"] in out:
            out[r["key"]] = r["value"]
    return out


@router.get("/settings")
def read_settings(app: Party = Depends(party)):
    with app.conn() as conn:
        # The server's own, set in its config file: where the chat's mic is transcribed.
        return {**get_settings(conn), "dictation_url": app.config.dictation}


class SettingsPatch(BaseModel):
    default_project: Optional[str] = None
    chat_model: Optional[str] = None


@router.patch("/settings")
def write_settings(body: SettingsPatch, app: Party = Depends(party)):
    with app.conn() as conn:
        for key in SETTING_DEFAULTS:
            v = getattr(body, key)
            if v is None:
                continue
            v = v.strip()
            if key == "default_project" and v and not conn.execute(
                    "SELECT 1 FROM projects WHERE id = ?", (v,)).fetchone():
                raise HTTPException(400, "default_project: no such project")
            if key == "chat_model" and not models.known(conn, v):
                raise HTTPException(400, "chat_model: no such model")
            if v == SETTING_DEFAULTS[key]:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)"
                             " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, v))
        conn.commit()
        return get_settings(conn)
