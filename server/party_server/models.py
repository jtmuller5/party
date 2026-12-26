"""The models a chat can run on: Claude Code's own, and any the user adds.

A chat is `claude -p`, and Claude Code talks to whatever speaks the Anthropic Messages API
(`POST <address>/v1/messages`): vLLM, SGLang, LiteLLM, OpenRouter, a gateway. So a model
added here is one of two things:

  - WITH AN ADDRESS: its own server. The turn runs with ANTHROPIC_BASE_URL, the key and
    the served name in its environment (`turn_env`), and nothing reaches the Claude plan.
  - WITHOUT ONE: a name `claude --model` accepts on the plan Claude Code is logged in to.

A chat's `model` (and the `chat_model` setting) is '' for Claude Code's default, a model
id from here (`m_…`), a local model on the server's LLM gateway if it has one (`gw:…`,
gateway.py), or any other string, passed to `claude --model` as it is.

THE KEY IS WRITE-ONLY. It is stored in the server's database and put in the turn's
environment; no route returns it (`has_key` says whether there is one).

A REMOVED MODEL FAILS THE TURN, it does not fall back: a chat set to a local server must
not quietly become a paid turn on the plan.
"""
from __future__ import annotations

import json
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import urllib.error
import urllib.request
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import gateway as gw
from .state import Party, party

router = APIRouter()

PREFIX = "m_"
LABEL_MAX, NAME_MAX, KEY_MAX = 40, 200, 4000
# What every Claude Code has, so the picker is not empty before anything is added.
BUILTIN = [("", "Claude Code default"), ("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku")]
# Claude Code's own variables that point a turn somewhere: a turn on the plan must not
# inherit them from the server's environment, and a custom one sets its own.
ENV_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL",
            "ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
            "CLAUDE_CODE_MAX_CONTEXT_TOKENS", "CLAUDE_CODE_MAX_OUTPUT_TOKENS")


def model_row(r) -> dict:
    return {"id": r["id"], "label": r["label"], "base_url": r["base_url"], "name": r["name"],
            "has_key": bool(r["api_key"]), "context": r["context"], "max_output": r["max_output"],
            "builtin": False}


def list_models(conn, gateway: str = "") -> list[dict]:
    out = [{"id": i, "label": label, "base_url": "", "name": i, "has_key": False,
            "context": None, "max_output": None, "builtin": True} for i, label in BUILTIN]
    return (out + gw.models(gateway)
            + _own(conn.execute("SELECT * FROM models ORDER BY created_at, id").fetchall()))


def _own(rows) -> list[dict]:
    """The models added here, each with why it cannot be used now, if it cannot."""
    if not rows:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        why = list(pool.map(not_served, rows))
    return [model_row(r) | ({"unavailable": w} if w else {}) for r, w in zip(rows, why)]


_served: dict = {}   # (address, name) -> (when, why not)


def not_served(r, timeout: float = 2) -> str:
    """Why a model added here cannot be used now, '' when it can or nobody can tell. Asks its
    server what it serves (`GET /v1/models`), at most once a minute."""
    if not r["base_url"]:
        return ""
    key = (r["base_url"], r["name"])
    hit = _served.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    why = ""
    req = urllib.request.Request(r["base_url"] + "/v1/models", headers={"Authorization": f"Bearer {r['api_key'] or 'none'}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as got:
            ids = [str(m["id"]) for m in json.loads(got.read())["data"]]
        # A server of one model answers for that one whatever it is asked for. With more on its
        # list it may know other names as well.
        if len(ids) == 1 and ids[0] != r["name"]:
            why = f"Its server has {ids[0]} now, not {r['name']}"
    except urllib.error.HTTPError:
        pass   # it is up, and has no such list
    except (OSError, urllib.error.URLError):
        why = "Its server does not answer"
    except (ValueError, KeyError, TypeError):
        pass
    _served[key] = (time.time(), why)
    return why


def off(conn, model: str, gateway: str = "", ask: bool = False) -> str:
    """Why a turn on `model` cannot run now, '' when it can. With `ask` its server is sent a
    small message too, for when a turn on it just failed."""
    if model.startswith(PREFIX):
        r = conn.execute("SELECT * FROM models WHERE id = ?", (model,)).fetchone()
        if not r:
            return "it was removed"
        why, row = not_served(r), dict(r)
    elif model.startswith(gw.PREFIX) or model.startswith(DOOR_PREFIX):
        rows = gw.models(gateway)
        if not rows:
            return "the gateway does not answer"
        found = next((m for m in rows if m["id"] == gw.PREFIX + model.removeprefix(gw.PREFIX)), None)
        if not found:
            return "it is not on the gateway's list any more"
        why, row = found.get("unavailable", ""), {**found, "api_key": ""}
    else:
        return ""
    if not why and ask and row["base_url"]:
        got = probe(row["base_url"], row["name"], row["api_key"])
        why = "" if got["ok"] else got["detail"]
    return why


# An agent's instructions and tools take about 14k tokens before it has read anything, and up to
# 8k are kept for its answer. A party's coordinator on a model of 32k was full after looking
# around, three times over, and never got to its plan (2026-12-25). The app has the same number
# (app/src/api/parties.ts).
AGENT_CONTEXT = 64_000


def too_small(conn, model: str, gateway: str = "") -> str:
    """Why [model] cannot hold the work of an agent, '' when it can or its size is not known."""
    if model.startswith(PREFIX):
        r = conn.execute("SELECT context FROM models WHERE id = ?", (model,)).fetchone()
        size = r["context"] if r else None
    elif not model.startswith((gw.PREFIX, *DOOR_PREFIX)):
        return ""   # the plans' own models are all large
    else:
        plain = gw.PREFIX + model.removeprefix(gw.PREFIX)
        size = next((m.get("context") for m in gw.models(gateway) if m["id"] == plain), None)
    if not size or size >= AGENT_CONTEXT:
        return ""
    return f"{label(conn, model, gateway)} is too small for an agent: it holds {_k(size)} tokens, and an agent needs {_k(AGENT_CONTEXT)}"


def _k(n: int) -> str:
    return f"{n // 1024 if n % 1024 == 0 else round(n / 1000)}k"


def label(conn, model: str, gateway: str = "") -> str:
    """A model as a person knows it."""
    if model.startswith(PREFIX):
        r = conn.execute("SELECT label FROM models WHERE id = ?", (model,)).fetchone()
        return r["label"] if r else "a model that was removed"
    plain = model.removeprefix(gw.PREFIX)
    for m in gw.models(gateway):
        if m["id"] == gw.PREFIX + plain:
            return m["label"]
    return dict(BUILTIN).get(plain.removeprefix("claude:"), plain)


def _row(conn, model_id: str):
    r = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such model")
    return r


def known(conn, model: str) -> bool:
    """False only for an id of ours that no longer exists. A gateway's model is taken on
    trust here and checked when the turn runs."""
    return not model.startswith(PREFIX) or bool(
        conn.execute("SELECT 1 FROM models WHERE id = ?", (model,)).fetchone())


# The gateway's ids (chatkit's useModelList shows its list in every app, 2026-12-05): which
# CLI runs each, and what its --model is. Claude Code itself for `claude*`; for a Codex or
# Gemini plan, a shim that answers `claude -p`'s stream from that CLI (shims/).
SHIMS = Path(__file__).resolve().parent / "shims"
CLI_PREFIX = {"codex:": "codex", "gemini:": "agy", "agy:": "agy"}
DOOR_PREFIX = ("local", "role:", "swarm")


def context_window(model: str) -> int:
    """The window a turn on `model` filled, for a persistent loop's refresh (loops/). The
    plan's models and the gateway's both give 200k unless a custom model says otherwise."""
    return 200_000


def harness(model: str) -> str:
    """The CLI a turn on `model` runs in: claude, codex or agy."""
    return next((cli for p, cli in CLI_PREFIX.items() if (model or "").startswith(p)), "claude")


def cli_for(model: str) -> list[str] | None:
    """The command that stands in for `claude`, or None for Claude Code itself."""
    cli = harness(model)
    if cli == "claude":
        return None
    return [sys.executable, str(SHIMS / ("codex_shim.py" if cli == "codex" else "agy_shim.py"))]


def resolve(conn, model: str, gateway: str = "") -> tuple[str, dict]:
    """What a turn on `model` runs with: (`--model` value or '', extra environment).
    Raises LookupError for a model that was removed."""
    # ALWAYS A NAME (2026-12-05). A resumed session with no --model runs on the model its
    # last turn used: a chat switched from a local model back to Claude asked Anthropic
    # for "local" and failed with model_not_found. "default" is Claude Code's own pick.
    if model == "claude":
        return "default", {}
    if model.startswith("claude:"):
        return model.split(":", 1)[1], {}
    for p in CLI_PREFIX:
        if model.startswith(p):
            return model.split(":", 1)[1], {}
    if model.startswith(DOOR_PREFIX):
        # A local server or a role, by the gateway's own id: through its Anthropic door.
        row = gw.find(gateway, gw.PREFIX + model)
        return row["name"], turn_env({**row, "api_key": ""})
    if model.startswith(gw.PREFIX):
        row = gw.find(gateway, model)
        return row["name"], turn_env({**row, "api_key": ""})
    if not model.startswith(PREFIX):
        return model, {}
    r = conn.execute("SELECT * FROM models WHERE id = ?", (model,)).fetchone()
    if not r:
        raise LookupError("this chat's model was removed: pick another in Settings")
    return r["name"], (turn_env(r) if r["base_url"] else {})


def turn_env(r) -> dict:
    env = {"ANTHROPIC_BASE_URL": r["base_url"],
           # Claude Code refuses to start without a credential, and most local servers
           # take any.
           "ANTHROPIC_AUTH_TOKEN": r["api_key"] or "none",
           "ANTHROPIC_MODEL": r["name"],
           # Titles and summaries go to a "small fast" model, by a name only Anthropic
           # serves. Send those to the same server.
           "ANTHROPIC_SMALL_FAST_MODEL": r["name"],
           "ANTHROPIC_DEFAULT_HAIKU_MODEL": r["name"],
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    # Claiming more than the server accepts is a 400 in the middle of a turn.
    if r["context"]:
        env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] = str(r["context"])
    if r["max_output"]:
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(r["max_output"])
    return env


# --- Validation ----------------------------------------------------------------------

def _label(v: str) -> str:
    v = " ".join((v or "").split())
    if not v:
        raise HTTPException(400, "label: give the model a name")
    return v[:LABEL_MAX]


def _url(v: str) -> str:
    v = (v or "").strip().rstrip("/")
    # Claude Code adds /v1/messages itself.
    for tail in ("/v1/messages", "/v1"):
        if v.endswith(tail):
            v = v[:-len(tail)]
    if v and not v.startswith(("http://", "https://")):
        raise HTTPException(400, "base_url: the address must start with http:// or https://")
    return v


def _name(v: str) -> str:
    v = (v or "").strip()
    if not v or len(v) > NAME_MAX or any(c.isspace() for c in v):
        raise HTTPException(400, "name: the model's name as its server knows it, without spaces")
    return v


def _tokens(key: str, v: Optional[int]) -> Optional[int]:
    if not v:
        return None
    if not 1000 <= v <= 4_000_000:
        raise HTTPException(400, f"{key}: between 1000 and 4000000 tokens, or empty")
    return v


# --- Routes --------------------------------------------------------------------------

@router.get("/models/in-use")
def in_use(id: str, app: Party = Depends(party)):
    """Where a model is still set, as a sentence ('' if nowhere): asked by the gateway
    before it deletes one. A gateway id is `gw:<id>` here."""
    ids = (id, "gw:" + id)
    with app.conn() as conn:
        loops = conn.execute("SELECT COUNT(*) FROM loops WHERE model IN (?, ?)", ids).fetchone()[0]
        chats = conn.execute("SELECT COUNT(*) FROM chats WHERE model IN (?, ?) AND archived = 0",
                             ids).fetchone()[0]
        settings = [r[0] for r in conn.execute("SELECT key FROM settings WHERE value IN (?, ?)", ids)]
    parts = (["%d loop%s" % (loops, "" if loops == 1 else "s")] if loops else []) + \
            (["%d chat%s" % (chats, "" if chats == 1 else "s")] if chats else []) + \
            (["the %s setting" % ", ".join(settings)] if settings else [])
    return {"id": id, "used": " and ".join(parts)}


@router.get("/models")
def read_models(app: Party = Depends(party)):
    """Party's own models, and the gateway's address: the app shows the gateway's list
    itself (chatkit's useModelList), so every app shows the same models."""
    with app.conn() as conn:
        return {"models": list_models(conn, app.config.gateway), "gateway": app.config.gateway or ""}


class ModelIn(BaseModel):
    label: str
    name: str
    base_url: str = ""
    api_key: str = ""
    context: Optional[int] = None
    max_output: Optional[int] = None


@router.post("/models")
def add_model(body: ModelIn, app: Party = Depends(party)):
    model_id = PREFIX + secrets.token_hex(4)
    with app.conn() as conn:
        conn.execute(
            "INSERT INTO models (id, label, base_url, name, api_key, context, max_output, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (model_id, _label(body.label), _url(body.base_url), _name(body.name),
             body.api_key.strip()[:KEY_MAX], _tokens("context", body.context),
             _tokens("max_output", body.max_output), time.time()))
        conn.commit()
        return model_row(_row(conn, model_id))


class ModelPatch(BaseModel):
    label: Optional[str] = None
    name: Optional[str] = None
    base_url: Optional[str] = None
    # Not sent: the key stays. '' removes it.
    api_key: Optional[str] = None
    context: Optional[int] = None
    max_output: Optional[int] = None


@router.patch("/models/{model_id}")
def patch_model(model_id: str, body: ModelPatch, app: Party = Depends(party)):
    sent = body.model_fields_set
    with app.conn() as conn:
        _row(conn, model_id)
        new: dict = {}
        if body.label is not None:
            new["label"] = _label(body.label)
        if body.name is not None:
            new["name"] = _name(body.name)
        if body.base_url is not None:
            new["base_url"] = _url(body.base_url)
        if body.api_key is not None:
            new["api_key"] = body.api_key.strip()[:KEY_MAX]
        for key in ("context", "max_output"):
            if key in sent:
                new[key] = _tokens(key, getattr(body, key))
        if new:
            conn.execute(f"UPDATE models SET {', '.join(k + ' = ?' for k in new)} WHERE id = ?",
                         (*new.values(), model_id))
            conn.commit()
        return model_row(_row(conn, model_id))


@router.delete("/models/{model_id}", status_code=204)
def delete_model(model_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        _row(conn, model_id)
        # The default goes back to Claude Code's own; chats set to it say so on their
        # next turn (see `resolve`).
        conn.execute("DELETE FROM settings WHERE key = 'chat_model' AND value = ?", (model_id,))
        conn.execute("DELETE FROM models WHERE id = ?", (model_id,))
        conn.commit()
    return Response(status_code=204)


class TestIn(BaseModel):
    base_url: str = ""
    name: str = ""
    api_key: str = ""
    # An existing model: fields not given (the key, usually) come from it.
    id: str = ""


def probe(base_url: str, name: str, api_key: str, timeout: float = 20) -> dict:
    """One tiny message to the server, as Claude Code would send it. Never raises."""
    body = json.dumps({"model": name, "max_tokens": 8,
                       "messages": [{"role": "user", "content": "Say ok."}]}).encode()
    req = urllib.request.Request(
        base_url + "/v1/messages", data=body, method="POST",
        headers={"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                 "Authorization": f"Bearer {api_key or 'none'}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(text)
            err = err.get("error", err)
            text = str(err.get("message") or err.get("detail") or text) if isinstance(err, dict) else str(err)
        except ValueError:
            pass
        if e.code == 404 and "model" not in text.lower():
            text = "this server has no /v1/messages (it must speak the Anthropic Messages API)"
        return {"ok": False, "detail": f"{e.code}: {' '.join(text.split())[:300]}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "detail": f"could not reach {base_url}: {getattr(e, 'reason', e)}"}
    if not isinstance(data, dict) or not isinstance(data.get("content"), list):
        return {"ok": False, "detail": "the server answered, but not in the Anthropic Messages format"}
    return {"ok": True, "detail": f"{data.get('model') or name} answered"}


@router.post("/models/test")
def test_model(body: TestIn, app: Party = Depends(party)):
    """Does this server answer a message? `{ok, detail}`, always 200 for a server that
    was asked: a refusal is the answer, not an error."""
    base_url, name, key = body.base_url, body.name, body.api_key
    if body.id:
        with app.conn() as conn:
            r = _row(conn, body.id)
        base_url, name, key = base_url or r["base_url"], name or r["name"], key or r["api_key"]
    base_url, name = _url(base_url), _name(name)
    if not base_url:
        return {"ok": True, "detail": "runs on the plan Claude Code is logged in to"}
    return probe(base_url, name, key.strip())
