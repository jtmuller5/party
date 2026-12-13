"""Human-judged competitions: the owner scores each entry with a slider (skills/compete/human.py).

When a round's builds are done the runner sets `status: awaiting_judge`, writes
`rounds/<n>/awaiting.json` and `rounds/<n>/aliases.json` (A, B, C... shuffled per round, so a
label does not give the model away) and waits for `rounds/<n>/human_verdict.json`. Party:

- NOTIFIES once per round (`notify_once`, from the auto-start loop every 15 s): a row in
  `loop_notifications` with `loop_id = "competition:<project>:<slug>:<round>"`, which For you
  opens as the judging screen.
- SHOWS the round blind (`GET …/rounds/{n}/human`): one card per alias, with its screenshots,
  recordings, whether it has a live page, and the first WRITEUP_MAX characters of its
  submission. Labels and models only once the verdict is in.
- WRITES the verdict (`POST …/rounds/{n}/verdict`), translating aliases back to labels, and
  starts the runner if none is alive (a reboot ends the runner's scope while it waits).
- SERVES LIVE PREVIEWS: `POST …/rounds/{n}/{alias}/preview` answers `/previews/<token>/site/`,
  token-free for PREVIEW_MINUTES, confined to that entry's `evidence/` folder and sent with
  PREVIEW_CSP (connect-src 'none': a page cannot call home or reach this API). The token is
  signed with the server's token, so a link survives a restart of the server.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import time
from contextlib import closing
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import competitions as comp
from .state import Party, party

router = APIRouter()

WRITEUP_MAX = 1500
NOTE_MAX = 2000
PREVIEW_MINUTES = 120
VIDEO_TYPES = {".webm": "video/webm", ".mp4": "video/mp4", ".mov": "video/quicktime"}
# The same as skills/compete/human.py's PREVIEW_CSP (a test keeps them equal): the harness
# loads each page under it, so a page that breaks here breaks there first.
PREVIEW_CSP = ("default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; "
               "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
               "media-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'none'; "
               "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# A bracket game's replay (competition_bracket.py) is served by the same signed route: its token
# carries this round and the game's folder (bracket/<match>/g<n>) as the label.
REPLAY_ROUND = -1
# an arena's games are ffa/r<k>/g<n>; a bracket's season k >= 2 plays in bracket/s<k>/<match>/g<n>
REPLAY_DIR = re.compile(r"^(?:bracket(?:/s\d+)?|ffa)/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+$")
PREVIEW_HEADERS = {"Content-Security-Policy": PREVIEW_CSP, "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


# --- The round, blind -------------------------------------------------------------------------

def _json(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _round_dir(folder: str, rnd: int) -> str:
    return os.path.join(folder, "rounds", str(rnd))


def aliases(folder: str, rnd: int) -> dict[str, str]:
    """{alias: label} for the round; {} before the runner wrote it."""
    a = _json(os.path.join(_round_dir(folder, rnd), "aliases.json")) or {}
    return {str(k): str(v) for k, v in a.items()}


def _harness_ok(entry_dir: str) -> Optional[bool]:
    try:
        with open(os.path.join(entry_dir, "harness.log"), errors="replace") as f:
            f.readline()
            return f.readline().strip() == "exit 0"
    except OSError:
        return None


def _harness_tail(entry_dir: str) -> str:
    try:
        with open(os.path.join(entry_dir, "harness.log"), errors="replace") as f:
            return f.read()[-400:].strip()
    except OSError:
        return ""


def _files(folder: str, evidence: str) -> tuple[list[str], list[str]]:
    """The entry's screenshots and recordings (relative to the competition folder), not the site's own files."""
    images, videos = [], []
    if not os.path.isdir(evidence):
        return images, videos
    for root, dirs, names in os.walk(evidence):
        dirs[:] = sorted(d for d in dirs if not (root == evidence and d == "site") and not d.startswith("."))
        for n in sorted(names):
            ext = os.path.splitext(n)[1].lower()
            rel = os.path.relpath(os.path.join(root, n), folder)
            if ext in comp.IMAGE_TYPES:
                images.append(rel)
            elif ext in VIDEO_TYPES:
                videos.append(os.path.relpath(os.path.join(root, n), evidence))
    return images, videos


def _models(folder: str, spec: dict, rnd: int) -> dict[str, dict]:
    board = comp._leaderboard(folder) or {}
    out = {r["label"]: {"model": r["model"], "kind": r["kind"]} for r in comp._roster(spec)}
    for h in board.get("history") or []:
        if comp._int(h.get("round")) == rnd and h.get("label") and h.get("model"):
            out[str(h["label"])] = {"model": str(h["model"]), "kind": str(h.get("kind") or "")}
    return out


def human_round(folder: str, spec: dict, rnd: int) -> dict:
    rdir = _round_dir(folder, rnd)
    al = aliases(folder, rnd)
    verdict = _json(os.path.join(rdir, "human_verdict.json"))
    awaiting = _json(os.path.join(rdir, "awaiting.json"))
    # Waiting while the round has its awaiting.json and no verdict, whatever the status says (after
    # a STOP or a reboot the verdict is still taken, and the runner started again).
    waiting = bool(awaiting) and not verdict
    models = _models(folder, spec, rnd) if verdict else {}
    got = (verdict or {}).get("entries") or {}
    cards = []
    for alias in sorted(al):
        label = al[alias]
        edir = os.path.join(rdir, label)
        evidence = os.path.join(edir, "evidence")
        images, videos = _files(folder, evidence)
        ok = _harness_ok(edir)
        text = comp._text(os.path.join(edir, "submission.md"))
        card = {"alias": alias, "dq": ok is False,
                "dq_reason": ("The harness failed: " + _harness_tail(edir)) if ok is False else None,
                "images": images, "videos": videos,
                "site": os.path.isfile(os.path.join(evidence, "site", "index.html")),
                "writeup": text[:WRITEUP_MAX] + ("…" if len(text) > WRITEUP_MAX else ""),
                "writeup_cut": len(text) > WRITEUP_MAX}
        if verdict:
            v = got.get(label) or {}
            card.update(label=label, model=models.get(label, {}).get("model"), kind=models.get(label, {}).get("kind"),
                        score=comp._num(v.get("score")), note=str(v.get("note") or ""))
        cards.append(card)
    return {"round": rnd, "awaiting": waiting, "since": (awaiting or {}).get("since"),
            "judge": _judge_name(spec), "cards": cards,
            "verdict": {"by": verdict.get("by"), "at": verdict.get("at"),
                        "order": [a for lab in (verdict.get("order") or []) for a, x in al.items() if x == lab]}
            if verdict else None}


def _judge_name(spec: dict) -> str:
    for j in spec.get("judges") or []:
        if isinstance(j, dict) and str(j.get("kind") or "").lower() == "human":
            return str(j.get("name") or "Me")
    return "Me"


@router.get("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/human")
def read_human_round(project_id: str, slug: str, rnd: int, app: Party = Depends(party)):
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not comp.human_judged(spec):
        raise HTTPException(404, "this competition is judged by a model, not by you")
    if not aliases(folder, rnd):
        raise HTTPException(404, "that round is not ready to judge yet")
    return human_round(folder, spec, rnd)


class Score(BaseModel):
    score: float
    note: str = ""


class VerdictIn(BaseModel):
    scores: dict[str, Score]
    order: list[str] = []


@router.post("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/verdict")
def submit_verdict(project_id: str, slug: str, rnd: int, body: VerdictIn, app: Party = Depends(party)):
    """The owner's scores for a round, by alias: written as rounds/<n>/human_verdict.json by label."""
    folder = comp._folder(app, project_id, slug)
    spec = comp._spec(folder)
    if not comp.human_judged(spec):
        raise HTTPException(404, "this competition is judged by a model, not by you")
    if str(spec.get("status")) == "ended":
        raise HTTPException(409, "it was ended: keep going to judge this round")
    rdir = _round_dir(folder, rnd)
    al = aliases(folder, rnd)
    if not al or not os.path.isfile(os.path.join(rdir, "awaiting.json")):
        raise HTTPException(409, "that round is not waiting for your scores")
    path = os.path.join(rdir, "human_verdict.json")
    if os.path.exists(path):
        raise HTTPException(409, "that round is already judged")
    unknown = [a for a in body.scores if a not in al]
    if unknown:
        raise HTTPException(400, f"no entry {', '.join(unknown)} in round {rnd}")
    entries = {}
    for alias, label in al.items():
        s = body.scores.get(alias)
        dq = _harness_ok(os.path.join(rdir, label)) is False
        if s is None:
            if dq:
                continue
            raise HTTPException(400, f"entry {alias} has no score")
        if not 0 <= s.score <= 10 or abs(s.score * 2 - round(s.score * 2)) > 1e-6:
            raise HTTPException(400, "scores run from 0 to 10 in steps of 0.5")
        entries[label] = {"score": float(s.score), "note": s.note.strip()[:NOTE_MAX]}
    order = [al[a] for a in body.order if a in al]
    order += [lab for a, lab in sorted(al.items()) if lab not in order]
    verdict = {"entries": entries, "order": order, "by": _judge_name(spec),
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(verdict, f, indent=1)
    os.replace(tmp, path)
    from . import competition_control as control
    control._event(folder, rnd, "verdict", verdict["by"], f"round {rnd}: {len(entries)} entries scored")
    started = False
    project_path = comp._project_path(app, project_id)
    if not control.runner_pid(project_path, folder, slug):
        try:
            control.start_runner(app, project_id, slug)
            started = True
        except HTTPException:
            pass
    return {"saved": True, "runner_started": started, "round": human_round(folder, comp._spec(folder), rnd)}


# --- Live previews ----------------------------------------------------------------------------

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(key: str, payload: str) -> str:
    return _b64(hmac.new(("preview:" + key).encode(), payload.encode(), hashlib.sha256).digest()[:18])


def make_token(key: str, project_id: str, slug: str, rnd: int, label: str, minutes: int = PREVIEW_MINUTES) -> str:
    payload = _b64(json.dumps([project_id, slug, rnd, label, int(time.time() + minutes * 60)],
                              separators=(",", ":")).encode())
    return f"{payload}.{_sign(key, payload)}"


def read_token(key: str, token: str) -> Optional[tuple[str, str, int, str]]:
    try:
        payload, sig = token.split(".")
        if not hmac.compare_digest(sig, _sign(key, payload)):
            return None
        project_id, slug, rnd, label, exp = json.loads(_unb64(payload))
        if exp < time.time():
            return None
        return str(project_id), str(slug), int(rnd), str(label)
    except (ValueError, TypeError):
        return None


@router.post("/projects/{project_id}/competitions/{slug}/rounds/{rnd}/{alias}/preview")
def preview_link(project_id: str, slug: str, rnd: int, alias: str, app: Party = Depends(party)):
    """A token-free link to an entry's live page (and its recordings), good for PREVIEW_MINUTES."""
    folder = comp._folder(app, project_id, slug)
    label = aliases(folder, rnd).get(alias)
    if not label:
        raise HTTPException(404, "no such entry in that round")
    evidence = os.path.join(_round_dir(folder, rnd), label, "evidence")
    token = make_token(app.config.token, project_id, slug, rnd, label)
    base = f"/previews/{token}/"
    _, videos = _files(folder, evidence)
    return {"url": base + "site/" if os.path.isfile(os.path.join(evidence, "site", "index.html")) else None,
            "videos": [base + v for v in videos], "expires_in": PREVIEW_MINUTES * 60}


@router.get("/previews/{token}/{path:path}")
def serve_preview(token: str, path: str = "", app: Party = Depends(party)):
    hit = read_token(app.config.token, token)
    if not hit:
        raise HTTPException(404, "that link has expired")
    project_id, slug, rnd, label = hit
    folder = os.path.realpath(comp._folder(app, project_id, slug))
    if rnd == REPLAY_ROUND:   # a bracket game's replay: `label` is its folder, bracket/<match>/g<n>
        if not REPLAY_DIR.match(label) or ".." in label.split("/"):
            raise HTTPException(404, "no such file")
        root = os.path.realpath(os.path.join(folder, label))
    else:
        root = os.path.realpath(os.path.join(folder, "rounds", str(rnd), label, "evidence"))
    if "\x00" in path or path.startswith("/") or not root.startswith(folder + os.sep):
        raise HTTPException(404, "no such file")
    full = os.path.realpath(os.path.join(root, path))
    if os.path.isdir(full):
        full = os.path.join(full, "index.html")
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, "no such file")
    ext = os.path.splitext(full)[1].lower()
    kind = VIDEO_TYPES.get(ext) or {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
                                    ".svg": "image/svg+xml", ".json": "application/json"}.get(ext) \
        or mimetypes.guess_type(full)[0] or "application/octet-stream"
    return FileResponse(full, media_type=kind, headers=PREVIEW_HEADERS)


# --- The notification ---------------------------------------------------------------------------

def notify_once(app: Party) -> list[str]:
    """One For you notification per round that waits for the owner's scores."""
    from .loops import loop_notify
    from .projects import all_projects
    if loop_notify._db is None:
        return []
    with app.conn() as conn:
        projects = all_projects(conn, archived=False)
    sent = []
    for p in projects:
        root = comp._root(p["path"])
        try:
            slugs = sorted(os.listdir(root))
        except OSError:
            continue
        for slug in slugs:
            folder = os.path.join(root, slug)
            if not comp.SLUG.match(slug) or not os.path.isdir(folder):
                continue
            spec = comp._spec(folder)
            if str(spec.get("status")) != "awaiting_judge":
                continue
            rnd = comp._int(spec.get("round"))
            aw = _json(os.path.join(_round_dir(folder, rnd), "awaiting.json"))
            if not aw or os.path.exists(os.path.join(_round_dir(folder, rnd), "human_verdict.json")):
                continue
            # Once per round, kept beside the round: Dismiss deletes the row, which must not bring it back.
            marker = os.path.join(_round_dir(folder, rnd), "notified")
            if os.path.exists(marker):
                continue
            loop_id = f"competition:{p['id']}:{slug}:{rnd}"
            n = len(aw.get("entries") or [])
            with closing(loop_notify._db()) as conn:
                conn.execute(
                    "INSERT INTO loop_notifications (loop_id, loop_name, chat_id, kind, ok, title, body, created_at) "
                    "VALUES (?, ?, NULL, 'competition', 1, ?, ?, ?)",
                    (loop_id, str(spec.get("title") or slug), f"Round {rnd} ready to judge: {n} entries",
                     f"{spec.get('title') or slug}: open it to score each entry.", time.time()))
                conn.commit()
            with open(marker, "w", encoding="utf-8") as fh:
                fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
            with loop_notify._new:
                loop_notify._new.notify_all()
            sent.append(loop_id)
    return sent

