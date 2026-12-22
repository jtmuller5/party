"""A project's icon: the app icon it already has in its folder.

Most projects that ship something carry their icon: an iOS `AppIcon`, an Android
`ic_launcher`, a web app's `apple-touch-icon`, an `icon.png`. Party finds it and shows it,
so a project looks like what it is. Nothing is uploaded or copied: the icon is the file in
the folder, read when asked for.

WHERE IT LOOKS. In the project's folder and its subfolders two levels down (an `app/` or
`apps/web/` beside a server), for the fixed places in `PLACES`, best first: a large square
made to be an icon beats a favicon. Only PNG, WebP, JPEG and GIF: the phone draws those
(not `.ico`, not SVG). The icon a new Flutter app is generated with is passed over.

`projects.icon_path` is the user's choice: '' takes the best one found, a path (relative
to the project) takes that file, and 'none' shows the letter tile even when there is one.
A chosen file that is gone falls back to the best one found.
"""
from __future__ import annotations

import glob
import hashlib
import io
import os
import threading
import time
from functools import lru_cache
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from PIL import Image

from .state import Party, party

router = APIRouter()

NONE = "none"
TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif"}
# Best first. Each is a glob under a base folder (the project, or a subfolder of it).
PLACES = (
    # Full-bleed squares, made to be masked: the best fit for a rounded tile.
    "ios/*/Assets.xcassets/AppIcon.appiconset/*1024*.png",
    "ios/*/Images.xcassets/AppIcon.appiconset/*1024*.png",
    "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
    "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.webp",
    "android/app/src/main/res/mipmap-xxhdpi/ic_launcher.png",
    "android/app/src/main/res/mipmap-xxhdpi/ic_launcher.webp",
    "macos/*/Assets.xcassets/AppIcon.appiconset/*1024*.png",
    "web/icons/Icon-512.png",
    "public/icon-512.png", "public/icon-512x512.png", "public/android-chrome-512x512.png",
    "public/apple-touch-icon.png", "public/icon.png", "public/logo.png",
    "app/icon.png", "app/apple-icon.png", "src/app/icon.png", "src/app/apple-icon.png",
    "static/icon.png", "static/apple-touch-icon.png",
    "assets/icon.png", "assets/icon/icon.png", "assets/images/icon.png", "assets/app_icon.png",
    "assets/logo.png", "icon.png", "logo.png",
    # Small, but better than a letter.
    "public/favicon.png", "web/favicon.png", "static/favicon.png", "favicon.png",
)
SKIP = {"node_modules", "build", "dist", "Pods", "vendor", "venv", "target", "__pycache__", "out",
        "coverage", "DerivedData"}
# The icon a new Flutter app is generated with, by size then SHA-256: a project still
# carrying it has no icon of its own, and five projects in a row with the same blue F say
# nothing.
TEMPLATE = {
    917: "7ab2525f4b86b65d3e4c70358a17e5a1aaf6f437f99cbcc046dad73d59bb9015",
    1031: "4d470bf22d5c17d84edc5f82516d1ba8a1c09559cd761cefb792f86d9f52b540",
    1443: "3c34e1f298d0c9ea3455d46db6b7759c8211a49e9ec6e44b635fc5c87dfb4180",
    8252: "baccb205ae45f0b421be1657259b4943ac40c95094ab877f3bcbe12cd544dcbe",
    10932: "7770183009e914112de7d8ef1d235a6a30c5834424858e0d2f8253f6b8d31926",
    102994: "6232e5815af17e25e0268b2fec7aea9e068cc92ec709e9605c2b31df4ff2a313",
}
BASES_MAX = 150
FOUND_MAX = 40
TTL = 600.0

_lock = threading.Lock()
_cache: dict[str, tuple[float, list[str]]] = {}


def _bases(root: str) -> list[tuple[int, str]]:
    """The project's folder and its subfolders two levels down, as (depth, path)."""
    out, level = [(0, root)], [root]
    for depth in (1, 2):
        nxt = []
        for folder in level:
            try:
                names = sorted(e.name for e in os.scandir(folder)
                               if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                               and e.name not in SKIP)
            except OSError:
                continue
            for name in names:
                if len(out) >= BASES_MAX:
                    return out
                path = os.path.join(folder, name)
                out.append((depth, path))
                nxt.append(path)
        level = nxt
    return out


def _is_template(path: str) -> bool:
    try:
        want = TEMPLATE.get(os.path.getsize(path))
        if not want:
            return False
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest() == want
    except OSError:
        return False


def scan(root: str) -> list[str]:
    """Every icon found, best first, as paths relative to `root`."""
    found: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    bases = _bases(root)
    for rank, place in enumerate(PLACES):
        for depth, base in bases:
            for path in glob.glob(os.path.join(glob.escape(base), place)):
                rel = os.path.relpath(path, root)
                if rel in seen or not os.path.isfile(path) or _is_template(path):
                    continue
                seen.add(rel)
                found.append((rank, depth, rel))
    found.sort()
    return [rel for _, _, rel in found[:FOUND_MAX]]


def candidates(root: str, fresh: bool = False) -> list[str]:
    now = time.time()
    with _lock:
        hit = _cache.get(root)
        if hit and not fresh and now - hit[0] < TTL:
            return hit[1]
    found = scan(root) if os.path.isdir(root) else []
    with _lock:
        _cache[root] = (now, found)
    return found


def chosen(root: str, icon_path: str) -> Optional[str]:
    """The icon to show, relative to `root`, or None for the letter tile."""
    if icon_path == NONE:
        return None
    found = candidates(root)
    if icon_path and icon_path in found and os.path.isfile(os.path.join(root, icon_path)):
        return icon_path
    return next((rel for rel in found if os.path.isfile(os.path.join(root, rel))), None)


def version(root: str, icon_path: str) -> Optional[str]:
    """Changes when the icon does, so the app knows to fetch it again. None: no icon."""
    rel = chosen(root, icon_path)
    if not rel:
        return None
    try:
        st = os.stat(os.path.join(root, rel))
    except OSError:
        return None
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


def check_choice(root: str, value: str) -> str:
    """A value for `icon_path`, or 400."""
    value = (value or "").strip()
    if value in ("", NONE) or value in candidates(root, fresh=True):
        return value
    raise HTTPException(400, "icon_path: not one of this project's icons (see GET /projects/{id}/icons)")


def _project(app: Party, project_id: str):
    with app.conn() as conn:
        r = conn.execute("SELECT path, icon_path FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such project")
    return r


@router.get("/projects/{project_id}/icons")
def list_icons(project_id: str, app: Party = Depends(party)):
    """The icons found in the project, best first, and which one shows."""
    r = _project(app, project_id)
    found = candidates(r["path"], fresh=True)
    return {"icons": [{"path": rel} for rel in found], "icon_path": r["icon_path"],
            "shown": chosen(r["path"], r["icon_path"])}


@lru_cache(maxsize=256)
def _small(full: str, mtime_ns: int, size: int) -> Optional[bytes]:
    """The picture as a PNG no larger than `size` a side; None when it cannot be read or
    is that small already. `mtime_ns` is only there to forget a changed file."""
    try:
        with Image.open(full) as im:
            if max(im.size) <= size:
                return None
            im = im.convert("RGBA")
            im.thumbnail((size, size), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "PNG")
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


@router.get("/projects/{project_id}/icon")
def read_icon(project_id: str, path: str = "", size: int = Query(0, ge=0, le=1024),
              app: Party = Depends(party)):
    """The project's icon, or with `path` one of the icons `/icons` lists. With `size`, a
    large one comes scaled down to that many pixels a side."""
    r = _project(app, project_id)
    if path:
        # Only what the scan found: never a path the caller made up.
        if path not in candidates(r["path"]):
            raise HTTPException(404, "not one of this project's icons")
        rel: Optional[str] = path
    else:
        rel = chosen(r["path"], r["icon_path"])
    full = os.path.join(r["path"], rel) if rel else ""
    if not rel or not os.path.isfile(full):
        raise HTTPException(404, "this project has no icon")
    if size:
        small = _small(full, os.stat(full).st_mtime_ns, size)
        if small:
            return Response(small, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
    return FileResponse(full, media_type=TYPES.get(os.path.splitext(full)[1].lower(), "image/png"),
                        headers={"Cache-Control": "private, max-age=86400"})
