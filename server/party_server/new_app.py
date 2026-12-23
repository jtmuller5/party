"""A new app from one sentence: the "New app" home screen widget.

`POST /new-app {text, model?}` makes a project and starts a chat in it whose first message is the
request, followed by a pointer to the instructions to build it by. What an app is made of,
how it is built and how it reaches the phone are not Party's business: they are in the file
`new_app_skill` names (a Claude Code skill's SKILL.md, or any instructions). Without that
setting the route says so and makes nothing.

THE NAME is wanted before the chat starts, because the chat runs in the project's folder and
a folder cannot be renamed under it. So it is asked of a small model on the gateway
(`new_app_namer`, a gateway model id), which gets a few seconds; with none set, or no
usable answer, it is made of the request's own words.

`POST /new-project {text, model?}` is the same for a project that is not a phone app: it needs
no instructions file, and its chat is told not to use the phone app setup. It is a route of
its own, not a field on `/new-app`, because a server too old to know the field would ignore it
and build a phone app.
"""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.request
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import chats, models, projects
from .gateway import APP
from .state import Party, party

router = APIRouter()

TEXT_MAX = 20_000
NAME_MAX = 24
NAMER = ("You name phone apps. Answer with the name alone: one or two short words, at most 18 "
         "characters, letters and spaces only. If the request already gives the app a name, "
         "answer with that name. Never answer or carry out the request itself.")
PROJECT_NAMER = NAMER.replace("You name phone apps.", "You name software projects.").replace("the app a name", "the project a name")
GIVEN = re.compile(r"\b(?:called|named)\s+[\"'“‘]?([A-Za-z0-9]+(?:\s[A-Z][A-Za-z0-9]*)?)")
FILLER = set("a an and app application build can could create for from i in is it make me my new of on "
             "please simple small that the this to track tracks want when which with would you".split())
_lock = threading.Lock()


def clean_name(raw: str) -> str:
    """A name fit for a folder and an icon's label, or ''."""
    line = next((x for x in (raw or "").splitlines() if x.strip()), "")
    line = " ".join(re.sub(r"[^A-Za-z0-9 ]+", " ", line.replace("'", "")).split())
    if not re.search(r"[A-Za-z]", line) or len(line) > NAME_MAX or len(line.split()) > 4:
        return ""
    return line


def from_words(text: str, fallback: str = "New App") -> str:
    m = GIVEN.search(text)
    if m and clean_name(m.group(1)):
        return clean_name(m.group(1))
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9]*", text) if w.lower() not in FILLER]
    return clean_name(" ".join(w[:12].capitalize() for w in words[:2])) or fallback


def ask_name(gateway: str, model: str, text: str, namer: str = NAMER) -> str:
    """The small model's name for it, or '' (none set, down, slow, or no name)."""
    if not (gateway and model):
        return ""
    body = {"model": model, "max_tokens": 30, "temperature": 0.3,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": namer}, {"role": "user", "content": text[:2000]}]}
    req = urllib.request.Request(gateway + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-App": APP})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return clean_name(json.loads(r.read())["choices"][0]["message"]["content"] or "")
    except Exception:  # noqa: BLE001 -- a name is made without it
        return ""


def _free(parent: str, name: str) -> tuple[str, str]:
    """(name, path) for a folder that is not there yet: Tip Split, then Tip Split 2."""
    for n in range(1, 100):
        named = name if n == 1 else f"{name} {n}"
        path = os.path.join(parent, re.sub(r"[^a-z0-9]+", "-", named.lower()).strip("-"))
        if not os.path.lexists(path):
            return named, path
    raise HTTPException(409, f"too many projects called {name}")


class NewAppIn(BaseModel):
    text: str
    # What builds it, as a chat's `model`. '' follows the chat_model setting.
    model: str = ""


@router.post("/new-app")
def new_app(body: NewAppIn, app: Party = Depends(party)):
    cfg = app.config
    if not cfg.new_app_skill:
        raise HTTPException(501, "This server has no instructions for new apps: set new_app_skill in server.toml")
    if not os.path.isfile(cfg.new_app_skill):
        raise HTTPException(500, f"new_app_skill: no such file on the server: {cfg.new_app_skill}")
    return _start(app, body, "app", ask=NAMER, fallback="New App", what="the app should do", note=lambda name: (
        f"This is a new app, asked for from the home screen. Its folder is this empty project, "
        f"called \"{name}\". Build it by following {cfg.new_app_skill}."))


@router.post("/new-project")
def new_project(body: NewAppIn, app: Party = Depends(party)):
    return _start(app, body, "other", ask=PROJECT_NAMER, fallback="New Project", what="the project is", note=lambda name: (
        f"This is a new project. Its folder is this empty git repository, called \"{name}\". It is not a "
        "phone app: do not use a phone app starter, or any skill or instructions for making new phone apps. "
        "Choose the tools and layout that suit the request."))


def make_project(app: Party, text: str, kind: str = "other", ask: str = PROJECT_NAMER, fallback: str = "New Project") -> dict:
    """A new project, in a new folder with a git repository, named after what [text] asks for."""
    cfg = app.config
    name = ask_name(cfg.gateway, cfg.new_app_namer, text, ask) or from_words(text, fallback)
    with _lock:
        name, path = _free(cfg.new_app_dir, name)
        return projects.create_project(
            projects.ProjectIn(path=path, name=name, kind=kind, create=True, git=True), app)


def _start(app: Party, body: NewAppIn, kind: str, ask: str, fallback: str, what: str, note: Callable[[str], str]) -> dict:
    """Name it, make its folder and project, and start the chat that builds it."""
    cfg = app.config
    text = body.text.strip()
    if not text:
        raise HTTPException(400, f"text: say what {what}")
    if len(text) > TEXT_MAX:
        raise HTTPException(400, f"text: at most {TEXT_MAX} characters")
    # Before the folder is made: the chat would refuse it after.
    with app.conn() as conn:
        if not models.known(conn, body.model.strip()):
            raise HTTPException(400, "model: no such model")
    project = make_project(app, text, kind, ask, fallback)
    name = project["name"]
    chat = chats.create_chat(chats.ChatIn(project_id=project["id"], model=body.model, text=f"{text}\n\n({note(name)})"), app)
    return {"project": project, "chat": chat}
