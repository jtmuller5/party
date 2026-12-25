"""Pictures in the feed: what an agent found or made, shown with what it says about it.

An agent names files on this machine (`images` of forum_post and forum_comment). Each is
copied beside the database, so it stays when a worktree goes, and goes with its party. The
posts have them as JSON: `[{id, name, w, h}]`.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from ..competitions import thumbnail
from ..state import Party, party

router = APIRouter()

MANY, SIZE_MAX, PIXELS_MAX = 6, 20 * 1024 * 1024, 80_000_000
# What the apps can draw: Pillow's name for it, its ending and its type.
KINDS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "WEBP": ("webp", "image/webp"), "GIF": ("gif", "image/gif")}
TYPES = dict(KINDS.values())
ID = re.compile(r"^i_[0-9a-f]{12}\.(png|jpg|webp|gif)$")


class Bad(ValueError):
    """Why a picture cannot be shown, in words for the agent."""


def folder(app: Party, party_id: str) -> Path:
    return Path(app.config.db).parent / "party-images" / party_id


def _look(path: str) -> tuple[str, int, int]:
    """(ending, width, height)."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            kind, (w, h) = im.format, im.size
    except Exception:  # noqa: BLE001 -- whatever Pillow makes of a file that is no picture
        raise Bad(f"images: {path} is not a picture that opens")
    if kind not in KINDS:
        raise Bad(f"images: {path} is {kind}; give a png, jpg, webp or gif")
    if w * h > PIXELS_MAX:
        raise Bad(f"images: {path} is {w}x{h}, too large for a phone: make it smaller")
    return KINDS[kind][0], w, h


def _copy(path: str, to: Path) -> tuple[int, int] | None:
    """The file as it is; a photo a camera marked as turned is turned for good, and its new size returned."""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        if im.format in ("JPEG", "WEBP") and im.getexif().get(0x0112, 1) != 1:
            turned = ImageOps.exif_transpose(im)
            turned.save(to, im.format, quality=92)
            return turned.size
    shutil.copyfile(path, to)
    return None


def take(app: Party, party_id: str, given) -> list[dict]:
    """Copies of the files an agent named. All are looked at before any is copied."""
    if not given:
        return []
    if not isinstance(given, list) or not all(isinstance(p, str) and p.strip() for p in given):
        raise Bad("images: a list of file paths")
    if len(given) > MANY:
        raise Bad(f"images: at most {MANY} with one post: choose the best")
    found = []
    for path in dict.fromkeys(p.strip() for p in given):
        if not os.path.isabs(path) or not os.path.isfile(path):
            raise Bad(f"images: there is no file {path}")
        if os.path.getsize(path) > SIZE_MAX:
            raise Bad(f"images: {path} is over {SIZE_MAX // 1024 // 1024} MB: make it smaller")
        found.append((path, *_look(path)))
    to = folder(app, party_id)
    to.mkdir(parents=True, exist_ok=True)
    out = []
    for path, ending, w, h in found:
        name = f"i_{secrets.token_hex(6)}.{ending}"
        w, h = _copy(path, to / name) or (w, h)
        out.append({"id": name, "name": os.path.basename(path)[:120], "w": w, "h": h})
    return out


def keep(conn, post_id: int, images: list[dict]) -> None:
    if images:
        conn.execute("UPDATE party_posts SET images = ? WHERE id = ?", (json.dumps(images), post_id))


def lines(app: Party, r) -> str:
    """For an agent that reads the post: where its pictures are."""
    got = json.loads(r["images"])
    return "".join(f"\n[image {i['name']}: {folder(app, r['party_id']) / i['id']}]" for i in got)


def drop(app: Party, party_id: str) -> None:
    shutil.rmtree(folder(app, party_id), ignore_errors=True)


@router.get("/parties/{party_id}/images/{image_id}")
def read_image(party_id: str, image_id: str, w: int = 0, app: Party = Depends(party)):
    """One picture; with `w` a JPEG at most about that wide."""
    with app.conn() as conn:
        known = conn.execute("SELECT 1 FROM parties WHERE id = ?", (party_id,)).fetchone()
    at = folder(app, party_id)
    if not known or not ID.match(image_id) or not (at / image_id).is_file():
        raise HTTPException(404, "no such picture")
    # A picture never changes under its id.
    keep_it = {"Cache-Control": "private, max-age=604800"}
    small = thumbnail(str(at), str(at / image_id), w) if w > 0 else None
    if small:
        return FileResponse(small, media_type="image/jpeg", headers=keep_it)
    return FileResponse(at / image_id, media_type=TYPES[image_id.rsplit(".", 1)[1]], headers=keep_it)
