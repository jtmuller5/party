"""A competition's findings board: what competitors and judges posted, and your likes.

The compete skill's runner and its CLI (`board.py`) write two files in the competition's
folder, and own their shape:

    board.jsonl    one post per line: {"id","ts","round","author","kind","text","status",
                   "note"} and, once a judge rewrote it, "original". kind: finding |
                   dead_end | open_problem (a judge's, author "judge <name>"). status:
                   pending | visible | rewritten | removed. Moderation rewrites the file.
    credits.jsonl  append-only: {"ts","round","post","by","kind","how"}. kind: used (a
                   competitor says it acted on the post), confirmed (a judge found that use
                   in its diff), like (you).

Both are written under an flock on `.board.lock`, which Party takes too. Party appends
only to credits.jsonl: a like, and to take it back an `unlike` line; a post's likes are
those lines folded in order, per person, so the file stays append-only. Your likes are
written under the server's `owner_name`.
"""
from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from . import competitions as comp
from .state import Party, party

router = APIRouter()

KINDS = ("finding", "dead_end", "open_problem")
STATUSES = ("pending", "visible", "rewritten", "removed")
_lock = threading.Lock()


@contextmanager
def _locked(folder: str):
    with _lock:
        with open(os.path.join(folder, ".board.lock"), "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)


def _lines(path: str) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    out.append(o)
    except OSError:
        pass
    return out


def posts(folder: str) -> list[dict]:
    return [p for p in _lines(os.path.join(folder, "board.jsonl")) if p.get("id")]


def credits(folder: str) -> list[dict]:
    return [c for c in _lines(os.path.join(folder, "credits.jsonl")) if c.get("post")]


def likers(cs: list[dict], post_id: str) -> set:
    """Who likes the post now: like and unlike lines folded in order, per person."""
    state: dict[str, bool] = {}
    for c in cs:
        if c.get("post") == post_id and c.get("kind") in ("like", "unlike"):
            state[str(c.get("by", ""))] = c["kind"] == "like"
    return {by for by, on in state.items() if on}


def uses(cs: list[dict], post_id: str) -> list[dict]:
    """Each competitor that used the post, once: how it says it did, and whether a judge
    confirmed it. A use a judge found without a claim is listed too (`claimed: false`)."""
    out: dict[str, dict] = {}
    for c in cs:
        if c.get("post") != post_id or c.get("kind") not in ("used", "confirmed"):
            continue
        by = str(c.get("by", ""))
        u = out.setdefault(by, {"by": by, "how": "", "round": c.get("round"), "ts": c.get("ts"),
                                "claimed": False, "confirmed": False, "confirmed_by": ""})
        if c["kind"] == "used":
            u.update(claimed=True, how=str(c.get("how") or u["how"]), round=c.get("round"), ts=c.get("ts"))
        else:
            u.update(confirmed=True, confirmed_by=str(c.get("how") or ""))
    return list(out.values())


def contribution(ps: list[dict], cs: list[dict], labels: list[str]) -> dict:
    """Confirmed uses of each label's posts by OTHER competitors, all rounds so far (as
    the runner's Board.contribution counts them)."""
    authors = {p["id"]: p.get("author") for p in ps}
    n = {label: 0 for label in labels}
    seen = set()
    for c in cs:
        a = authors.get(c.get("post"))
        key = (c.get("post"), c.get("by"))
        if c.get("kind") == "confirmed" and a in n and c.get("by") != a and key not in seen:
            seen.add(key)
            n[a] += 1
    return n


def _view(p: dict, cs: list[dict], owner: str, models: dict) -> dict:
    who = likers(cs, p["id"])
    us = uses(cs, p["id"])
    author = str(p.get("author") or "")
    out: dict[str, Any] = {
        "id": str(p["id"]), "ts": p.get("ts"), "round": comp._int(p.get("round")), "author": author,
        "author_model": models.get(author, ""), "judge": author.startswith("judge"),
        "kind": p.get("kind") if p.get("kind") in KINDS else "finding",
        "text": str(p.get("text") or ""), "status": p.get("status") if p.get("status") in STATUSES else "pending",
        "note": str(p.get("note") or ""), "original": p.get("original"),
        "likes": len(who), "liked": owner in who,
        "used": sum(1 for u in us if u["claimed"]), "confirmed": sum(1 for u in us if u["confirmed"]),
        "uses": us,
    }
    return out


def _owner(app: Party) -> str:
    return getattr(app.config, "owner_name", "") or "you"


def _board(app: Party, folder: str) -> dict:
    spec = comp._spec(folder)
    roster = comp._roster(spec)
    models = {r["label"]: r["model"] for r in roster}
    ps, cs = posts(folder), credits(folder)
    owner = _owner(app)
    views = [_view(p, cs, owner, models) for p in ps]
    views.sort(key=lambda v: (v["round"], comp._iso_seconds(str(v["ts"] or ""))), reverse=True)
    return {"posts": views, "contribution": contribution(ps, cs, [r["label"] for r in roster]), "owner": owner}


@router.get("/projects/{project_id}/competitions/{slug}/board")
def read_board(project_id: str, slug: str, app: Party = Depends(party)):
    """The posts, newest round first, each with its likes, uses and moderation; and each
    competitor's contribution (confirmed uses of its posts by others)."""
    return _board(app, comp._folder(app, project_id, slug))


def _like(app: Party, project_id: str, slug: str, post_id: str, on: bool) -> dict:
    folder = comp._folder(app, project_id, slug)
    owner = _owner(app)
    with _locked(folder):
        p = next((x for x in posts(folder) if str(x["id"]) == post_id), None)
        if p is None:
            raise HTTPException(404, "no such post")
        cs = credits(folder)
        if (owner in likers(cs, post_id)) != on:
            line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "round": comp._int(comp._spec(folder).get("round")), "post": post_id,
                    "by": owner, "kind": "like" if on else "unlike", "how": ""}
            path = os.path.join(folder, "credits.jsonl")
            lead = ""
            try:
                with open(path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    if f.tell():
                        f.seek(-1, os.SEEK_END)
                        lead = "" if f.read(1) == b"\n" else "\n"
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as f:
                f.write(lead + json.dumps(line, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            cs.append(line)
        who = likers(cs, post_id)
    return {"id": post_id, "liked": owner in who, "likes": len(who)}


@router.post("/projects/{project_id}/competitions/{slug}/board/{post_id}/like")
def like_post(project_id: str, slug: str, post_id: str, app: Party = Depends(party)):
    """Like a post (no-op when you already do)."""
    return _like(app, project_id, slug, post_id, True)


@router.delete("/projects/{project_id}/competitions/{slug}/board/{post_id}/like")
def unlike_post(project_id: str, slug: str, post_id: str, app: Party = Depends(party)):
    """Take your like back: an `unlike` line, the file stays append-only."""
    return _like(app, project_id, slug, post_id, False)
