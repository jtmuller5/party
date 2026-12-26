"""The Android app, served by your own Party server so the app can update itself.

A build is published with `party-server publish APP.apk --version V` (or `POST
/releases/android`). The app asks `GET /releases/android/latest` whether a newer build
exists, downloads `GET /releases/android/{build}.apk`, checks the sha256 and installs it.

PUBLISHING IS ORDERED SO A CLIENT NEVER SEES A BUILD BEFORE ITS FILE IS COMPLETE: the APK
is streamed to a temp file (hashing as it goes), fsynced and renamed into place, and only
then is `latest.json` written to a temp file and renamed over the old one. The last
`KEEP` builds stay on disk, so a phone mid-download of the previous build still gets it.

PATCHES: publishing also makes `party-<from>-<build>.patch` from each earlier build still
here (apkpatch.py), listed in `latest.json` as `patches`. The app downloads one instead of
the APK and rebuilds the APK from its own. A patch that fails only costs a full download.

Builds live in `<data dir>/releases/android/` (the folder holding the database). They are
read from disk on every request, so publishing needs no restart.

THE MAC APP (2026-12-06) updates through Sparkle from `GET /releases/mac/appcast.xml`,
which names `GET /releases/mac/Party-{build}.dmg`. `app/ship-mac.sh` writes both into
`<data dir>/releases/mac/` on this machine, the disk image first and the feed last. Both
are open (auth.MAC_OPEN): Sparkle sends no token.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .state import Party, party

router = APIRouter()

KEEP = 3
SIZE_MAX = 512 * 1024 * 1024
CHUNK = 1024 * 1024
APK_NAME = re.compile(r"^party-(\d+)\.apk$")
PATCH_NAME = re.compile(r"^party-(\d+)-(\d+)\.patch$")
PATCH_TIMEOUT = 300
_lock = threading.Lock()


def releases_dir(app: Party) -> Path:
    return Path(app.config.db).expanduser().resolve().parent / "releases" / "android"


def latest(app: Party) -> Optional[dict]:
    try:
        d = json.loads((releases_dir(app) / "latest.json").read_text())
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


@router.get("/releases/android/latest")
def get_latest(app: Party = Depends(party)):
    d = latest(app)
    if d is None:
        raise HTTPException(404, "no Android build has been published")
    return d


# By build number, never "the latest": a build published mid-download cannot hand the
# phone a file that does not match the sha256 it was just given.
@router.get("/releases/android/{build}.apk")
def get_apk(build: int, app: Party = Depends(party)):
    path = releases_dir(app) / f"party-{build}.apk"
    if build <= 0 or not path.is_file():
        raise HTTPException(404, f"no build {build}")
    return FileResponse(path, media_type="application/vnd.android.package-archive",
                        filename=path.name, headers={"Cache-Control": "no-store"})


@router.get("/releases/android/{old}-{build}.patch")
def get_patch(old: int, build: int, app: Party = Depends(party)):
    path = releases_dir(app) / f"party-{old}-{build}.patch"
    if not path.is_file():
        raise HTTPException(404, f"no patch from {old} to {build}")
    return FileResponse(path, media_type="application/octet-stream",
                        filename=path.name, headers={"Cache-Control": "no-store"})


def mac_dir(app: Party) -> Path:
    return releases_dir(app).parent / "mac"


@router.get("/releases/mac/appcast.xml")
def mac_appcast(app: Party = Depends(party)):
    path = mac_dir(app) / "appcast.xml"
    if not path.is_file():
        raise HTTPException(404, "no Mac build has been published")
    return FileResponse(path, media_type="application/rss+xml", headers={"Cache-Control": "no-store"})


@router.get("/releases/mac/Party-{build}.dmg")
def mac_dmg(build: int, app: Party = Depends(party)):
    path = mac_dir(app) / f"Party-{build}.dmg"
    if build <= 0 or not path.is_file():
        raise HTTPException(404, f"no Mac build {build}")
    return FileResponse(path, media_type="application/x-apple-diskimage", filename=path.name)


def _builds(folder: Path) -> list[int]:
    """The builds on disk, newest first."""
    return sorted((int(m.group(1)) for m in (APK_NAME.match(p.name) for p in folder.iterdir()) if m),
                  reverse=True)


def _patches(folder: Path, build: int, size: int) -> dict[str, int]:
    """Make a patch from each earlier build: {from build: patch size}. In processes of their
    own, because each needs about 17 times the APK in memory for a few seconds."""
    new = folder / f"party-{build}.apk"

    def make(old: int) -> int:
        out = folder / f"party-{old}-{build}.patch"
        try:
            subprocess.run([sys.executable, str(Path(__file__).with_name("apkpatch.py")),
                            str(folder / f"party-{old}.apk"), str(new), str(out)],
                           check=True, capture_output=True, timeout=PATCH_TIMEOUT)
            n = out.stat().st_size
        except (OSError, subprocess.SubprocessError):
            return 0
        if n > size // 2:   # not worth the work on the phone
            out.unlink()
            return 0
        return n

    olds = [b for b in _builds(folder) if b < build][:KEEP - 1]
    with ThreadPoolExecutor(max_workers=KEEP) as pool:
        return {str(b): n for b, n in zip(olds, pool.map(make, olds)) if n}


def _prune(folder: Path) -> None:
    keep = _builds(folder)[:KEEP]
    for p in folder.iterdir():
        apk, patch = APK_NAME.match(p.name), PATCH_NAME.match(p.name)
        # A patch to the build before this one stays for a phone in the middle of it.
        if (apk and int(apk.group(1)) not in keep) or (patch and int(patch.group(2)) not in keep[:2]):
            try:
                p.unlink()
            except OSError:
                pass


@router.post("/releases/android")
def publish(file: UploadFile = File(...), build: int = Form(...), version: str = Form(...),
            notes: str = Form(""), sha256: str = Form(""), app: Party = Depends(party)):
    version = version.strip()
    if not version or len(version) > 40:
        raise HTTPException(400, "version: 1 to 40 characters")
    if build <= 0:
        raise HTTPException(400, "build must be a positive integer")
    folder = releases_dir(app)
    folder.mkdir(parents=True, exist_ok=True)
    with _lock:
        current = latest(app)
        if current and build <= int(current.get("build", 0)):
            raise HTTPException(409, f"build must be greater than the latest ({current['build']})")
        digest = hashlib.sha256()
        size = 0
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".upload-", suffix=".apk")
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = file.file.read(CHUNK)
                    if not chunk:
                        break
                    if size == 0 and not chunk.startswith(b"PK\x03\x04"):
                        raise HTTPException(400, "that is not an APK (not a zip file)")
                    size += len(chunk)
                    if size > SIZE_MAX:
                        raise HTTPException(413, "the APK is over 512 MB")
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            if size == 0:
                raise HTTPException(400, "the file is empty")
            sha = digest.hexdigest()
            if sha256.strip() and sha256.strip().lower() != sha:
                raise HTTPException(400, f"sha256 mismatch: the server computed {sha}")
            os.replace(tmp, folder / f"party-{build}.apk")
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        release = {"build": build, "version": version, "size": size, "sha256": sha,
                   "patches": _patches(folder, build, size), "notes": notes.strip()[:5000], "published_at": time.time()}
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".latest-", suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump(release, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, folder / "latest.json")   # LAST: the build is now visible
        _prune(folder)
    return release
