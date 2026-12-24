"""An LLM gateway, if you run one: its local models in the picker, and usage reported to it.

Optional (`gateway` in the config, empty by default). A gateway here is a server that

  - lists models at `GET <gateway>/models` → `{"models": [{id, label, provider, kind,
    context?, max_output?, unavailable?}]}`,
  - speaks the Anthropic Messages API for each local one at
    `<gateway>/anthropic/<app>/<model id>/v1/messages`, and counts those calls itself,
  - takes `POST <gateway>/usage/report` for a turn it did not see.

With one set, every local model on its list is offered beside Claude Code's own (ids
`gw:<its id>`, nothing to add by hand), a turn on one runs through the gateway's door, and
a turn on the plan or on a server added here is reported when it ends, so the gateway's
totals cover Party too. With the gateway down the picker shows Party's own models only,
and a chat set to a gateway model fails its turn and says why: it never becomes a turn
on the plan.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

PREFIX = "gw:"
APP = "party"
# What `claude --model` takes on the plan, as the gateway names them.
PLAN_IDS = {"": "claude", "default": "claude", "opus": "claude:opus", "sonnet": "claude:sonnet", "haiku": "claude:haiku",
            "fable": "claude:fable"}

_cache: dict = {}
_lock = threading.Lock()


def _get(url: str, timeout: float = 4) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


def models(gateway: str) -> list[dict]:
    """The gateway's local models as rows of Party's own list. Cached a minute; with the
    gateway down, none."""
    gateway = (gateway or "").rstrip("/")
    if not gateway:
        return []
    with _lock:
        hit = _cache.get(gateway)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
    try:
        rows = [{"id": PREFIX + m["id"], "label": m.get("label") or m["id"],
                 "base_url": f"{gateway}/anthropic/{APP}/{urllib.parse.quote(m['id'], safe=':')}",
                 "name": m["id"], "has_key": False, "context": m.get("context"),
                 "max_output": m.get("max_output"), "builtin": True, "gateway": True,
                 # Why it cannot be used now: its machine is not serving it.
                 **({"unavailable": m["unavailable"]} if m.get("unavailable") else {})}
                for m in _get(gateway + "/models")["models"] if m.get("kind") == "openai"]
    except Exception:  # noqa: BLE001 -- the gateway is down or is something else
        return []
    with _lock:
        _cache[gateway] = (time.time(), rows)
    return rows


def find(gateway: str, model: str) -> dict:
    """The row for a `gw:` model. Raises LookupError, which fails the turn."""
    if not (gateway or "").strip():
        raise LookupError("this chat's model comes from a gateway, and none is set on the server")
    row = next((m for m in models(gateway) if m["id"] == model), None)
    if row is None:
        raise LookupError("this chat's model is not on the gateway's list (or the gateway is down):"
                          " pick another in Settings")
    return row


def report(gateway: str, model: str, result: dict | None, secs: float, tag: str = "") -> None:
    """Tell the gateway what a turn used, from Claude Code's result. Its own thread; never
    raises. `model` is what the turn ran as: a plan alias, or a served name."""
    usage = (result or {}).get("usage")
    if not (gateway or "").strip() or not isinstance(usage, dict):
        return

    def n(key):
        return int(usage[key]) if isinstance(usage.get(key), (int, float)) else 0

    cached = n("cache_read_input_tokens")
    body = {"app": APP, "model": PLAN_IDS.get(model, model), "tag": tag or None,
            "prompt_tokens": n("input_tokens") + n("cache_creation_input_tokens") + cached,
            "completion_tokens": n("output_tokens"), "cached_tokens": cached, "secs": round(secs, 1),
            "status": "error" if result.get("is_error") else "ok"}

    def send():
        try:
            req = urllib.request.Request(gateway.rstrip("/") + "/usage/report", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).close()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=send, daemon=True).start()
