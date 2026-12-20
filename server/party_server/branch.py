"""Rewind and fork a chat at one of its messages (2026-12-20: "I don't see a way to rewind
or fork so add those"). The same cut as Gus's `chat_rewind.py`, on this server's own
Claude Code session files.

    POST /chats/{id}/rewind  {message_id}   -> the chat that carries on (this one is archived)
    POST /chats/{id}/fork    {message_id}   -> a new chat beside this one

Both make a NEW chat holding the conversation up to the cut, and a new Claude Code session
that remembers exactly that much: a copy of the session file, cut at the same place, with
a new session id. Nothing is deleted. A rewind archives the old chat, so it can be found
again; a fork leaves it as it is.

WHERE THE CUT IS. At one of your messages: just before it, so it can be edited and sent
again (the app puts it in the box). At a reply: just after it, before your next message.

The session file is a tree of records (each names its `parentUuid`). The copy keeps only
the records on the path from the root to the cut, so a branch made earlier in the Claude
app, or a later turn, does not come along.
"""
from __future__ import annotations

import json
import secrets
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import handoff, models
from .state import Party, party

router = APIRouter()

# A chat's own columns that a copy must not inherit: what is live, what is its own.
FRESH = {"id", "session_id", "busy", "worker_pid", "claude_tmux", "claude_url", "error",
         "error_unseen", "archived", "archived_at", "created_at", "updated_at", "context_tokens",
         "context_window", "claude_opened_at", "claude_mark", "last_model"}


class BranchIn(BaseModel):
    message_id: int


@router.post("/chats/{chat_id}/rewind")
def rewind(chat_id: str, body: BranchIn, app: Party = Depends(party)):
    return branch(app, chat_id, body.message_id, fork=False)


@router.post("/chats/{chat_id}/fork")
def fork(chat_id: str, body: BranchIn, app: Party = Depends(party)):
    return branch(app, chat_id, body.message_id, fork=True)


def _stamp(r: dict) -> float:
    try:
        return datetime.fromisoformat(str(r.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _typed(r: dict) -> Optional[str]:
    """The words of a record that is something typed (not a tool's answer, not meta)."""
    if r.get("type") != "user" or r.get("isSidechain") or r.get("isMeta") or r.get("isCompactSummary"):
        return None
    content = (r.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = "".join(b.get("text") or "" for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content if isinstance(content, str) else None


NOTE = "\n\n[Sent with this message, saved on this machine."


def _same_words(typed: str, words: str) -> bool:
    typed = typed.strip()
    if typed == words:
        return True
    # The words, then the note about the attachments (uploads.prompt_note).
    i = typed.find(NOTE.strip())
    return i >= 0 and typed[:i].strip() == words


def _path_to(records: list[dict], at: int, parent: Optional[str], strict: bool = True) -> list[dict]:
    """The records before [at] on the path from the root to [parent], with the records
    that are not part of the tree (titles, summaries). Not [strict]: a missing parent ends
    the path there (an old session Claude Code trimmed) instead of refusing."""
    by_uuid = {r["uuid"]: r for r in records[:at] if r.get("uuid")}
    chain = set()
    while parent:
        if parent in chain or parent not in by_uuid:
            if not strict:
                break
            raise HTTPException(409, "The saved session is missing the record to cut at.")
        chain.add(parent)
        parent = by_uuid[parent].get("parentUuid")
    return [r for r in records[:at] if r.get("uuid") in chain or not r.get("uuid")]


def cut_session(source: Path, destination: Path, before: Optional[dict]) -> bool:
    """Copy the session at [source] to [destination] up to the cut. [before] is the message
    the copy stops before ({text, later}: its words, and how many of your messages with the
    same words came after it), or None for the whole conversation. False
    when nothing comes before the cut: the new chat starts a fresh session."""
    records = []
    for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            records.append(r)
    if before is None:
        # The whole conversation: the path to its newest record, not abandoned branches.
        leaf = next((r for r in reversed(records) if r.get("uuid") and not r.get("isSidechain")), None)
        kept = _path_to(records, len(records), leaf.get("uuid"), strict=False) if leaf else records
    else:
        # What Party typed is the message's words, then (with attachments) a note saying
        # where they are. The message is found by those exact words, counting from the
        # newest: the cut is the [before.later]-th such record from the end, unless the
        # times say which one it is (a message that failed never reached the session, so
        # counting alone can land on an older one with the same words).
        words = (before["text"] or "").strip()
        same = [i for i, r in enumerate(records)
                if (t := _typed(r)) is not None and _same_words(t, words)]
        at = same[len(same) - 1 - before["later"]] if len(same) > before["later"] else None
        sent = before.get("at")
        if sent and (at is None or 0 < _stamp(records[at]) < sent - 2):
            # Counting landed nowhere, or on a message older than this one: Claude Code
            # writes a message down when its turn begins, at or after Party queued it, and
            # within the hour (a queued message waits for the turn before it).
            # A record from when your next message with these words was sent is that one's.
            until = min(sent + 3600, before.get("next_at") or float("inf"))
            after = [i for i in same if sent - 2 <= _stamp(records[i]) < until - 2]
            at = after[0] if after else None
        if at is None:
            raise HTTPException(409, "This message is not in the chat's Claude Code session"
                                     " (it may have been said in another session).")
        if not records[at].get("uuid"):
            raise HTTPException(409, "The saved session has no places to cut at.")
        kept = _path_to(records, at, records[at].get("parentUuid"))
        if not any(r.get("uuid") for r in kept):
            return False
    if not kept:
        return False
    with destination.open("x", encoding="utf-8") as out:
        for r in kept:
            if "sessionId" in r:
                r["sessionId"] = destination.stem
            out.write(json.dumps(r) + "\n")
    return True


def _fork_title(title: str) -> str:
    base = title[:-len(" (fork)")] if title.endswith(" (fork)") else title
    return f"{base} (fork)" if base else "Fork"


def _copy_uploads(app: Party, conn, attachments: list[dict], chat_id: str, made: list[Path]) -> list[dict]:
    """The new chat's own copies of [attachments]; each folder made goes in [made], so a
    copy that fails later can remove them."""
    from . import uploads
    out = []
    for a in attachments:
        r = conn.execute("SELECT * FROM uploads WHERE id = ?", (a.get("id"),)).fetchone()
        if not r:
            out.append(a)
            continue
        uid = "u_" + secrets.token_hex(6)
        source, dest = uploads.folder(app) / r["id"], uploads.folder(app) / uid
        if source.exists():
            made.append(dest)
            try:
                shutil.copytree(source, dest)
            except OSError as e:
                raise HTTPException(500, f"Could not copy an attachment: {e}")
        conn.execute("INSERT INTO uploads (id, chat_id, name, mime, size, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (uid, chat_id, r["name"], r["mime"], r["size"], r["created_at"]))
        out.append({**a, "id": uid})
    return out


def branch(app: Party, chat_id: str, message_id: int, fork: bool) -> dict:
    from .projects import get_settings

    doing = "fork" if fork else "rewind"
    with app.conn() as conn:
        chat = conn.execute("SELECT source, loop_id, loop_session FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if not chat:
            raise HTTPException(404, "no such chat")
        if chat["source"] != "user" or chat["loop_id"] or chat["loop_session"]:
            raise HTTPException(400, f"Only your own chats can {doing}, not a loop's.")
    # A chat whose Claude app session died comes back first, so the checks below are current.
    handoff.heal(app, chat_id, force=True)
    with app.conn() as conn:
        chat = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if not chat:
            raise HTTPException(404, "no such chat")
        if chat["source"] != "user" or chat["loop_id"] or chat["loop_session"]:
            raise HTTPException(400, f"Only your own chats can {doing}, not a loop's.")
        if chat["claude_tmux"]:
            raise HTTPException(409, f"Bring the chat back from the Claude app before you {doing}.")
        if app.runner.is_busy(chat_id) or conn.execute(
                "SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", (chat_id,)).fetchone():
            raise HTTPException(409, f"Stop the running turn before you {doing}.")
        if chat["session_id"] and (chat["harness"] or "claude") != "claude":
            runs = chat["model"] or get_settings(conn)["chat_model"]
            raise HTTPException(400, f"Only Claude Code chats can {doing} (this one is on {models.harness(runs)}).")
        picked = conn.execute("SELECT * FROM messages WHERE chat_id = ? AND id = ?",
                              (chat_id, message_id)).fetchone()
        if not picked:
            raise HTTPException(404, "no such message in this chat")
        # The first message the copy leaves out: the picked one if it is yours, else your
        # next one after the reply (none: the whole conversation).
        cut = picked if picked["role"] == "user" else conn.execute(
            "SELECT * FROM messages WHERE chat_id = ? AND id > ? AND role = 'user' ORDER BY id LIMIT 1",
            (chat_id, picked["id"])).fetchone()

    session = None
    written = None
    if chat["session_id"]:
        source = handoff.transcript(app, chat["session_id"])
        if source is None:
            raise HTTPException(409, f"The chat's Claude Code session is not on this server, so it cannot {doing}.")
        new_session = str(uuid.uuid4())
        if cut is None:
            before = None
        else:
            with app.conn() as conn:
                again = [m["created_at"] for m in conn.execute(
                    "SELECT text, created_at FROM messages WHERE chat_id = ? AND role = 'user' AND id > ?"
                    " ORDER BY id", (chat_id, cut["id"])) if m["text"].strip() == cut["text"].strip()]
            before = {"text": cut["text"], "later": len(again), "at": cut["created_at"],
                      "next_at": again[0] if again else None}
        written = source.with_name(new_session + ".jsonl")
        try:
            if cut_session(source, written, before):
                session = new_session
        except BaseException:
            written.unlink(missing_ok=True)
            raise

    made: list[Path] = []
    try:
        return _copy_chat(app, chat_id, chat, cut, picked, session, fork, doing, made)
    except BaseException:
        if session and written is not None:
            written.unlink(missing_ok=True)
        for folder in made:
            shutil.rmtree(folder, ignore_errors=True)
        raise


def _copy_chat(app: Party, chat_id: str, chat, cut, picked, session: Optional[str], fork: bool,
               doing: str, made: list[Path]) -> dict:
    from .chats import chat_row

    new_id = "c_" + secrets.token_hex(4)
    now = time.time()
    upto = cut["id"] if cut is not None else 1 << 62
    with app.conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if app.runner.is_busy(chat_id) or conn.execute(
                "SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", (chat_id,)).fetchone():
            conn.rollback()
            raise HTTPException(409, f"A turn started. Stop it before you {doing}.")
        row = dict(conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone())
        copy = {k: v for k, v in row.items() if k not in FRESH}
        copy.update(id=new_id, session_id=session, created_at=now, updated_at=now,
                    title=_fork_title(row["title"]) if fork else row["title"])
        if not session:
            copy["harness"] = ""
            if "session_harness" in copy:
                copy["session_harness"] = None
        cols = list(copy)
        conn.execute(f"INSERT INTO chats ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                     [copy[c] for c in cols])
        last_turn = 0
        kept = conn.execute("SELECT * FROM messages WHERE chat_id = ? AND id < ? ORDER BY id",
                            (chat_id, upto)).fetchall()
        last_yours = max((m["id"] for m in kept if m["role"] == "user"), default=0)
        for m in kept:
            data = dict(m)
            old_id = data.pop("id")
            data.update(chat_id=new_id, pending=0)
            # Questions answered by a message the cut left out are open again.
            if data.get("answers") and old_id > last_yours:
                data["answers"] = ""
            # Its pictures and files are the new chat's own copies: deleting the old chat
            # deletes its uploads.
            if data.get("attachments"):
                data["attachments"] = json.dumps(_copy_uploads(app, conn, json.loads(data["attachments"]), new_id, made))
            last_turn = max(last_turn, data.get("turn") or 0)
            mc = list(data)
            conn.execute(f"INSERT INTO messages ({','.join(mc)}) VALUES ({','.join('?' for _ in mc)})",
                         [data[c] for c in mc])
        # A turn's steps go with it: those of the turns kept, by number.
        steps_sql = "SELECT * FROM steps WHERE chat_id = ?" + (" AND turn <= ?" if cut is not None else "")
        for s in conn.execute(steps_sql + " ORDER BY id", (chat_id, last_turn) if cut is not None else (chat_id,)).fetchall():
            data = dict(s)
            data.pop("id")
            data["chat_id"] = new_id
            sc = list(data)
            conn.execute(f"INSERT INTO steps ({','.join(sc)}) VALUES ({','.join('?' for _ in sc)})",
                         [data[c] for c in sc])
        last = conn.execute("SELECT text FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
                            (new_id,)).fetchone()
        conn.execute("UPDATE chats SET last_text = ? WHERE id = ?", (last["text"][:200] if last else "", new_id))
        if not fork:
            conn.execute("UPDATE chats SET archived = 1, archived_at = ?, updated_at = ? WHERE id = ?",
                         (now, now, chat_id))
        conn.commit()
        new = conn.execute("SELECT * FROM chats WHERE id = ?", (new_id,)).fetchone()
        return {"chat": chat_row(app, new),
                # Your own message, cut before: the app puts it in the box to edit and send.
                "draft": cut["text"] if cut is not None and picked["role"] == "user" else None}
