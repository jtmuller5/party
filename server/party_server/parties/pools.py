"""Several models for one kind of agent: the user allows them, the coordinator picks one for
each agent it makes, and where it does not say, one is drawn.

`parties.pools` holds only roles with more than one; `parties.models` has the first of each,
which is also what everything that knows of one model per role goes by.
"""
from __future__ import annotations

import json
import random
from typing import Optional

from .. import gateway as gw
from .. import models as party_models


def of(p, role: str) -> list[str]:
    """The models an agent of this role may run on, the first one first."""
    return json.loads(p["pools"]).get(role) or [json.loads(p["models"]).get(role, "")]


def merged(models: dict, pools: dict, new_models: dict, new_pools: dict) -> tuple[dict, dict]:
    """A role given one model has only that one; a pool's first is the role's model."""
    models, pools = {**models, **new_models}, {k: v for k, v in pools.items() if k not in new_models}
    for role, ids in new_pools.items():
        models[role] = ids[0]
        pools[role] = ids
    return models, {k: v for k, v in pools.items() if len(v) > 1}


def draw(pool: list[str], used: list[Optional[str]]) -> str:
    """One of those that fewest agents of the role have."""
    fewest = min(used.count(x) for x in pool)
    return random.choice([x for x in pool if used.count(x) == fewest])


def named(conn, pool: list[str], said: str, gateway: str, usual: str) -> Optional[str]:
    """The model of the pool that the coordinator means, by id or by name."""
    said = said.strip().lower().removeprefix(gw.PREFIX)
    names = {x: ((x or usual).lower().removeprefix(gw.PREFIX), party_models.label(conn, x or usual, gateway).lower()) for x in pool}
    exact = [x for x in pool if said in names[x]]
    part = [x for x in pool if any(said in n for n in names[x])] if said else []
    return exact[0] if exact else part[0] if len(part) == 1 else None


def lines(conn, p, roles, gateway: str, usual: str, off) -> str:
    """For the coordinator: what it can choose from, for the roles where there is a choice."""
    def one(x: str) -> str:
        x = x or usual
        name, plain = party_models.label(conn, x, gateway), x.removeprefix(gw.PREFIX)
        return (f"{name} (`{plain}`)" if plain and plain != name else name or "Claude Code's default") + (", off now" if off(conn, x) else "")
    return "\n".join(f"- {role}: " + "; ".join(one(x) for x in of(p, role)) for role in roles if len(of(p, role)) > 1)
