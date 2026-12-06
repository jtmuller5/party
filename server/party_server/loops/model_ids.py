"""A loop's model, in Party's model ids (party_server/models.py), as the app picks them.

Loopland had its own names ('claude', 'claude:opus', 'local', 'local:qwen'); `norm`
turns those into Party's ('', 'opus', 'gw:local', 'gw:local:qwen'), so a loop copied over
at the cutover, or a script still sending the old names, keeps working.
"""
from __future__ import annotations

# Gateway doors that are a server on this machine's network rather than a paid plan.
LOCAL_PREFIXES = ("gw:local", "gw:swarm", "gw:role:", "local")


def norm(model: str | None, default: str = "") -> str:
    m = (model or "").strip()
    if m in ("", "claude"):
        return default if model is None else ""
    if m.startswith("claude:"):
        return m.split(":", 1)[1]
    if m == "local" or m.startswith("local:"):
        return "gw:" + m
    return m


def is_local(model: str | None) -> bool:
    """A local server rather than a plan: its turns get the local timeout and window."""
    return norm(model).startswith(LOCAL_PREFIXES)


def is_agy(model: str | None) -> bool:
    return norm(model).startswith(("gemini:", "agy:"))


def is_codex(model: str | None) -> bool:
    return norm(model).startswith("codex:")


class _Short(dict):
    """A model's short name for a prompt: Party's id, or "Claude" for the default."""
    def get(self, key, default=None):
        m = norm(key)
        return m.split(":")[-1].capitalize() if m else "Claude"


SHORT = _Short()


class _Any:
    """Any id passes here; the route checks it against Party's models (`valid`)."""
    def __contains__(self, item) -> bool:
        return isinstance(item, str)


MODELS = _Any()
