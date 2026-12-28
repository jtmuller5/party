"""Screenshot reports from apps: a screenshot and a line of text become an agent's job.

Joe, 2026-12-07: "a new package like chatkit but for detecting screenshots in an app and then
opening an issue report modal. The screenshot and text would then be sent to a party server
that maps the client to a project and then runs an agent in that project to make the change."
The package is reportkit; this is the server half.

`POST /reports` with `X-Report-Token: <reports_token>` (server.toml; apart from the owner's
token, since an app on a phone should never hold that one) and a JSON body:

    {"client": "gus", "text": "what should change",
     "screenshot": "<base64 PNG or JPEG>", "context": {"version": "...", "screen": "..."}}

The client is mapped to the project whose `.party/project.yaml` says `report_client: gus`, or
else the project whose folder is called that. The
screenshot is saved like a chat upload, and a new chat in that project is started with it and
a prompt to make the change and ship it (Joe chose "make it and ship it", as Ship the winner
does). The answer names the chat, so the app can say where the work is.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
import time
from pathlib import Path
from typing import Any, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import chats, uploads
from .state import Party, party

router = APIRouter()

TEXT_MAX = 4000
CONTEXT_MAX = 2000


class ReportIn(BaseModel):
    client: str
    text: str = ""
    screenshot: str = ""
    context: dict[str, Any] = {}


def project_for(app: Party, conn, client: str) -> Optional[dict]:
    """The project whose .party/project.yaml has `report_client: <client>`; with none, the one
    whose folder has that name, so a new app needs no setting."""
    client = client.strip().lower()
    by_folder = None
    for r in conn.execute("SELECT id, name, path FROM projects WHERE COALESCE(archived, 0) = 0"):
        found = {"id": r["id"], "name": r["name"], "path": r["path"]}
        folder = Path(r["path"] or "")
        try:
            data = yaml.safe_load((folder / ".party" / "project.yaml").read_text())
        except (OSError, yaml.YAMLError):
            data = None
        named = str((data if isinstance(data, dict) else {}).get("report_client") or "").strip().lower()
        if named == client:
            return found
        if not named and client and folder.name.lower() == client:
            by_folder = by_folder or found
    return by_folder


def _image(b64: str) -> tuple[bytes, str]:
    try:
        data = base64.b64decode(b64.split(",", 1)[-1], validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "screenshot: not base64")
    if len(data) > uploads.FILE_MAX:
        raise HTTPException(413, f"screenshot: too big, the limit is {uploads.FILE_MAX // (1024 * 1024)} MB")
    if data.startswith(b"\x89PNG"):
        return data, "png"
    if data.startswith(b"\xff\xd8\xff"):
        return data, "jpg"
    raise HTTPException(400, "screenshot: send a PNG or a JPEG")


def report_prompt(client: str, text: str, context: dict) -> str:
    where = ", ".join(f"{k} {v}" for k, v in context.items() if v not in (None, ""))
    asked = text.strip() or "(no text: the screenshot is the whole report)"
    return "\n".join([
        f"A report from the {client} app{f' ({where})' if where else ''}, sent with a screenshot of the"
        " screen it is about (attached below).",
        "",
        f"What Joe wrote: {asked}",
        "",
        "Find the cause and make the change. Test it the way this project tests, then commit, merge and"
        " ship it right away, following the project's own release and deploy steps (its CLAUDE.md,"
        " .party/DEPLOY.md or README), and say what went out. Don't wait for my approval, unless the"
        " project's own instructions say a merge or a release needs it: then stop and ask. If the report"
        " is unclear, make the smallest change that answers it and say what you assumed.",
    ])


def _token_ok(app: Party, request: Request) -> bool:
    want = app.config.reports_token
    given = (request.headers.get("x-report-token") or "").strip()
    return bool(want) and bool(given) and hmac.compare_digest(given.encode(), want.encode())


@router.get("/reports/config")
def report_config(app: Party = Depends(party)):
    """The reports token, for the owner's own app to file reports about itself: it signs in with
    the owner's token (auth.py), so nothing about reports is in its build."""
    if not app.config.reports_token:
        raise HTTPException(404, "reports are off: set reports_token in the server's config")
    return {"token": app.config.reports_token}


@router.post("/reports", status_code=201)
def file_report(body: ReportIn, request: Request, app: Party = Depends(party)):
    if not app.config.reports_token:
        raise HTTPException(404, "reports are off: set reports_token in the server's config")
    if not _token_ok(app, request):
        raise HTTPException(401, "missing or wrong X-Report-Token")
    client = body.client.strip()[:60]
    if not client:
        raise HTTPException(400, "client: required")
    text = body.text.strip()[:TEXT_MAX]
    context = body.context if len(json.dumps(body.context, default=str)) <= CONTEXT_MAX else {}
    if not text and not body.screenshot:
        raise HTTPException(400, "send some text, a screenshot, or both")
    with app.conn() as conn:
        project = project_for(app, conn, client)
    if not project:
        raise HTTPException(404, f"no project has report_client: {client} in its .party/project.yaml")
    attachments = []
    if body.screenshot:
        data, ext = _image(body.screenshot)
        uid = "u_" + secrets.token_hex(6)
        name = f"{client}-report-{time.strftime('%Y%m%d-%H%M%S')}.{ext}"
        where = uploads.folder(app) / uid
        where.mkdir(parents=True, mode=0o700)
        (where / name).write_bytes(data)
        with app.conn() as conn:
            conn.execute("INSERT INTO uploads (id, name, mime, size, created_at) VALUES (?, ?, ?, ?, ?)",
                         (uid, name, "image/png" if ext == "png" else "image/jpeg", len(data), time.time()))
            conn.commit()
        attachments.append(uid)
    chat = chats.create_chat(chats.ChatIn(project_id=project["id"], text=report_prompt(client, text, context),
                                          attachments=attachments), app)
    with app.conn() as conn:
        conn.execute("UPDATE chats SET title = ? WHERE id = ?",
                     (f"Report: {(text or 'screenshot')[:60]}", chat["id"]))
        conn.commit()
    return {"chat_id": chat["id"], "project_id": project["id"], "project": project["name"]}
