"""Open a chat in the Claude app, and bring it back.

2026-12-03: "I started a Claude session from the Party app, but I still don't see it
in the Claude mobile app." A Party chat is headless `claude -p` turns, one process a
message, and the Claude app lists only live Remote Control sessions. So a chat can be
handed over (as Loopland's chats can, `loopland/server/core/chat_claude.py`):

    POST /chats/{id}/open-in-claude   resume the chat's own conversation as a live
                                      `claude --resume <id> --remote-control` in tmux, in
                                      the project's folder; answers its claude.ai link
    POST /chats/{id}/close-claude     end that session and copy what was said there into
                                      the chat ("Bring back")

ONE WRITER AT A TIME. Two processes on one session file fork the conversation, so while a
chat is open (`chats.claude_tmux` is set) Party runs no turn on it: a message is refused
with 409, and opening is refused while a turn runs or waits. The claim is one conditional
UPDATE.

WHAT THE RESUME DOES (tested for Loopland, ~/.claude/technology/claude-code.md): the same
session id and the same transcript file, so bringing it back reads that file from where
it was when it opened. `/clear` typed in the Claude app starts a new session whose file
says `derived-from` the old one; the import follows it, and the chat goes on from there.

A CHAT NEVER STAYS LOCKED. When the tmux session is gone (chonky restarted, someone
killed it, the user typed /exit), reading the chat brings it back by itself.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from . import models, xp
from . import steps as stepmod
from .state import Party, party

router = APIRouter()

STARTUP_WAIT = 30.0
STARTUP_POLL = 1.0
CHECK_EVERY = 15.0
URL = re.compile(r"https://claude\.ai/code/session_[A-Za-z0-9_-]+")
NAME = re.compile(r"^party-chat-[a-z0-9]+-\d{6}$")
# What Claude Code writes into a transcript as a "user" line that nobody typed.
NOT_TYPED = ("<command-name>", "<command-message>", "<local-command-", "<bash-input>",
             "<bash-stdout>", "<task-notification>", "[Request interrupted")

_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()
_checked: dict[str, float] = {}


def _lock(chat_id: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(chat_id, threading.Lock())


def _tmux(*args: str, timeout: float = 20) -> tuple[int, str]:
    # PARTY_TMUX_SOCKET keeps the tests' sessions off the user's own tmux server.
    sock = os.environ.get("PARTY_TMUX_SOCKET")
    try:
        p = subprocess.run(["tmux", *(["-L", sock] if sock else []), *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        raise HTTPException(400, "This server's machine has no tmux, and a session for the "
                                 "Claude app needs one. Install tmux there and try again.")
    except subprocess.TimeoutExpired:
        return 124, ""


def alive(name: str) -> bool:
    return bool(NAME.match(name or "")) and _tmux("has-session", "-t", "=" + name)[0] == 0


def _kill(name: str) -> None:
    if not NAME.match(name or ""):
        return
    _tmux("kill-session", "-t", "=" + name)
    for _ in range(20):
        if not alive(name):
            return
        time.sleep(0.25)


# --- The transcript -------------------------------------------------------------------

def claude_dir(app: Party) -> str:
    return app.config.claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def transcript(app: Party, session_id: str) -> Optional[Path]:
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session_id or ""):
        return None
    found = glob.glob(os.path.join(glob.escape(claude_dir(app)), "projects", "*", session_id + ".jsonl"))
    return Path(found[0]) if found else None


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _cleared_into(path: Path, session_id: str, since: float) -> Optional[Path]:
    """The session a `/clear` typed in the Claude app moved to: a newer file in the same
    folder whose `derived-from` names this one via clear."""
    best = None
    for f in path.parent.glob("*.jsonl"):
        try:
            if f == path or f.stat().st_mtime < since:
                continue
            with open(f, encoding="utf-8", errors="replace") as fh:
                head = [next(fh, "") for _ in range(5)]
        except OSError:
            continue
        for line in head:
            if '"derived-from"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if any(s.get("id") == session_id and s.get("via") == "clear" for s in d.get("sessions") or []):
                if best is None or f.stat().st_mtime > best.stat().st_mtime:
                    best = f
    return best


def _when(r: dict) -> float:
    try:
        return datetime.fromisoformat(str(r.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def turns_of(lines: list[str]) -> list[dict]:
    """Transcript lines as turns: what was typed, the model's blocks about it, and its
    reply (the last text it wrote), as a headless turn's `result` is."""
    turns: list[dict] = []
    cur = None
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("isMeta") or r.get("isSidechain") or r.get("isCompactSummary"):
            continue
        content = (r.get("message") or {}).get("content")
        at = _when(r)
        if r.get("type") == "user":
            if isinstance(content, list):
                if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                    continue
                content = "\n".join((b.get("text") or "") if b.get("type") == "text" else "[image]"
                                    for b in content if isinstance(b, dict) and b.get("type") in ("text", "image"))
            text = (content or "").strip() if isinstance(content, str) else ""
            if not text or text.startswith(NOT_TYPED):
                continue
            cur = {"text": text, "at": at, "blocks": [], "reply": "", "reply_at": at}
            turns.append(cur)
        elif r.get("type") == "assistant" and cur is not None and isinstance(content, list):
            cur["blocks"].append(content)
            said = "\n\n".join((b.get("text") or "").strip() for b in content
                               if isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip())
            if said:
                cur["reply"], cur["reply_at"] = said, at
    return turns


# --- Open and bring back --------------------------------------------------------------

def _chat(conn, chat_id: str):
    r = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such chat")
    return r


def _answer(app: Party, chat_id: str, already: bool) -> dict:
    from .chats import chat_row
    with app.conn() as conn:
        c = _chat(conn, chat_id)
        return {"chat": chat_row(app, c), "url": c["claude_url"] or "", "tmux": c["claude_tmux"] or "",
                "attach": f"tmux attach -t {c['claude_tmux']}" if c["claude_tmux"] else "", "already": already}


def _command(app: Party, conn, c, project_name: str) -> str:
    """The live session's command line: the same model, environment and permissions a
    headless turn of this chat gets, plus --remote-control."""
    from .projects import get_settings
    runs = c["model"] or get_settings(conn)["chat_model"]
    if models.harness(runs) != "claude" or (c["harness"] or "claude") != "claude":
        # A Codex or Gemini session is not Claude Code's: the Claude app cannot open it.
        raise HTTPException(400, "Only a chat on Claude or a local model opens in the Claude app; this one runs on another plan's CLI.")
    try:
        model, extra = models.resolve(conn, runs, app.config.gateway)
    except LookupError as e:
        raise HTTPException(409, str(e))
    cfg = app.config
    unset = ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", *models.ENV_VARS]
    from .chats import here
    extra = {**extra, **here(c)}
    env = ["env"] + [f"-u{k}" for k in unset] + [f"{k}={v}" for k, v in extra.items()]
    label = " ".join(((c["title"] or "Party chat") + f" ({project_name})").split())[:70]
    args = [cfg.claude_bin, "--resume", c["session_id"], "--remote-control", label]
    if model:
        args += ["--model", model]
    if c["effort"]:
        args += ["--effort", c["effort"]]
    args += ["--dangerously-skip-permissions"] if cfg.skip_permissions else ["--permission-mode", cfg.permission_mode]
    path = str(Path.home() / ".local" / "bin")
    return f"export PATH={shlex.quote(path)}:\"$PATH\"; " + " ".join(shlex.quote(a) for a in env + args)


def open_in_claude(app: Party, chat_id: str) -> dict:
    with _lock(chat_id):
        heal(app, chat_id, force=True)
        with app.conn() as conn:
            c = _chat(conn, chat_id)
            if c["claude_tmux"]:
                return _answer(app, chat_id, already=True)
            if c["source"] == "party":
                # Its next turn comes from the party, not from the user, and must find it here.
                raise HTTPException(400, "This chat belongs to a party, which runs it. Write to its agent here or in the party's forum.")
            if app.runner.is_busy(chat_id):
                raise HTTPException(409, "A turn is running in this chat. Wait for it to finish, or stop it, then open it in the Claude app.")
            if not c["session_id"]:
                raise HTTPException(409, "This chat has no session yet. Send a message first, then open it in the Claude app.")
            from .projects import get_settings
            if (models.harness(c["model"] or get_settings(conn)["chat_model"]) != "claude"
                    or (c["harness"] or "claude") != "claude"):
                # A Codex or Gemini session is not Claude Code's: the Claude app cannot open it.
                raise HTTPException(400, "Only a chat on Claude or a local model opens in the Claude app; this one runs on another plan's CLI.")
            proj = conn.execute("SELECT path, name FROM projects WHERE id = ?", (c["project_id"],)).fetchone()
            if not proj or not os.path.isdir(proj["path"]):
                raise HTTPException(409, "The project's folder is missing on the server.")
            file = transcript(app, c["session_id"])
            if not file:
                raise HTTPException(409, "This chat's saved session is no longer on the server. Send a message to start a new one.")
            command = _command(app, conn, c, proj["name"])
            name = "party-chat-%s-%s" % (re.sub(r"[^a-z0-9]", "", chat_id.lower())[:12] or "x", time.strftime("%H%M%S"))
            # THE CLAIM: nothing queued, nothing running, not open already.
            cur = conn.execute(
                "UPDATE chats SET claude_tmux = ?, claude_url = '', claude_opened_at = ?, claude_mark = ?"
                " WHERE id = ? AND claude_tmux IS NULL AND session_id = ?"
                " AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.chat_id = chats.id AND m.pending = 1)",
                (name, time.time(), len(_lines(file)), chat_id, c["session_id"]))
            conn.commit()
        if not cur.rowcount or app.runner.is_busy(chat_id):
            _clear(app, chat_id, name)
            raise HTTPException(409, "A turn is running in this chat. Wait for it to finish, or stop it, then open it in the Claude app.")

        code, out = _tmux("new-session", "-d", "-s", name, "-c", proj["path"], command)
        if code != 0:
            _clear(app, chat_id, name)
            raise HTTPException(502, f"Could not start the session: {out.strip()[:300]}")
        url, trusted = "", False
        deadline = time.time() + STARTUP_WAIT
        while time.time() < deadline:
            time.sleep(STARTUP_POLL)
            code, pane = _tmux("capture-pane", "-p", "-t", "=" + name + ":")
            if code != 0:
                break  # claude exited at once, and took the tmux session with it
            found = URL.search(pane)
            if found:
                url = found.group(0)
                break
            if not trusted and "trust" in pane.lower():
                # "Yes, I trust this folder" is the second option. Sent once.
                _tmux("send-keys", "-t", "=" + name + ":", "Down", "Enter")
                trusted = True
        if not alive(name):
            _clear(app, chat_id, name)
            raise HTTPException(502, "Claude Code did not stay open, so the chat is still in Party.")
        with app.conn() as conn:
            conn.execute("UPDATE chats SET claude_url = ? WHERE id = ? AND claude_tmux = ?", (url, chat_id, name))
            conn.commit()
        _checked[chat_id] = time.time()
        return _answer(app, chat_id, already=False)


def _clear(app: Party, chat_id: str, name: str) -> None:
    with app.conn() as conn:
        conn.execute("UPDATE chats SET claude_tmux = NULL, claude_url = NULL, claude_opened_at = NULL,"
                     " claude_mark = NULL WHERE id = ? AND claude_tmux = ?", (chat_id, name))
        conn.commit()


def bring_back(app: Party, chat_id: str, kill: bool = True) -> dict:
    """End the live session (when asked) and take in what was said there. Everything is
    one transaction, guarded on `claude_tmux`, so a second call imports nothing."""
    with app.conn() as conn:
        c = _chat(conn, chat_id)
    name = c["claude_tmux"]
    if not name:
        return {"imported": 0, "already": True}
    if kill:
        _kill(name)
        if alive(name):
            raise HTTPException(502, "Could not end the session, so the chat is still open in the Claude app.")
    lines: list[str] = []
    session = c["session_id"]
    file = transcript(app, session)
    if file:
        lines = _lines(file)[int(c["claude_mark"] or 0):]
        # A /clear moved the conversation on: follow it, and go on from there.
        nxt = _cleared_into(file, session, c["claude_opened_at"] or 0)
        while nxt is not None:
            session = nxt.stem
            lines += _lines(nxt)
            nxt = _cleared_into(nxt, session, c["claude_opened_at"] or 0)
    turns = turns_of(lines)
    imported = 0
    now = time.time()
    with app.conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE chats SET claude_tmux = NULL, claude_url = NULL, claude_opened_at = NULL, claude_mark = NULL,"
            " session_id = ?, updated_at = ? WHERE id = ? AND claude_tmux = ?", (session, now, chat_id, name))
        if not cur.rowcount:
            conn.rollback()
            return {"imported": 0, "already": True}
        clock = conn.execute("SELECT MAX(created_at) t FROM messages WHERE chat_id = ?", (chat_id,)).fetchone()["t"] or 0
        turn_no = conn.execute("SELECT COUNT(*) n FROM messages WHERE chat_id = ? AND role = 'user'",
                               (chat_id,)).fetchone()["n"]

        def tick(at: float) -> float:
            nonlocal clock
            clock = max(clock + 0.001, at or 0)
            return clock

        for t in turns:
            turn_no += 1
            conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at)"
                         " VALUES (?, 'user', ?, 0, ?, ?)", (chat_id, t["text"], turn_no, tick(t["at"])))
            imported += 1
            for blocks in t["blocks"]:
                for s in stepmod.steps_of({"type": "assistant", "message": {"content": blocks}}):
                    conn.execute("INSERT INTO steps (chat_id, turn, kind, name, summary, tool_id, created_at)"
                                 " VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (chat_id, turn_no, s["kind"], s["name"], s["summary"], s["tool_id"], tick(t["at"])))
            if t["reply"]:
                conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at)"
                             " VALUES (?, 'assistant', ?, 0, ?, ?)", (chat_id, t["reply"], turn_no, tick(t["reply_at"])))
                conn.execute("UPDATE chats SET last_text = ? WHERE id = ?", (stepmod.one_line(t["reply"], 200), chat_id))
                imported += 1
            # Work done in the Claude app is work done in the project (xp.py). The hook
            # leaves a chat's session to this.
            xp.award(conn, c["project_id"], xp.turn_xp((t["reply_at"] or t["at"]) - t["at"]))
        conn.commit()
    return {"imported": imported, "already": False, "session_id": session, "session_changed": session != c["session_id"]}


def heal(app: Party, chat_id: str, force: bool = False) -> None:
    """A chat whose live session is gone comes back by itself. Asks tmux at most every
    CHECK_EVERY seconds a chat."""
    with app.conn() as conn:
        r = conn.execute("SELECT claude_tmux FROM chats WHERE id = ?", (chat_id,)).fetchone()
    if not r or not r["claude_tmux"]:
        return
    if not force and time.time() - _checked.get(chat_id, 0) < CHECK_EVERY:
        return
    _checked[chat_id] = time.time()
    if not alive(r["claude_tmux"]):
        bring_back(app, chat_id, kill=False)


def is_open(conn, chat_id: str) -> bool:
    r = conn.execute("SELECT claude_tmux FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return bool(r and r["claude_tmux"])


@router.post("/chats/{chat_id}/open-in-claude")
def open_route(chat_id: str, app: Party = Depends(party)):
    return open_in_claude(app, chat_id)


@router.post("/chats/{chat_id}/close-claude")
def close_route(chat_id: str, app: Party = Depends(party)):
    with _lock(chat_id):
        got = bring_back(app, chat_id, kill=True)
    app.runner.kick(chat_id)
    return {**_answer(app, chat_id, already=got["already"]), "imported": got["imported"]}
