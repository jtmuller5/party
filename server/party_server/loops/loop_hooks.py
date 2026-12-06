"""A webhook per loop: POST to it and the loop's project gets an inbox item (2026-11-21).

The user asked for "a better way in the app to specify what events trigger a loop that runs
on events", and picked mail rules and a webhook URL. Mail rules already existed
(inbox.py); this is the webhook.

`POST /hooks/{token}` files the request as an inbox item on the loop's project, exactly
like a note: the same row, the same prompt block, the same curl to close it. So it wakes
the project's listening loop (listen.py), the "On events only" loop holding the inbox.
A loop on a schedule just sees the item on its next run.

The token is the only secret, rotated or removed from the app. The server is on the
tailnet only, so callers are the user's own scripts, cron jobs and apps; items are filed
`verified` (they wake the loop), the same trust as a note typed by hand. A public address
for outside services (GitHub, Stripe) is Party's later public API, not this.

Body: a JSON object (its `subject` or `title` or `event` becomes the subject, the whole
object the body) or plain text (first line the subject). An `id` in the JSON, or an
`X-Party-Id` header, makes a retry of the same event one item rather than two.
"""
from __future__ import annotations

import json
import secrets
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request

from . import inbox

router = APIRouter()
_db = None
BASE = ""   # set by loops.setup: this server's address
BODY_CAP = 20000


def configure(db) -> None:
    global _db
    _db = db
    with closing(_db()) as conn:
        try:
            conn.execute("ALTER TABLE loops ADD COLUMN hook_token TEXT")
            conn.commit()
        except Exception:  # noqa: BLE001 -- already there
            pass


def url_for(token: str | None) -> str | None:
    return "%s/hooks/%s" % (BASE, token) if token else None


def _loop(conn, loop_id: str):
    r = conn.execute("SELECT * FROM loops WHERE id = ?", (loop_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such loop")
    return r


def _state(r) -> dict:
    from . import listen
    return {"url": url_for(r["hook_token"]),
            # Whether an item filed here starts this loop at once, or waits for its run.
            "wakes": bool(listen.wakes_on_own(r))}


@router.get("/loops/{loop_id}/hook")
def get_hook(loop_id: str):
    with closing(_db()) as conn:
        return _state(_loop(conn, loop_id))


@router.post("/loops/{loop_id}/hook")
def make_hook(loop_id: str):
    """Make the loop's webhook, or replace its address (the old one stops working)."""
    with closing(_db()) as conn:
        r = _loop(conn, loop_id)
        if not r["project_id"]:
            raise HTTPException(400, "a loop with no project has no inbox to file into")
        conn.execute("UPDATE loops SET hook_token = ? WHERE id = ?",
                     (secrets.token_urlsafe(18), loop_id))
        conn.commit()
        return _state(_loop(conn, loop_id))


@router.delete("/loops/{loop_id}/hook")
def remove_hook(loop_id: str):
    with closing(_db()) as conn:
        _loop(conn, loop_id)
        conn.execute("UPDATE loops SET hook_token = NULL WHERE id = ?", (loop_id,))
        conn.commit()
        return _state(_loop(conn, loop_id))


def _parse(raw: bytes, content_type: str) -> tuple[str, str, str | None]:
    """(subject, body, event id) from whatever was posted."""
    text = raw.decode("utf-8", "replace").strip()
    obj = None
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
    if isinstance(obj, dict):
        subject = next((str(obj[k]) for k in ("subject", "title", "event", "type", "name")
                        if obj.get(k)), "Webhook")
        if isinstance(obj.get("body") or obj.get("text") or obj.get("message"), str):
            body = obj.get("body") or obj.get("text") or obj.get("message")
            rest = {k: v for k, v in obj.items()
                    if k not in ("subject", "title", "body", "text", "message", "id")}
            if rest:
                body += "\n\n" + json.dumps(rest, indent=2, ensure_ascii=False)
        else:
            body = json.dumps(obj, indent=2, ensure_ascii=False)
        eid = str(obj["id"]) if obj.get("id") not in (None, "") else None
        return subject[:200], body[:BODY_CAP], eid
    first, _, rest = text.partition("\n")
    return (first[:200] or "Webhook"), (rest.strip() or text)[:BODY_CAP], None


@router.post("/hooks/{token}")
async def receive(token: str, request: Request):
    raw = await request.body()
    subject, body, eid = _parse(raw, request.headers.get("content-type", ""))
    eid = request.headers.get("x-loopland-id") or eid
    sender = (request.headers.get("x-source")
              or (request.client.host if request.client else "") or "webhook")[:200]
    now = time.time()
    with closing(_db()) as conn:
        r = conn.execute("SELECT * FROM loops WHERE hook_token = ?", (token,)).fetchone()
        if not r or not token:
            raise HTTPException(404, "no such hook")
        fp = "hook:%s:%s" % (r["id"], eid) if eid else "hook:%s" % uuid.uuid4().hex
        old = conn.execute("SELECT id FROM inbox_items WHERE account_id = 'webhook' AND "
                           "fingerprint = ?", (fp,)).fetchone()
        if old:
            # The same event again: one item, not two, and no second wake.
            conn.execute("UPDATE inbox_items SET seen = seen + 1, last_seen = ? "
                         "WHERE id = ?", (now, old["id"]))
            conn.commit()
            return {"ok": True, "item_id": old["id"], "repeat": True}
        iid = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, "
            "  last_seen, verified, loop_id) VALUES (?, 'webhook', ?, ?, ?, ?, ?, ?, ?, "
            "  'open', 1, ?, ?, 1, ?)",
            (iid, fp, sender, "Webhook: %s" % r["name"], subject, body, now,
             r["project_id"], now, now, r["id"]))
        conn.commit()
    # The hook is this loop's, so what it files is too (inbox.loop_id).
    inbox.arrived_for_loop(r["id"])
    return {"ok": True, "item_id": iid, "repeat": False}
