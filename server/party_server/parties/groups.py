"""PARTY GROUPS (2026-12-24): named sets of the user's own agents (roster.py), to tick together
when a party starts. A group only helps to pick: a party keeps its agents, not the group."""
from __future__ import annotations

import json
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..state import Party, party
from . import roster, store

NAME_MAX = 40

router = APIRouter()


class GroupIn(BaseModel):
    name: str
    agents: list[str]


class GroupPatch(BaseModel):
    name: Optional[str] = None
    agents: Optional[list[str]] = None


def _row(conn, g) -> dict:
    """Without those who have retired since."""
    here = {r["id"] for r in roster.active(conn)}
    return {"id": g["id"], "name": g["name"], "agents": [a for a in json.loads(g["agents"]) if a in here],
            "created_at": g["created_at"], "updated_at": g["updated_at"]}


def _one(conn, group_id: str):
    g = conn.execute("SELECT * FROM party_groups WHERE id = ?", (group_id,)).fetchone()
    if not g:
        raise HTTPException(404, "no such group")
    return g


def _checked(conn, body, own: str = "") -> dict:
    out = {}
    if body.name is not None:
        name = " ".join(body.name.split())
        if not name or len(name) > NAME_MAX:
            raise HTTPException(400, f"name: 1 to {NAME_MAX} characters")
        if any(g["name"].casefold() == name.casefold() and g["id"] != own for g in conn.execute("SELECT id, name FROM party_groups")):
            raise HTTPException(409, f"You already have a group called {name}.")
        out["name"] = name
    if body.agents is not None:
        out["agents"] = json.dumps([r["id"] for r in roster.picked(conn, body.agents)])
        if out["agents"] == "[]":
            raise HTTPException(400, "agents: pick at least one")
    return out


@router.get("/party-groups")
def list_groups(app: Party = Depends(party)):
    with app.conn() as conn:
        return [_row(conn, g) for g in conn.execute("SELECT * FROM party_groups ORDER BY name COLLATE NOCASE").fetchall()]


@router.post("/party-groups")
def add(body: GroupIn, app: Party = Depends(party)):
    with app.conn() as conn:
        new, group_id, now = _checked(conn, body), store.new_id("pg_"), time.time()
        conn.execute("INSERT INTO party_groups (id, name, agents, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                     (group_id, new["name"], new["agents"], now, now))
        conn.commit()
        return _row(conn, _one(conn, group_id))


@router.patch("/party-groups/{group_id}")
def change(group_id: str, body: GroupPatch, app: Party = Depends(party)):
    with app.conn() as conn:
        _one(conn, group_id)
        new = _checked(conn, body, group_id)
        if new:
            store.update(conn, "party_groups", group_id, **new)
            conn.commit()
        return _row(conn, _one(conn, group_id))


@router.delete("/party-groups/{group_id}", status_code=204)
def remove(group_id: str, app: Party = Depends(party)):
    """The group alone: its agents stay."""
    with app.conn() as conn:
        _one(conn, group_id)
        conn.execute("DELETE FROM party_groups WHERE id = ?", (group_id,))
        conn.commit()
