"""A competition's traces, as the compete skill archives them, and downloads of them.

The runner (skills/compete/traces.py) archives every judged round outside the project:
`$PARTY_DATA/competitions/<project>/<slug>/` (PARTY_DATA defaults to
`$XDG_DATA_HOME/party`, else `~/.local/share/party`), with `manifest.jsonl` (one row per
competitor per round) and the round's logs, prompts, run records, diffs and evidence.

DOWNLOADS: `POST …/traces` zips the archive (or one round, or one competitor's round) and
answers a link, `/downloads/<token>.zip`, that works without the bearer token for 30
minutes: a phone's browser or the Mac's downloads cannot send one. The token is the secret.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import competitions as comp
from .state import Party, party

router = APIRouter()

LINK_MINUTES = 30
_links: dict[str, tuple[str, float]] = {}
_lock = threading.Lock()


def data_dir() -> Path:
    if os.environ.get("PARTY_DATA"):
        return Path(os.environ["PARTY_DATA"]).expanduser()
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "party"


def traces_root() -> Path:
    return data_dir() / "competitions"


def archive_dir(project_path: str, slug: str) -> Path:
    return traces_root() / Path(project_path).name / slug


def manifest(project_path: str, slug: str) -> dict[tuple[int, str], dict]:
    """The archived rows of a competition, by (round, label); {} when none."""
    out = {}
    try:
        with open(archive_dir(project_path, slug) / "manifest.jsonl", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out[(comp._int(r.get("round")), str(r.get("label")))] = r
    except OSError:
        pass
    return out


def _prune() -> None:
    now = time.time()
    with _lock:
        for token, (path, until) in list(_links.items()):
            if until < now:
                _links.pop(token, None)
                try:
                    os.unlink(path)
                except OSError:
                    pass


class TracesIn(BaseModel):
    round: Optional[int] = None
    label: Optional[str] = None


@router.post("/projects/{project_id}/competitions/{slug}/traces")
def download_traces(project_id: str, slug: str, body: TracesIn, app: Party = Depends(party)):
    """A zip of the competition's archived traces (or one round's, or one competitor's in
    one round), behind a link that works without the token for 30 minutes."""
    project_path = comp._project_path(app, project_id)
    comp._folder(app, project_id, slug)
    root = archive_dir(project_path, slug)
    if not (root / "manifest.jsonl").exists():
        raise HTTPException(404, "no traces archived yet: they are archived after each judged round")
    if body.label and not body.round:
        raise HTTPException(400, "a competitor's traces need a round")
    base = root / "rounds" / str(body.round) if body.round else root
    if body.label:
        base = base / body.label
    if not base.is_dir() or not str(base.resolve()).startswith(str(root.resolve())):
        raise HTTPException(404, "nothing archived for that round or competitor")
    _prune()
    out_dir = data_dir() / "downloads"
    out_dir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    path = out_dir / f"{token}.zip"
    name = "-".join(x for x in (Path(project_path).name, slug, f"r{body.round}" if body.round else "", body.label or "") if x)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:   # the logs are compressed already
        z.write(root / "manifest.jsonl", f"{name}/manifest.jsonl")
        for f in sorted(base.rglob("*")):
            if f.is_file() and f != root / "manifest.jsonl":
                z.write(f, f"{name}/{f.relative_to(root)}")
    with _lock:
        _links[token] = (str(path), time.time() + LINK_MINUTES * 60)
    return {"url": f"/downloads/{token}.zip", "name": f"{name}.zip", "size": path.stat().st_size,
            "expires_in": LINK_MINUTES * 60}


@router.get("/downloads/{token}.zip")
def serve_download(token: str):
    _prune()
    with _lock:
        hit = _links.get(token)
    if not hit or not os.path.isfile(hit[0]):
        raise HTTPException(404, "that link has expired")
    return FileResponse(hit[0], media_type="application/zip", filename=Path(hit[0]).name)
