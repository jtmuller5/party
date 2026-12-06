"""A loop's whole conversation, as one timeline with a break where each session began.

2026-11-20: "a new type of UI that looks like the chat page but it has breaks that
show when new sessions started." A persistent loop's history is spread over its session
chats (one per refresh or reset) and a fresh loop's over one chat per run. This joins
them, oldest first, as SEGMENTS: one per chat, each with what started it and its
messages. The app draws a divider per segment.

  GET /loops/{id}/timeline?before=<created_at>&limit=<segments>

`before` pages backwards: the segments that started before that time. Party's own prompt
for a run or check-in (`messages.tick` or `kind` set) is sent as a preview, since it is
long and the app folds it; `GET /chats/{id}` has the whole text.
"""
from __future__ import annotations

import json
from contextlib import closing

from fastapi import APIRouter

from . import loops

router = APIRouter()

PREVIEW = 400
MAX_SEGMENTS = 30


def _message(m, first_of_run: bool = False) -> dict:
    # A run chat opens with Party's prompt; a session marks each tick and wrap-up.
    gus = first_of_run or m["tick"] is not None or bool(m["kind"])
    content = m["text"] or ""
    out = {"id": m["id"], "role": m["role"], "created_at": m["created_at"],
           "error": bool(m["error"]), "caption": m["caption"],
           "images": json.loads(m["images"]) if m["images"] else
           ([m["image"]] if m["image"] else []),
           "files": json.loads(m["files"]) if m["files"] else [],
           # Party's prompt for a run, a check-in or a wrap-up, not something the user typed.
           "gus_prompt": gus and m["role"] == "user",
           "tick": m["tick"], "kind": m["kind"] or ""}
    if out["gus_prompt"] and len(content) > PREVIEW:
        out["content"] = content[:PREVIEW]
        out["truncated"] = True
    else:
        out["content"] = content
    return out


@router.get("/loops/{loop_id}/timeline")
def timeline(loop_id: str, before: float | None = None, limit: int = 10):
    limit = max(1, min(limit, MAX_SEGMENTS))
    with closing(loops._db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        persistent = (loop["session"] if "session" in loop.keys() else "") == "persistent"
        chats = conn.execute(
            "SELECT * FROM chats WHERE loop_id = ? ORDER BY created_at", (loop_id,)
        ).fetchall()
        # Number the sessions in order; a fresh loop's chats carry their run number.
        sessions = [c for c in chats if c["loop_session"]]
        ordinal = {c["id"]: i + 1 for i, c in enumerate(sessions)}
        picked = [c for c in chats if before is None or c["created_at"] < before]
        more = len(picked) > limit
        picked = picked[-limit:]
        segments = []
        for c in picked:
            msgs = conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (c["id"],)
            ).fetchall()
            is_session = bool(c["loop_session"])
            segments.append({
                "chat_id": c["id"],
                "kind": "session" if is_session else "run",
                "number": ordinal.get(c["id"]) if is_session else c["run_no"],
                "review": bool(c["review"]) if "review" in c.keys() else False,
                "title": c["title"],
                "started_at": c["created_at"],
                "updated_at": c["updated_at"],
                "ended": bool(c["loop_session_ended"]) if is_session else not c["busy"],
                "busy": bool(c["busy"]),
                "archived": c["archived_at"] is not None,
                "model": c["model"],
                "messages": [_message(m, first_of_run=not is_session and i == 0)
                             for i, m in enumerate(msgs)],
            })
    return {"loop_id": loop_id, "persistent": persistent,
            "current_chat_id": loop["session_chat_id"] if persistent else None,
            "more": more, "segments": segments}
