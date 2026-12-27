"""THE SETUP CONVERSATION for a new competition (2026-12-20, Joe: "a screen that lets me define
the agents and settings and then a second page that just lets me chat and it generates the
title, what to build, and how to judge under the hood").

The app's second page sends the conversation so far, the settings from its first page and the
draft it holds; a model (through the gateway) answers Joe in a line or two and rewrites the
draft: `title`, `build`, `judge_by` and `ready`. The app keeps the draft and sends it to
`POST /projects/{id}/competitions` on Create, exactly as the old form did, so the setup chat
that writes the brief, rubric and harness is unchanged.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import competitions as comp
from .state import Party, party

router = APIRouter()

# Tried in order: a plan model first (it writes the best brief), then the local smart role.
MODELS = ("claude:sonnet", "role:smart")
TIMEOUT = 240
# How long a request waits for a gateway that refuses connections: it is restarting (38 s on 2026-12-27).
RESTART_WAIT = 60
# The create route keeps 500 characters of `judge_by` and 160 of `build` as the card's goal.
JUDGE_MAX = 500
BUILD_MAX = 6000
TITLE_MAX = 80
CONTEXT_FILES = (".party/GOAL.md", ".party/PROJECT.md", "README.md")
CONTEXT_MAX = 9000


class Turn(BaseModel):
    role: str
    text: str


class Draft(BaseModel):
    title: str = ""
    build: str = ""
    judge_by: str = ""
    ready: bool = False


class DraftIn(BaseModel):
    messages: list[Turn]
    draft: Optional[Draft] = None
    settings: dict = Field(default_factory=dict, description="the first page, as the app describes it")


SYSTEM = """You help Joe set up a competition in Party. In a competition, several AI coding agents each build their own entry for the same task in their own git worktree, round after round; a judge scores every entry against a rubric, and a harness turns each entry into evidence (metrics, screenshots, test output). After this conversation, a setup agent with full access to the project turns your draft into the full brief, the weighted rubric and the harness, so the draft must carry everything Joe said.

Your job: understand what Joe wants from a short conversation, and keep a draft of three fields up to date.
- title: a short name for the competition (at most 60 characters, sentence case, no quotes).
- build: what the agents must build, in full: the goal, where in the project it lives, what exists today, what done looks like, constraints, what must not change, and anything Joe named as out of bounds. Plain prose, as detailed as what Joe gave you; never invent facts about the project.
- judge_by: how entries are judged, at most 450 characters: what good looks like, what matters most, what disqualifies.
- ready: true once title, build and judge_by are good enough to start; the setup agent can fill in details itself.

How to talk:
- Reply in one to three short sentences, plainly, no headings or lists. If something important is genuinely missing (what to build, or what "better" means), ask ONE question. Otherwise say what you drafted and that he can create it or keep refining.
- If Joe's first message already says enough, draft straight away and set ready.
- Never ask about the competitors, judge, rounds or timing: those are already set (below).

After your reply, ALWAYS end with the whole draft on its own line, exactly like this:
<draft>{"title": "...", "build": "...", "judge_by": "...", "ready": true}</draft>"""


def _context(project_path: str) -> str:
    parts, left = [], CONTEXT_MAX
    for rel in CONTEXT_FILES:
        try:
            with open(os.path.join(project_path, rel), encoding="utf-8", errors="replace") as f:
                text = f.read(left).strip()
        except OSError:
            continue
        if text:
            parts.append(f"--- {rel} ---\n{text}")
            left -= len(text)
        if left <= 500:
            break
    return "\n\n".join(parts)


def _settings_text(settings: dict) -> str:
    lines = []
    for k, v in settings.items():
        if v in (None, "", [], {}):
            continue
        lines.append(f"- {k}: {', '.join(map(str, v)) if isinstance(v, list) else v}")
    return "\n".join(lines) or "- (not given)"


def build_messages(project_name: str, project_path: str, body: DraftIn) -> list[dict]:
    system = SYSTEM + f"\n\nThe project: {project_name} ({project_path})."
    system += "\n\nSettings Joe already chose on the first page:\n" + _settings_text(body.settings)
    ctx = _context(project_path)
    if ctx:
        system += "\n\nWhat the project's own files say (for context; do not repeat it back):\n" + ctx
    if body.draft and (body.draft.title or body.draft.build or body.draft.judge_by):
        system += "\n\nThe draft so far (rewrite it as the conversation goes on):\n" + json.dumps(body.draft.model_dump())
    msgs = [{"role": "system", "content": system}]
    for t in body.messages:
        role = "assistant" if t.role == "assistant" else "user"
        if t.text.strip():
            msgs.append({"role": role, "content": t.text})
    return msgs


DRAFT_RE = re.compile(r"<draft>\s*(\{.*?\})\s*</draft>", re.S)


def parse_reply(text: str, previous: Optional[Draft]) -> tuple[str, Draft]:
    """The words for Joe, and the draft: the last <draft> block, else the previous draft.
    A block that is not valid JSON keeps the previous draft too."""
    draft = previous or Draft()
    found = DRAFT_RE.findall(text or "")
    reply = DRAFT_RE.sub("", text or "").strip()
    # A block left open (the model ran out of words) is cut from the reply all the same.
    reply = re.sub(r"<draft>.*\Z", "", reply, flags=re.S).strip()
    if found:
        try:
            got = json.loads(found[-1])
            if isinstance(got, dict):
                draft = Draft(
                    title=" ".join(str(got.get("title") or draft.title).split())[:TITLE_MAX],
                    build=str(got.get("build") or draft.build).strip()[:BUILD_MAX],
                    judge_by=str(got.get("judge_by") or draft.judge_by).strip()[:JUDGE_MAX],
                    ready=bool(got.get("ready")),
                )
        except (ValueError, TypeError):
            pass
    draft.ready = draft.ready and bool(draft.title.strip() and draft.build.strip())
    return reply or "Drafted.", draft


def ask(gateway: str, model: str, messages: list[dict], app: str = "party-compete-draft", max_tokens: int = 4000) -> str:
    req = urllib.request.Request(
        gateway.rstrip("/") + "/v1/chat/completions",
        data=json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode(),
        headers={"Content-Type": "application/json", "X-App": app},
        method="POST",
    )
    until = time.monotonic() + RESTART_WAIT
    while True:
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read())
            break
        except urllib.error.URLError as e:
            if not isinstance(e.reason, ConnectionRefusedError):
                raise
            if time.monotonic() >= until:
                # Not for the next model to try: every model is behind the same gateway.
                raise HTTPException(503, "The LLM gateway is not running, so no model can write this. Try again in a minute.") from e
            time.sleep(1)
    return data["choices"][0]["message"]["content"] or ""


@router.post("/projects/{project_id}/competitions/draft")
def draft_competition(project_id: str, body: DraftIn, app: Party = Depends(party)):
    """One turn of the setup conversation: the reply, and the draft rewritten."""
    path = comp._project_path(app, project_id)
    if not any(t.role == "user" and t.text.strip() for t in body.messages):
        raise HTTPException(400, "say what the competition is about")
    gateway = app.config.gateway
    if not gateway:
        raise HTTPException(503, "Party has no LLM gateway set up to draft with")
    with app.conn() as conn:
        r = conn.execute("SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone()
    messages = build_messages((r["name"] if r else "") or os.path.basename(path), path, body)
    errors = []
    for model in MODELS:
        try:
            text = ask(gateway, model, messages)
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError) as e:
            errors.append(f"{model}: {e}")
            continue
        reply, draft = parse_reply(text, body.draft)
        return {"reply": reply, "draft": draft.model_dump(), "model": model}
    raise HTTPException(502, "could not draft it: " + "; ".join(errors))
