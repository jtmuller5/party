"""Pictures and files sent with a chat message.

The app uploads each one first (`POST /uploads`, multipart, the field `file`) and then
names the uploads in the message (`attachments: [id]`). The file is kept on the server's
machine, beside the database, and the turn's prompt ends with where it is, so Claude Code
opens it with its own Read tool (which reads pictures and PDFs as well as text). Nothing
is sent to a model by this server.

An upload belongs to no chat until a message names it; one never named is removed a day
later. A chat's uploads go when the chat is deleted.
"""
from __future__ import annotations

import mimetypes
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .drops import _body, _multipart_file
from .state import Party, party

router = APIRouter()

FILE_MAX = 25 * 1024 * 1024
PER_MESSAGE_MAX = 10
ORPHAN_AFTER = 86400
ID = re.compile(r"^u_[0-9a-f]{12}$")


def folder(app: Party) -> Path:
    return Path(app.config.db).parent / "uploads"


def _safe_name(name: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^\w.\- ()\[\]]+", "_", name).strip(". ")
    return name[:120] or "file"


def upload_row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "mime": r["mime"], "size": r["size"],
            "kind": "image" if r["mime"].startswith("image/") else "file"}


def path_of(app: Party, r) -> str:
    return str(folder(app) / r["id"] / r["name"])


def prune(app: Party, conn) -> None:
    """Remove uploads no message ever named."""
    old = time.time() - ORPHAN_AFTER
    for r in conn.execute("SELECT id FROM uploads WHERE chat_id IS NULL AND created_at < ?", (old,)).fetchall():
        shutil.rmtree(folder(app) / r["id"], ignore_errors=True)
        conn.execute("DELETE FROM uploads WHERE id = ?", (r["id"],))
    conn.commit()


def claim(app: Party, conn, chat_id: str, ids: list[str]) -> list[dict]:
    """The uploads a message names, now this chat's. 400 for one that is not there or is
    another chat's."""
    if len(ids) > PER_MESSAGE_MAX:
        raise HTTPException(400, f"attachments: at most {PER_MESSAGE_MAX} with one message")
    out = []
    for uid in dict.fromkeys(ids):
        r = conn.execute("SELECT * FROM uploads WHERE id = ?", (uid,)).fetchone() if ID.match(uid or "") else None
        if not r or (r["chat_id"] and r["chat_id"] != chat_id) or not os.path.isfile(path_of(app, r)):
            raise HTTPException(400, f"attachments: no such upload {uid}")
        conn.execute("UPDATE uploads SET chat_id = ? WHERE id = ?", (chat_id, uid))
        out.append(upload_row(r))
    return out


def prompt_note(app: Party, conn, attachments: list[dict]) -> str:
    """What the turn's prompt ends with: where each attachment is on this machine."""
    if not attachments:
        return ""
    lines = []
    for a in attachments:
        r = conn.execute("SELECT * FROM uploads WHERE id = ?", (a["id"],)).fetchone()
        if r:
            lines.append(f"- {path_of(app, r)}")
    if not lines:
        return ""
    return ("\n\n[Sent with this message, saved on this machine. Open each with the Read tool"
            " before you answer.]\n" + "\n".join(lines))


def forget_chat(app: Party, conn, chat_id: str) -> None:
    for r in conn.execute("SELECT id FROM uploads WHERE chat_id = ?", (chat_id,)).fetchall():
        shutil.rmtree(folder(app) / r["id"], ignore_errors=True)
    conn.execute("DELETE FROM uploads WHERE chat_id = ?", (chat_id,))


@router.post("/uploads")
async def upload(request: Request, app: Party = Depends(party)):
    ctype = request.headers.get("content-type") or ""
    if not ctype.lower().startswith("multipart/form-data"):
        raise HTTPException(415, "send the file as multipart/form-data, in the field `file`")
    data, filename = _multipart_file(ctype, await _body(request, FILE_MAX + 64 * 1024))
    if len(data) > FILE_MAX:
        raise HTTPException(413, f"too big: the limit is {FILE_MAX // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(400, "the file is empty")
    uid = "u_" + secrets.token_hex(6)
    name = _safe_name(filename)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    # A screenshot from the keyboard can arrive without an extension: say what it is.
    if mime == "application/octet-stream":
        for magic, ext, kind in ((b"\x89PNG", ".png", "image/png"), (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
                                 (b"GIF8", ".gif", "image/gif"), (b"%PDF", ".pdf", "application/pdf")):
            if data.startswith(magic):
                name, mime = name + ext, kind
                break
        else:
            if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                name, mime = name + ".webp", "image/webp"
    where = folder(app) / uid
    where.mkdir(parents=True, mode=0o700)
    (where / name).write_bytes(data)
    with app.conn() as conn:
        conn.execute("INSERT INTO uploads (id, name, mime, size, created_at) VALUES (?, ?, ?, ?, ?)",
                     (uid, name, mime, len(data), time.time()))
        conn.commit()
        return upload_row(conn.execute("SELECT * FROM uploads WHERE id = ?", (uid,)).fetchone())


@router.get("/uploads/{upload_id}")
def read_upload(upload_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        r = conn.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone() if ID.match(upload_id) else None
    if not r or not os.path.isfile(path_of(app, r)):
        raise HTTPException(404, "no such upload")
    return FileResponse(path_of(app, r), media_type=r["mime"], filename=r["name"],
                        content_disposition_type="inline",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})
