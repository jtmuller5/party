"""Files attached to a loop: `.party/loops/<slug>/files/`, beside its LOOP.md.

2026-11-20: "add the ability to attach files to chats and loops in addition to
images." A loop is a standing agent, so a file attached to it is standing context, not a
one-off turn: it goes in the loop's own folder, where every run is shown it in the folder
listing and told what `files/` is (loopdir.prompt_block), and where the builder chat can
read it. Like the rest of the folder it is meant to be committed; the next run commits
it by path with its own work.

Only for a loop whose run directory is a git repo, the same rule as the folder. Files go
over the same ssh (or local bash) as everything else here, content on stdin.
"""
from __future__ import annotations

import mimetypes
import re
import shlex
import subprocess
from contextlib import closing

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from .goals import _ssh_argv
from . import loopdir
from . import loops

router = APIRouter()

DIR = "files"
# They are committed with the repo, so a cap well under what a chat takes.
MAX_BYTES = 25 * 1024 * 1024
TIMEOUT = 120


def _where(loop_id: str) -> tuple[dict, str, str]:
    """(machine, run directory, the files/ folder relative to it)."""
    with closing(loops._db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        project = loops._project_of(conn, loop) if loop["project_id"] else None
        m, wd = loops.loop_where(conn, loop, project)
        slug = loopdir.slug_for(conn, loop)
    return m, wd, loopdir.rel(slug) + "/" + DIR


def _name(raw: str) -> str:
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    if not name:
        raise HTTPException(400, "a file needs a name")
    return name[:120]


def _run(m, script: str, data: bytes | None = None, timeout: int = TIMEOUT):
    try:
        return subprocess.run(_ssh_argv(m, script), input=data, capture_output=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "the loop's machine did not answer in time")


def _repo(wd: str) -> str:
    return (f"cd {shlex.quote(wd)} 2>/dev/null || exit 9; "
            "git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 8; ")


def _fail(pr, doing: str):
    if pr.returncode == 8:
        raise HTTPException(409, "this loop has no folder: its run directory is not a "
                                 "git repo")
    if pr.returncode == 9:
        raise HTTPException(502, "the loop's run directory is missing")
    raise HTTPException(502, "%s: %s" % (doing, (pr.stderr or b"").decode()[-200:]))


@router.get("/loops/{loop_id}/files")
def list_files(loop_id: str):
    """The loop's attached files, by name: [{name, size}]."""
    m, wd, d = _where(loop_id)
    pr = _run(m, _repo(wd) + f"for f in {shlex.quote(d)}/*; do [ -f \"$f\" ] && "
              "printf '%s\\t%s\\n' \"$(wc -c <\"$f\" | tr -d ' ')\" \"${f##*/}\"; done; "
              "exit 0", timeout=30)
    if pr.returncode != 0:
        _fail(pr, "could not list the files")
    out = []
    for line in pr.stdout.decode(errors="replace").splitlines():
        size, _, name = line.partition("\t")
        if name:
            out.append({"name": name, "size": int(size or 0), "path": d + "/" + name})
    return sorted(out, key=lambda f: f["name"].lower())


@router.post("/loops/{loop_id}/files")
async def add_files(loop_id: str, files: list[UploadFile] = File(...)):
    """Write each upload into the loop's files/ folder (a file of the same name is
    replaced). Answers the list as it now stands."""
    m, wd, d = _where(loop_id)
    for upload in files:
        name = _name(upload.filename)
        data = await upload.read()
        if not data:
            raise HTTPException(400, "%s is empty" % name)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "%s is over 25 MB; loop files are committed with "
                                     "the repo" % name)
        target = shlex.quote(d + "/" + name)
        pr = _run(m, _repo(wd) + f"mkdir -p {shlex.quote(d)} && cat > {target}", data)
        if pr.returncode != 0:
            _fail(pr, "could not save %s" % name)
    return list_files(loop_id)


@router.get("/loops/{loop_id}/files/{name}")
def get_file(loop_id: str, name: str, download: bool = False):
    """One attached file's bytes, for the viewer."""
    name = _name(name)
    m, wd, d = _where(loop_id)
    pr = _run(m, _repo(wd) + f"cat {shlex.quote(d + '/' + name)}")
    if pr.returncode != 0:
        if pr.returncode in (8, 9):
            _fail(pr, "")
        raise HTTPException(404, "no such file")
    media = mimetypes.guess_type(name)[0] or "application/octet-stream"
    disposition = "attachment" if download else "inline"
    return Response(pr.stdout, media_type=media, headers={
        "Content-Disposition": '%s; filename="%s"' % (disposition, name),
        "X-Content-Type-Options": "nosniff"})


@router.delete("/loops/{loop_id}/files/{name}")
def delete_file(loop_id: str, name: str):
    """Remove one. The deletion shows in git like any other change to the folder."""
    name = _name(name)
    m, wd, d = _where(loop_id)
    pr = _run(m, _repo(wd) + f"rm -f -- {shlex.quote(d + '/' + name)}", timeout=30)
    if pr.returncode != 0:
        _fail(pr, "could not delete %s" % name)
    return list_files(loop_id)
