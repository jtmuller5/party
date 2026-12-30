"""The API of parties (docs/api.md, Parties)."""
from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from ..state import Party, party
from . import changes, overviews, pools, questions, roster, store, tools, voices
from .engine import Refused
from .store import USER

router = APIRouter()

GOAL_MAX = 20_000


def _party(conn, party_id: str):
    p = store.get_party(conn, party_id)
    if not p:
        raise HTTPException(404, "no such party")
    return p


def _row(app: Party, party_id: str) -> dict:
    with app.conn() as conn:
        return store.party_row(conn, _party(conn, party_id), app.runner.is_busy)


@router.get("/parties")
def list_parties(project_id: str = "", app: Party = Depends(party)):
    """Those going first, then the rest, newest activity first."""
    with app.conn() as conn:
        rows = conn.execute("SELECT * FROM parties WHERE ? IN ('', project_id)"
                            " ORDER BY status NOT IN ('running', 'stalled'), updated_at DESC", (project_id,)).fetchall()
        return [store.party_row(conn, p, app.runner.is_busy) for p in rows]


@router.get("/parties/defaults")
def defaults(app: Party = Depends(party)):
    with app.conn() as conn:
        return {"models": app.parties.defaults(conn), "max_agents": app.parties.last_max(conn), "crew": app.parties.last_crew(conn),
                "pools": app.parties.last_pools(conn)}


class PartyIn(BaseModel):
    goal: str
    # '' makes a new project, named after the goal.
    project_id: str = ""
    title: str = ""
    # coordinator, engineer, researcher, verifier, checker: a chat's `model` each. What is
    # left out is the last party's.
    models: dict[str, str] = {}
    # Left out, it is what the last party had, as with the models.
    max_agents: Optional[int] = Field(None, ge=1, le=12)
    # The user's own agents that come along, by roster id (roster.py).
    crew: list[str] = Field([], max_length=20)
    # Several models for engineer, researcher or verifier, for the coordinator to choose from (pools.py).
    pools: dict[str, list[str]] = {}


@router.post("/parties")
def create(body: PartyIn, app: Party = Depends(party)):
    from ..new_app import make_project
    goal = body.goal.strip()
    if not goal:
        raise HTTPException(400, "goal: say what the party should achieve")
    if len(goal) > GOAL_MAX:
        raise HTTPException(400, f"goal: at most {GOAL_MAX} characters")
    with app.conn() as conn:
        app.parties.check_pools(conn, body.pools)
        # Before a folder is made for it: what is picked, and what the rest would be.
        app.parties.check_models(conn, body.models)
        app.parties.check_models(conn, pools.merged(app.parties.defaults(conn), app.parties.last_pools(conn), body.models, body.pools)[0])
        roster.picked(conn, body.crew)
        if body.project_id and not conn.execute("SELECT 1 FROM projects WHERE id = ?", (body.project_id,)).fetchone():
            raise HTTPException(404, "no such project")
    project_id = body.project_id or make_project(app, goal)["id"]
    return _row(app, app.parties.create(project_id, goal, body.title.strip(), body.models, body.max_agents, body.crew, body.pools))


@router.get("/parties/{party_id}")
def read(party_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        p = _party(conn, party_id)
        overviews.refresh(app, party_id)
        voices.refresh(app, party_id)
        said = overviews.of(conn, party_id)
        return {"party": store.party_row(conn, p, app.runner.is_busy),
                "agents": [store.member_row(m, app.runner.is_busy) | {"doing": store.doing(conn, m)} for m in store.members(conn, party_id)],
                "updates": store.updates(conn, p),
                "questions": questions.rows(conn, party_id),
                "threads": [th | {"overview": said.get(th["id"], "")} for th in store.thread_rows(conn, party_id)]}


@router.get("/parties/{party_id}/models")
def model_changes(party_id: str, app: Party = Depends(party)):
    """Which model each agent's turns ran on, and every change."""
    with app.conn() as conn:
        _party(conn, party_id)
        return changes.rows(conn, party_id)


class PartyPatch(BaseModel):
    notify: Optional[Literal["steps", "end"]] = None   # what the phone is told: finished steps too, or only the end
    ask: Optional[Literal["remind", "once", "off"]] = None   # and of questions for the user
    pools: Optional[dict[str, list[str]]] = None
    title: Optional[str] = None
    models: Optional[dict[str, str]] = None
    max_agents: Optional[int] = Field(None, ge=1, le=12)


@router.patch("/parties/{party_id}")
def patch(party_id: str, body: PartyPatch, app: Party = Depends(party)):
    _row(app, party_id)
    app.parties.change(party_id, (body.title or "").strip() or None, body.models, body.max_agents, body.notify, body.ask, body.pools)
    return _row(app, party_id)


@router.post("/parties/{party_id}/stop")
def stop(party_id: str, app: Party = Depends(party)):
    if _row(app, party_id)["status"] in ("running", "stalled"):
        app.parties.stop(party_id)
    return _row(app, party_id)


class ResumeIn(BaseModel):
    text: str = ""


@router.post("/parties/{party_id}/resume")
def resume(party_id: str, body: Optional[ResumeIn] = None, app: Party = Depends(party)):
    _row(app, party_id)
    app.parties.resume(party_id, body.text.strip() if body else "")
    return _row(app, party_id)


class CrashIn(BaseModel):
    text: str = Field("", max_length=4000)   # what bothers the user about it


@router.post("/parties/{party_id}/crash")
def crash(party_id: str, body: Optional[CrashIn] = None, app: Party = Depends(party)):
    """Stop everybody, have critics go over the work, then start again with their notes (crash.py)."""
    _row(app, party_id)
    app.parties.crash(party_id, body.text.strip() if body else "")
    return _row(app, party_id)


class FireIn(BaseModel):
    model: Optional[str] = None              # the new one's; None is the same as before
    text: str = Field("", max_length=4000)   # what the user was unhappy with


@router.post("/parties/{party_id}/fire")
def fire(party_id: str, body: Optional[FireIn] = None, app: Party = Depends(party)):
    """A new coordinator in place of this one; the agents work on (fire.py)."""
    _row(app, party_id)
    body = body or FireIn()
    app.parties.fire(party_id, body.model, body.text.strip())
    return _row(app, party_id)


class ExtendIn(BaseModel):
    text: str


@router.post("/parties/{party_id}/extend")
def extend(party_id: str, body: ExtendIn, app: Party = Depends(party)):
    """One more question or theme for a party, whatever state it is in."""
    _row(app, party_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "text: say what to add")
    app.parties.extend(party_id, text, GOAL_MAX)
    return _row(app, party_id)


@router.delete("/parties/{party_id}")
def delete(party_id: str, app: Party = Depends(party)):
    """`kept`: worktrees left on disk because they hold work that was never merged."""
    _row(app, party_id)
    return {"kept": app.parties.delete(party_id)}


class CrewIn(BaseModel):
    agent: str   # its roster id


@router.post("/parties/{party_id}/crew")
def bring(party_id: str, body: CrewIn, app: Party = Depends(party)):
    _row(app, party_id)
    app.parties.bring(party_id, body.agent)
    return _row(app, party_id)


@router.post("/parties/{party_id}/agents/{member_id}/stop")
def stop_agent(party_id: str, member_id: str, app: Party = Depends(party)):
    with app.parties._tx() as tx:
        m = store.get_member(tx.conn, member_id)
        if not m or m["party_id"] != party_id:
            raise HTTPException(404, "no such agent")
        if m["status"] in store.ACTIVE or m["status"] in ("waiting", "stuck"):
            app.parties._stop_member(tx, m)
            app.parties._event(tx, party_id, f"The user stopped {m['name']} ({m['title']}).")
            tx.fill.add(party_id)
    with app.conn() as conn:
        return store.member_row(store.get_member(conn, member_id), app.runner.is_busy)


# --- The forum -------------------------------------------------------------------------

@router.get("/parties/{party_id}/threads/{thread_id}")
def read_thread(party_id: str, thread_id: int, app: Party = Depends(party)):
    with app.conn() as conn:
        _party(conn, party_id)
        t = store.get_thread(conn, party_id, thread_id)
        if not t:
            raise HTTPException(404, "no such thread")
        summary = next(r for r in store.thread_rows(conn, party_id) if r["id"] == thread_id)
        voices.refresh(app, party_id, thread_id)
        said = voices.of(conn, party_id, thread_id)
        return {"thread": {**summary, "body": t["body"], "images": json.loads(t["images"]), "voiced": said.get(thread_id, "")},
                "comments": [store.post_row(c) | {"voiced": said.get(c["id"], "")} for c in store.comments(conn, thread_id)]}


class ThreadIn(BaseModel):
    title: str = ""
    body: str


class CommentIn(BaseModel):
    body: str


@router.post("/parties/{party_id}/threads")
def new_thread(party_id: str, body: ThreadIn, app: Party = Depends(party)):
    text = body.body.strip()
    if not text:
        raise HTTPException(400, "body: it is empty")
    with app.parties._tx() as tx:
        p = _party(tx.conn, party_id)
        thread = app.parties.add_thread(tx, p, USER, "user", "discussion", body.title.strip() or store.one_line(text, 80), text)
        app.parties.heard(tx, party_id)
    return read_thread(party_id, thread, app)


@router.post("/parties/{party_id}/threads/{thread_id}/comments")
def comment(party_id: str, thread_id: int, body: CommentIn, app: Party = Depends(party)):
    try:
        with app.parties._tx() as tx:
            app.parties.add_comment(tx, _party(tx.conn, party_id), USER, "user", thread_id, body.body.strip())
            app.parties.heard(tx, party_id)
    except Refused as e:
        raise HTTPException(404 if "no thread" in str(e) else 400, str(e))
    return read_thread(party_id, thread_id, app)


# --- The agents' own way in --------------------------------------------------------------

@router.post("/party-agent/{tool}")
def agent_tool(tool: str, args: dict, x_party_agent: str = Header(""), app: Party = Depends(party)):
    """A tool call from an agent of a party, known by its key (auth.py leaves this path to us)."""
    try:
        return {"text": tools.run(app.parties, x_party_agent, tool, args)}
    except KeyError:
        raise HTTPException(401, "wrong key")
    except Refused as e:
        raise HTTPException(409, str(e))
