"""Browse a loop's own folder from the app (2026-11-21: "I want to be able to see
the files in the loop's folder from the Party app").

The folder is `.party/loops/<slug>/` in the loop's run directory (loopdir.py): LOOP.md,
NOTES.md, the journal, its scripts and databases, files/. READ-ONLY: runs and the builder
chat write here and commit; an editor on the phone would race them.

    GET /loops/{id}/folder?path=<sub>        {root, path, dirs, files: [{name, size, mtime}]}
    GET /loops/{id}/folder/file?path=<file>  {path, size, text, truncated, binary}

`path` is relative to the folder and may not climb out of it. Hidden entries and
__pycache__ are left out, as loopdir's own listing does.
"""
from __future__ import annotations

import posixpath
import shlex

from fastapi import APIRouter, HTTPException

from . import loop_files
from . import loopdir

router = APIRouter()

LIST_MAX = 500
READ_MAX = 200_000
_DIRS = "__LOOPLAND_DIRS__"
_FILES = "__LOOPLAND_FILES__"


def _sub(path: str | None) -> str:
    """A clean path inside the folder ('' for the folder itself), or 400."""
    raw = (path or "").replace("\\", "/").strip().strip("/")
    if not raw:
        return ""
    clean = posixpath.normpath(raw)
    if clean.startswith("..") or clean.startswith("/") or "/../" in "/%s/" % clean:
        raise HTTPException(400, "that path is outside the loop's folder")
    return "" if clean == "." else clean


def _folder(loop_id: str) -> tuple[dict, str, str]:
    """(machine, run directory, the loop's folder relative to it)."""
    m, wd, files_dir = loop_files._where(loop_id)
    return m, wd, files_dir.rsplit("/", 1)[0]


@router.get("/loops/{loop_id}/folder")
def list_folder(loop_id: str, path: str | None = None):
    sub = _sub(path)
    m, wd, rel = _folder(loop_id)
    target = shlex.quote(rel + ("/" + sub if sub else ""))
    script = (loop_files._repo(wd)
              + f"[ -d {target} ] || exit 7; cd {target} || exit 7; "
              f"echo {_DIRS}; find . -mindepth 1 -maxdepth 1 -type d -not -name '.*' "
              f"-not -name __pycache__ | sed 's|^\\./||' | LC_ALL=C sort | head -n {LIST_MAX}; "
              f"echo {_FILES}; find . -mindepth 1 -maxdepth 1 -type f -not -name '.*' "
              f"-printf '%s\\t%T@\\t%f\\n' | LC_ALL=C sort -t'\t' -k3 | head -n {LIST_MAX}")
    pr = loop_files._run(m, script, timeout=30)
    if pr.returncode == 7:
        raise HTTPException(404, "no such folder" if sub else
                            "this loop's folder does not exist yet; its first run makes it")
    if pr.returncode != 0:
        loop_files._fail(pr, "could not list the folder")
    out = (pr.stdout or b"").decode("utf-8", "replace")
    if _DIRS not in out or _FILES not in out:
        raise HTTPException(502, "could not list the folder")
    dirs_part, files_part = out.split(_DIRS, 1)[1].split(_FILES, 1)
    files = []
    for line in files_part.strip().splitlines():
        size, mtime, name = (line.split("\t", 2) + ["", ""])[:3]
        if name:
            try:
                files.append({"name": name, "size": int(size), "mtime": float(mtime)})
            except ValueError:
                files.append({"name": name, "size": 0, "mtime": 0})
    return {"root": posixpath.join(wd, rel), "path": sub,
            "dirs": [d for d in dirs_part.strip().splitlines() if d],
            "files": files}


@router.get("/loops/{loop_id}/folder/file")
def read_file(loop_id: str, path: str):
    sub = _sub(path)
    if not sub:
        raise HTTPException(400, "which file?")
    m, wd, rel = _folder(loop_id)
    f = shlex.quote(rel + "/" + sub)
    script = (loop_files._repo(wd)
              + f"[ -f {f} ] || exit 7; stat -c %s {f}; head -c {READ_MAX + 1} {f}")
    pr = loop_files._run(m, script, timeout=30)
    if pr.returncode == 7:
        raise HTTPException(404, "no such file")
    if pr.returncode != 0:
        loop_files._fail(pr, "could not read the file")
    head, _, data = (pr.stdout or b"").partition(b"\n")
    try:
        size = int(head.strip() or 0)
    except ValueError:
        size = len(data)
    truncated = len(data) > READ_MAX
    data = data[:READ_MAX]
    binary = b"\x00" in data[:8000]
    return {"path": sub, "size": size, "truncated": truncated, "binary": binary,
            "text": "" if binary else data.decode("utf-8", "replace")}
