"""Request files: the agent's half of `server/party_server/requests_files.py`.

    <project>/.party/requests/<id>.json      one file per request, written atomically
    <project>/.party/requests/.gitignore     "*", so requests never land in git (the rest of
                                             .party/ holds a project's committed loop files)

The project folder is `--project`, else the git toplevel of the current folder, else the
current folder. Writing a request needs no server: the Party server watches the folder
and shows the request on the project's page.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

ID = re.compile(r"^r_\d+_[0-9a-f]{6}$")
QUESTION_TYPES = ("text", "long", "choice", "multi", "yes_no", "number")
QUESTIONS_MAX = 20
OPTIONS_MAX = 20


class RequestError(Exception):
    pass


def project_dir(explicit: str = "") -> Path:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not p.is_dir():
            raise RequestError(f"no such folder: {p}")
        return p
    cwd = os.getcwd()
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(cwd)


def requests_dir(project: Path) -> Path:
    return project / ".party" / "requests"


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def ensure_dir(project: Path) -> Path:
    d = requests_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    ignore = d / ".gitignore"
    if not ignore.exists():
        write_atomic(ignore, "*\n")
    return d


def new_id() -> str:
    return f"r_{int(time.time())}_{os.urandom(3).hex()}"


def check_questions(questions) -> list[dict]:
    """The same rules the server applies, so a request is never silently ignored."""
    if not isinstance(questions, list) or not 1 <= len(questions) <= QUESTIONS_MAX:
        raise RequestError(f"questions: a list of 1 to {QUESTIONS_MAX} questions")
    out, ids = [], set()
    for i, q in enumerate(questions, 1):
        if isinstance(q, str):
            q = {"label": q}
        if not isinstance(q, dict) or not str(q.get("label") or "").strip():
            raise RequestError(f"question {i} has no label")
        q = dict(q)
        q["id"] = str(q.get("id") or f"q{i}").strip()[:60]
        if q["id"] in ids:
            raise RequestError(f"question {i}: id {q['id']!r} is used twice")
        ids.add(q["id"])
        qtype = q.get("type") or "text"
        if qtype not in QUESTION_TYPES:
            raise RequestError(f"question {i}: type must be one of {', '.join(QUESTION_TYPES)}")
        q["type"] = qtype
        if qtype in ("choice", "multi"):
            opts = q.get("options")
            if (not isinstance(opts, list) or not 1 <= len(opts) <= OPTIONS_MAX
                    or not all(str(o).strip() for o in opts)):
                raise RequestError(f"question {i}: a {qtype} needs 1 to {OPTIONS_MAX} options")
        link = str(q.get("link") or "")
        if link and not link.startswith(("http://", "https://")):
            raise RequestError(f"question {i}'s link must start with http:// or https://")
        out.append(q)
    return out


def path_of(project: Path, rid: str) -> Path:
    if not ID.match(rid):
        raise RequestError(f"not a request id: {rid}")
    return requests_dir(project) / f"{rid}.json"


def read(project: Path, rid: str) -> dict:
    p = path_of(project, rid)
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        raise RequestError(f"no request {rid} in {requests_dir(project)}") from None
    except ValueError as e:
        raise RequestError(f"{p} is not valid JSON: {e}") from None


def save(project: Path, req: dict) -> Path:
    ensure_dir(project)
    p = path_of(project, req["id"])
    write_atomic(p, json.dumps(req, indent=1) + "\n")
    return p


def create(project: Path, title: str, questions, intro: str = "", session_id: str = "",
           by: str = "") -> tuple[dict, Path]:
    now = time.time()
    req = {"version": 1, "id": new_id(), "session_id": session_id, "title": title[:200],
           "intro": intro, "questions": check_questions(questions), "status": "open",
           "answers": {}, "note": "", "created_at": now, "updated_at": now,
           "answered_at": None, "by": by}
    return req, save(project, req)


def revise(project: Path, rid: str, questions, title: Optional[str] = None,
           intro: Optional[str] = None) -> Path:
    req = read(project, rid)
    req.update(questions=check_questions(questions), status="open", answers={}, note="",
               answered_at=None, updated_at=time.time())
    if title:
        req["title"] = title[:200]
    if intro is not None:
        req["intro"] = intro
    return save(project, req)


def close(project: Path, rid: str, answers: Optional[dict] = None, note: str = "") -> Path:
    """The user answered somewhere else (in the chat): the request is answered, with what
    they said, so it leaves the app's open list and a `wait` on it ends."""
    req = read(project, rid)
    now = time.time()
    req.update(status="answered", answers=answers or {}, note=note, answered_at=now, updated_at=now,
               deferred_until=None)
    return save(project, req)


def list_requests(project: Path, include_closed: bool = False) -> list[dict]:
    out = []
    try:
        names = sorted(os.listdir(requests_dir(project)))
    except OSError:
        return []
    for name in names:
        if not name.endswith(".json") or not ID.match(name[:-5]):
            continue
        try:
            r = json.loads((requests_dir(project) / name).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(r, dict) and (include_closed or r.get("status") == "open"):
            out.append(r)
    return sorted(out, key=lambda r: r.get("created_at") or 0)
