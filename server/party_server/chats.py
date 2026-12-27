"""Chats. A chat IS a Claude Code session, run in its project's folder:

    claude -p --output-format stream-json --verbose [--resume <session_id>] < prompt

The rules, each learned the hard way in Gus (the app Party was split out of):

- THE PROMPT GOES IN ON STDIN, NEVER AS AN ARGV WORD.
- ONE WORKER PER CHAT. `--resume` on a session that is already running forks the
  conversation, so a message sent during a turn QUEUES and is answered in order.
- THE QUEUE IS ON DISK: a user message is `pending` until its turn ends. After a restart
  `ChatRunner.start` answers whatever is still pending, after stopping any `claude` the
  previous server left running (it would otherwise be a second worker on the chat).
- "RUNNING" IS A LIVE FACT, never a stored string: `busy` is "this process has a worker
  thread for the chat", so it cannot outlive the process that set it.
- STDOUT IS READ DEFENSIVELY (steps.py): notices before and after the stream are ignored.

PERMISSIONS. `claude -p` cannot ask anyone for permission, so the server decides up
front. By default (`skip_permissions = false`) turns run with `--permission-mode
acceptEdits` (`permission_mode` in the config): file edits in the project are allowed,
and a tool that would need approval (most Bash commands) is refused and the model is told
so. `skip_permissions = true` passes `--dangerously-skip-permissions`: anything typed into
a chat then runs on the server as you, unrestricted. Turn it on only for a server bound to
a private address that only you can reach.

QUESTIONS. `-p` has AskUserQuestion switched off, so every turn gets Party's own
`ask_user` tool (ask_mcp.py), allowed up front. It ends the turn rather than waiting; the
questions are kept on the reply (`messages.questions`), the app draws them as a card, and
the answers come back as the next message, recorded on the reply (`answer_to`).
"""
from __future__ import annotations

import collections
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import gateway, handoff, models, uploads, xp
from . import steps as stepmod
from .state import Party, party

if TYPE_CHECKING:
    pass

router = APIRouter()

TITLE_MAX = 60
LAST_TEXT_MAX = 200
TEXT_MAX = 100_000
STEPS_PER_TURN_MAX = 500

ASK_MCP = Path(__file__).with_name("ask_mcp.py")
ASK_PROMPT = ("You are running inside Party, a phone app; the user reads your replies on their "
              "phone. When you need them to choose between options or decide something, call "
              f"the {stepmod.ASK_TOOL} tool instead of asking in prose, then end your turn.")


# --- Rows ----------------------------------------------------------------------------

def chat_row(app: Party, r) -> dict:
    return {"id": r["id"], "project_id": r["project_id"], "title": r["title"],
            "session_id": r["session_id"], "model": r["model"], "effort": r["effort"],
            # Open in the Claude app (handoff.py): Party runs no turn on it meanwhile.
            "claude_open": bool(r["claude_tmux"]), "claude_url": r["claude_url"] or "",
            "error_unseen": bool(r["error_unseen"]),
            "busy": app.runner.is_busy(r["id"]), "archived": bool(r["archived"]),
            "created_at": r["created_at"], "updated_at": r["updated_at"],
            "last_text": r["last_text"], "error": r["error"],
            "loop_id": r["loop_id"], "source": r["source"]}


def message_row(r) -> dict:
    row = {"id": r["id"], "chat_id": r["chat_id"], "role": r["role"], "text": r["text"],
           "pending": bool(r["pending"]), "created_at": r["created_at"],
           "attachments": json.loads(r["attachments"] or "[]"), "kind": r["kind"] or ""}
    # A reply that asked (ask_mcp.py), and once answered, the answers by question.
    if r["questions"]:
        row["questions"] = json.loads(r["questions"])
        if r["answers"]:
            row["answers"] = json.loads(r["answers"])
    return row


def step_row(r) -> dict:
    return {"id": r["id"], "chat_id": r["chat_id"], "turn": r["turn"], "kind": r["kind"],
            "name": r["name"], "summary": r["summary"], "created_at": r["created_at"]}


def list_chats_rows(app: Party, conn, project_id: Optional[str] = None,
                    archived: bool = False) -> list[dict]:
    # A loop's runs, its session and its builder show on the loop (loops/), not here.
    sql, args = ("SELECT * FROM chats WHERE archived = ? AND source = 'user' AND loop_id IS NULL"
                 " AND loop_session = 0", [1 if archived else 0])
    if project_id:
        sql += " AND project_id = ?"
        args.append(project_id)
    return [chat_row(app, r) for r in conn.execute(sql + " ORDER BY updated_at DESC", args)]


def _chat(conn, chat_id: str):
    r = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such chat")
    return r


def _queue(conn, chat_id: str, text: str, attachments: Optional[list[dict]] = None) -> int:
    """Store a user message as pending. The caller commits, then kicks the runner."""
    attachments = attachments or []
    now = time.time()
    turn = conn.execute("SELECT COUNT(*) n FROM messages WHERE chat_id = ? AND role = 'user'",
                        (chat_id,)).fetchone()["n"] + 1
    cur = conn.execute(
        "INSERT INTO messages (chat_id, role, text, pending, turn, created_at, attachments)"
        " VALUES (?, 'user', ?, 1, ?, ?, ?)", (chat_id, text, turn, now, json.dumps(attachments)))
    conn.execute("UPDATE chats SET updated_at = ?, title = CASE WHEN title = '' THEN ? ELSE title END"
                 " WHERE id = ?", (now, stepmod.one_line(text or ", ".join(a["name"] for a in attachments),
                                                        TITLE_MAX), chat_id))
    return cur.lastrowid


def _clean_text(text: str, alone: bool = True) -> str:
    """`alone`: nothing is sent with it, so it cannot be empty."""
    text = (text or "").strip()
    if not text and alone:
        raise HTTPException(400, "text is empty")
    if len(text) > TEXT_MAX:
        raise HTTPException(400, f"text is over {TEXT_MAX} characters")
    return text


def here(chat) -> dict:
    """What tells a turn which Party chat it is, so what it sends the user can link back to it
    (the `message` skill makes `party://chat/<id>` from PARTY_CHAT_ID)."""
    return {"PARTY_CHAT_ID": chat["id"], "PARTY_PROJECT_ID": chat["project_id"]}


def loop_env(chat) -> dict:
    """A loop's run also learns which loop it is (its check scripts read the same)."""
    return {"PARTY_LOOP_ID": chat["loop_id"]} if chat["loop_id"] else {}


def context_used(result) -> int:
    """How full the session is after a turn: what its last call read, cached or not."""
    u = (result or {}).get("usage") or {}
    try:
        return int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) \
            + int(u.get("cache_creation_input_tokens") or 0)
    except (TypeError, ValueError):
        return 0


# --- The runner ----------------------------------------------------------------------

def _alive_claude(pid: int) -> bool:
    """Is `pid` still a claude turn (and not a recycled pid)? Linux checks the command
    line; elsewhere, only that the process exists."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    cmdline = Path(f"/proc/{pid}/cmdline")
    if cmdline.exists():
        try:
            return b"stream-json" in cmdline.read_bytes()
        except OSError:
            return False
    return sys.platform != "linux"


def _kill_group(pid: int) -> None:
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001 -- already gone, or not ours
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass


class ChatRunner:
    def __init__(self, app: Party):
        self.app = app
        self._lock = threading.Lock()
        self._workers: dict[str, threading.Thread] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._turns: dict[str, int] = {}
        self._stopped: set[str] = set()
        self._closing = False

    # Live facts
    def is_busy(self, chat_id: str) -> bool:
        with self._lock:
            return chat_id in self._workers

    def busy_chats(self) -> list[str]:
        with self._lock:
            return list(self._workers)

    def running_turn(self, chat_id: str) -> Optional[int]:
        with self._lock:
            return self._turns.get(chat_id)

    # Lifecycle
    def start(self) -> None:
        """Stop what a previous server left running, then answer what is still queued."""
        with self.app.conn() as conn:
            for r in conn.execute("SELECT id, worker_pid FROM chats WHERE worker_pid IS NOT NULL"):
                if _alive_claude(r["worker_pid"]):
                    _kill_group(r["worker_pid"])
            conn.execute("UPDATE chats SET worker_pid = NULL WHERE worker_pid IS NOT NULL")
            conn.execute("UPDATE chats SET busy = 0 WHERE busy = 1")
            conn.commit()
            queued = [r["chat_id"] for r in conn.execute(
                "SELECT DISTINCT chat_id FROM messages WHERE role = 'user' AND pending = 1")]
        for chat_id in queued:
            self.kick(chat_id)

    def shutdown(self) -> None:
        """Kill running turns. Their messages stay pending and are answered on restart."""
        with self._lock:
            self._closing = True
            procs = list(self._procs.values())
        for p in procs:
            _kill_group(p.pid)

    def kick(self, chat_id: str) -> None:
        """Make sure the chat has its one worker."""
        with self._lock:
            if self._closing or chat_id in self._workers:
                return
            t = threading.Thread(target=self._drain, args=(chat_id,), daemon=True,
                                 name=f"chat-{chat_id}")
            self._workers[chat_id] = t
            t.start()

    def stop(self, chat_id: str) -> bool:
        with self._lock:
            proc = self._procs.get(chat_id)
            if proc is None:
                return False
            self._stopped.add(chat_id)
        _kill_group(proc.pid)
        return True

    def halt(self, chat_id: str, turn: int) -> bool:
        """Stop this very turn for a party's watcher: False when it is not the one running or
        was stopped already, so nothing is started again behind a stop."""
        with self._lock:
            proc = self._procs.get(chat_id)
            if proc is None or self._turns.get(chat_id) != turn or chat_id in self._stopped:
                return False
            self._stopped.add(chat_id)
        _kill_group(proc.pid)
        return True

    def wait_idle(self, chat_id: str, timeout: float = 10) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.is_busy(chat_id):
                return True
            time.sleep(0.02)
        return False

    # The worker
    def _idle(self, chat_id: str) -> None:
        """Nothing left queued: the chat is not busy, and no persistent loop's tick is in
        flight on it (a tick whose message was dropped would read as running for good)."""
        with self.app.conn() as conn:
            conn.execute("UPDATE chats SET busy = 0, tick_run = NULL WHERE id = ?", (chat_id,))
            conn.commit()

    def _next(self, chat_id: str):
        with self.app.conn() as conn:
            return conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1"
                " ORDER BY id LIMIT 1", (chat_id,)).fetchone()

    def _drain(self, chat_id: str) -> None:
        try:
            while True:
                # The emptiness check and leaving happen under the lock, so a message
                # queued meanwhile either is seen here or finds no worker and starts one.
                with self._lock:
                    msg = None if self._closing else self._next(chat_id)
                    if msg is None:
                        self._workers.pop(chat_id, None)
                        self._turns.pop(chat_id, None)
                        if not self._closing:
                            self._idle(chat_id)
                        return
                    self._turns[chat_id] = msg["turn"]
                try:
                    self._turn(chat_id, msg)
                except Exception as e:  # noqa: BLE001 -- never leave a message to loop
                    self._finish(chat_id, msg, error=f"internal error: {e}")
        finally:
            with self._lock:
                if self._workers.get(chat_id) is threading.current_thread():
                    self._workers.pop(chat_id, None)
                    self._turns.pop(chat_id, None)

    def _args(self, chat, model: str, runs: str = "", msg=None) -> list[str]:
        """`runs`: the chat's model id, which picks the CLI (models.cli_for). A loop's run
        (loops/host.py) gets no ask tool, since nobody is there to answer, and only the MCP
        servers its project names; a turn carrying email text runs restricted."""
        from .loops import host as loophost
        cfg = self.app.config
        args = (models.cli_for(runs) or [cfg.claude_bin]) + ["-p", "--output-format", "stream-json", "--verbose"]
        restricted = bool(msg is not None and msg["untrusted"])
        run = loophost.is_run(chat)
        if restricted:
            args += loophost.RESTRICTED_ARGS
        elif cfg.skip_permissions:
            args.append("--dangerously-skip-permissions")
        else:
            args += ["--permission-mode", cfg.permission_mode]
        if model:
            args += ["--model", model]
        if chat["effort"]:
            args += ["--effort", chat["effort"]]
        extra_prompt = loophost.system_prompt(chat)
        resume = True
        if chat["source"] == "party" and not restricted:
            # An agent of a party (parties/): its own tools and prompt, and nobody to ask.
            more, resume = self.app.parties.turn_args(chat, models.harness(runs))
            args += more
        elif restricted:
            extra_prompt = "\n\n".join(p for p in (extra_prompt, loophost.RESTRICTED_NOTE) if p)
        elif run:
            with self.app.conn() as conn:
                args += loophost.mcp_args(conn, chat)
        else:
            mcp = {"mcpServers": {"party": {"type": "stdio", "command": sys.executable, "args": [str(ASK_MCP)]}}}
            args += ["--mcp-config", json.dumps(mcp), "--allowedTools", stepmod.ASK_TOOL]
            extra_prompt = "\n\n".join(p for p in (ASK_PROMPT, extra_prompt) if p)
        if extra_prompt:
            args += ["--append-system-prompt", extra_prompt]
        # A session id only resumes in the CLI that made it: after a switch between Claude,
        # Codex and Gemini the chat starts a new session there (its words stay in Party).
        if resume and chat["session_id"] and (chat["harness"] or "claude") == models.harness(runs):
            args += ["--resume", chat["session_id"]]
        return args

    def _env(self, extra: dict) -> dict:
        """The turn's environment. `extra` holds the model's variables and `here(chat)`."""
        env = dict(os.environ)
        # Where a turn goes is the model's to say, not the server's own environment.
        for k in models.ENV_VARS:
            env.pop(k, None)
        # `claude` often lives in ~/.local/bin, which a service's PATH lacks.
        env["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + env.get("PATH", "")
        # Started from inside a Claude Code session, the child would think it is nested.
        for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT"):
            env.pop(k, None)
        env.update(extra)
        return env

    def _add_step(self, chat_id: str, turn: int, kind: str, name: str, summary: str,
                  tool_id: str = "") -> None:
        with self.app.conn() as conn:
            conn.execute("INSERT INTO steps (chat_id, turn, kind, name, summary, tool_id, created_at)"
                         " VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (chat_id, turn, kind, name, summary, tool_id, time.time()))
            conn.commit()

    def _set_session(self, chat_id: str, session_id: str, cli: str = "claude") -> None:
        with self.app.conn() as conn:
            conn.execute("UPDATE chats SET session_id = ?, harness = ? WHERE id = ? AND"
                         " (session_id IS NULL OR session_id != ? OR harness != ?)",
                         (session_id, cli, chat_id, session_id, cli))
            conn.commit()

    def _turn(self, chat_id: str, msg) -> None:
        from .projects import get_settings
        with self.app.conn() as conn:
            chat = _chat(conn, chat_id)
            proj = conn.execute("SELECT path, name FROM projects WHERE id = ?",
                                (chat["project_id"],)).fetchone()
            if chat["claude_tmux"]:
                # Opened in the Claude app after this was queued: it must not run beside it.
                self._finish(chat_id, msg, error="the chat is open in the Claude app; bring it back to send")
                return
            runs = chat["model"] or get_settings(conn)["chat_model"]
        if chat["source"] == "party":
            runs = self.app.parties.stand_in(chat, runs)
        with self.app.conn() as conn:
            try:
                model, extra = models.resolve(conn, runs, self.app.config.gateway)
            except LookupError as e:
                self._finish(chat_id, msg, error=str(e))
                return
        from .loops import host as loophost
        from .loops import loops as loopmod
        cwd = chat["workdir"] or (proj["path"] if proj else "")
        if not cwd or not os.path.isdir(cwd):
            self._finish(chat_id, msg, error="the project's folder is missing on the server")
            return
        run = loophost.is_run(chat)
        with self.app.conn() as conn:
            note = uploads.prompt_note(self.app, conn, json.loads(msg["attachments"] or "[]"))
            # An unattended run is capped in memory; a chat is someone watching (loops/host.py).
            cap = loophost.memory_max_for(conn, chat["project_id"]) if run or chat["source"] == "party" else None
            conn.execute("UPDATE chats SET busy = 1, last_model = ? WHERE id = ?", (runs or "", chat_id))
            conn.commit()
        party_env = self.app.parties.turn_env(chat) if chat["source"] == "party" else {}
        timeout = loopmod.run_timeout_for(chat["model"]) if run else self.app.config.turn_timeout
        began = time.time()
        command = loophost.capped(self._args(chat, model, runs, msg), cap, chat_id)
        # Before there is a process: this can wait for a party's lock, and `claude` gives up on a
        # message that is not there within 3 s (2026-12-27: 19 turns failed after a restart).
        words = self.app.parties.typed(chat, msg) + note
        if self._closing:
            return   # the server is going down: the message stays queued for the next one
        try:
            proc = subprocess.Popen(
                command, cwd=cwd, env=self._env({**extra, **here(chat), **loop_env(chat), **party_env}),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                start_new_session=True)
        except OSError as e:
            self._finish(chat_id, msg, error=f"could not start {self.app.config.claude_bin!r}: {e}"
                                             " (set PARTY_CLAUDE_BIN)")
            return
        with self._lock:
            self._procs[chat_id] = proc
            closing = self._closing
        if closing:   # it began while `shutdown` was stopping the others
            _kill_group(proc.pid)
        with self.app.conn() as conn:
            conn.execute("UPDATE chats SET worker_pid = ?, error = '' WHERE id = ?",
                         (proc.pid, chat_id))
            conn.commit()
            wanted = conn.execute("SELECT pending FROM messages WHERE id = ?", (msg["id"],)).fetchone()
        if not (wanted and wanted["pending"]):
            # Taken off the queue (its chat deleted, its party stopped) after this worker read
            # it and before there was a process for `stop` to find.
            with self._lock:
                self._stopped.add(chat_id)
            _kill_group(proc.pid)
        peaks: dict = {}
        if cap:
            loophost.watch_peak(proc, chat_id, peaks)

        err_tail: collections.deque = collections.deque(maxlen=20)

        def read_err():
            for line in proc.stderr:
                if line.strip():
                    err_tail.append(line.rstrip())

        reader = threading.Thread(target=read_err, daemon=True)
        reader.start()
        timed_out = threading.Event()

        def on_timeout():
            timed_out.set()
            _kill_group(proc.pid)

        timer = threading.Timer(timeout, on_timeout)
        timer.daemon = True
        timer.start()
        from .parties import monitor as party_monitor
        result = None
        tries = 0
        n_steps = 0
        asked: list[dict] = []
        try:
            try:
                proc.stdin.write(words)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            for line in proc.stdout:
                ev = stepmod.parse_line(line)
                if ev is None:
                    continue  # a notice, not the stream
                etype = ev.get("type")
                tries = party_monitor.retries(ev) or tries
                if chat["source"] == "party":
                    try:
                        self.app.parties.observe_event(chat_id, ev, msg["turn"], msg["kind"])
                    except Exception as e:  # noqa: BLE001 -- watching must not kill a turn
                        print(f"party: watching {chat_id} failed: {e!r}", file=sys.stderr, flush=True)
                sid = ev.get("session_id")
                if isinstance(sid, str) and sid and etype in ("system", "result"):
                    self._set_session(chat_id, sid, models.harness(runs))
                if etype == "result":
                    result = ev
                    continue
                if etype == "assistant":
                    for b in (ev.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == stepmod.ASK_TOOL:
                            asked = stepmod.questions_of(b.get("input")) or asked
                for s in stepmod.steps_of(ev):
                    if n_steps < STEPS_PER_TURN_MAX:
                        self._add_step(chat_id, msg["turn"], s["kind"], s["name"], s["summary"],
                                       s["tool_id"])
                        n_steps += 1
            proc.wait()
        finally:
            timer.cancel()
            reader.join(timeout=2)
            with self._lock:
                self._procs.pop(chat_id, None)
                stopped = chat_id in self._stopped
                self._stopped.discard(chat_id)
        # The turn ran, however it ended: that is work done in the project (xp.py).
        with self.app.conn() as conn:
            xp.award(conn, chat["project_id"], xp.turn_xp(time.time() - began))
            if chat["source"] == "party":
                self.app.parties.earn(conn, chat_id, xp.turn_xp(time.time() - began))
            if peaks.get(chat_id):
                conn.execute("UPDATE chats SET peak_bytes = ?, mem_cap = ? WHERE id = ?",
                             (peaks[chat_id], cap or "", chat_id))
            used = context_used(result)
            if used:
                conn.execute("UPDATE chats SET context_tokens = ?, context_window = ? WHERE id = ?",
                             (used, models.context_window(runs), chat_id))
            conn.commit()

        # Tell the gateway, if there is one, what the turn used. A turn that ran THROUGH
        # the gateway was counted there call by call already.
        base = extra.get("ANTHROPIC_BASE_URL", "")
        if self.app.config.gateway and not base.startswith(self.app.config.gateway):
            gateway.report(self.app.config.gateway, extra.get("ANTHROPIC_MODEL") or model, result,
                           time.time() - began, proj["name"])

        if stopped:
            self._finish(chat_id, msg, error="", step=("error", "Stopped"))
        elif timed_out.is_set():
            self._finish(chat_id, msg, error=f"the turn ran past {int(timeout)} s and was stopped")
        elif result is not None and not result.get("is_error"):
            self._finish(chat_id, msg, reply=str(result.get("result") or ""), questions=asked)
        elif chat["source"] == "party" and party_monitor.failure(result, tries):
            self._finish(chat_id, msg, error=party_monitor.failure(result, tries))
        elif cap and result is None and proc.returncode in (-9, 137, -15, 143):
            self._finish(chat_id, msg, error=loophost.MEMORY_CAP_ERROR % cap
                         + " (it, or something it launched, ran away)")
        elif result is not None:
            text = str(result.get("result") or result.get("subtype") or "claude reported an error")
            self._finish(chat_id, msg, error=stepmod.one_line(text, 500))
        else:
            tail = " | ".join(list(err_tail)[-3:])
            self._finish(chat_id, msg, error=stepmod.one_line(
                f"claude exited with code {proc.returncode} without a reply"
                + (f": {tail}" if tail else ""), 500))

    def _finish(self, chat_id: str, msg, reply: Optional[str] = None, error: str = "",
                step: Optional[tuple[str, str]] = None, questions: Optional[list] = None) -> None:
        """End a turn: the message leaves the queue, whatever happened. A loop's chat then
        tells the engine (loops/host.py: the run's update, its status, the next run)."""
        self._store(chat_id, msg, reply, error, step, questions)
        from .loops import host as loophost
        with self.app.conn() as conn:
            c = conn.execute("SELECT source, loop_id, loop_session, session_id FROM chats"
                             " WHERE id = ?", (chat_id,)).fetchone()
        if c and (loophost.is_run(c) or c["loop_session"]):
            try:
                loophost.after_turn(chat_id, msg, reply, error, c["session_id"])
            except Exception as e:  # noqa: BLE001 -- the turn is stored; say why the rest failed
                print(f"loop after-turn failed for chat {chat_id}: {e}", file=sys.stderr, flush=True)
        elif c and c["source"] == "party":
            try:
                self.app.parties.after_turn(chat_id, msg, reply, error)
            except Exception as e:  # noqa: BLE001 -- as above
                print(f"party after-turn failed for chat {chat_id}: {e!r}", file=sys.stderr, flush=True)

    def _store(self, chat_id: str, msg, reply: Optional[str], error: str,
               step: Optional[tuple[str, str]], questions: Optional[list]) -> None:
        now = time.time()
        if error:
            step = ("error", stepmod.one_line(error))
        if step:
            self._add_step(chat_id, msg["turn"], step[0], "", step[1])
        with self.app.conn() as conn:
            conn.execute("UPDATE messages SET pending = 0 WHERE id = ?", (msg["id"],))
            if reply is not None:
                conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at, questions)"
                             " VALUES (?, 'assistant', ?, 0, ?, ?, ?)",
                             (chat_id, reply, msg["turn"], now, json.dumps(questions) if questions else ""))
                last = reply if reply.strip() or not questions else questions[0]["question"]
                conn.execute("UPDATE chats SET last_text = ? WHERE id = ?",
                             (stepmod.one_line(last, LAST_TEXT_MAX), chat_id))
            elif error and conn.execute("SELECT 1 FROM chats WHERE id = ? AND (source != 'user'"
                                        " OR loop_id IS NOT NULL OR loop_session = 1)",
                                        (chat_id,)).fetchone():
                # A loop's chat keeps a failure as the turn's answer too, flagged: its
                # history reads the runs' failures from here (loops/loops.py).
                conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at, error)"
                             " VALUES (?, 'assistant', ?, 0, ?, ?, 1)", (chat_id, error, msg["turn"], now))
            # A failure is news until the chat is opened (read_chat): the red dot on its
            # project. A turn that went through clears it.
            conn.execute("UPDATE chats SET error = ?, error_unseen = ?, worker_pid = NULL, updated_at = ?"
                         " WHERE id = ?", (error, 1 if error else 0, now, chat_id))
            conn.commit()


# --- Endpoints -----------------------------------------------------------------------

@router.get("/chats")
def list_chats(project_id: str = "", archived: int = 0, app: Party = Depends(party)):
    with app.conn() as conn:
        return list_chats_rows(app, conn, project_id=project_id or None, archived=bool(archived))


EFFORTS = ("", "low", "medium", "high", "xhigh", "max")


def _effort(value: str) -> str:
    value = (value or "").strip().lower()
    if value not in EFFORTS:
        raise HTTPException(400, "effort: one of low, medium, high, xhigh, max, or empty")
    return value


class ChatIn(BaseModel):
    project_id: str
    text: str = ""
    model: str = ""
    # How hard it thinks (`claude --effort`). '' leaves Claude Code's own default.
    effort: str = ""
    # Upload ids (POST /uploads), sent with the first message.
    attachments: list[str] = []


@router.post("/chats")
def create_chat(body: ChatIn, app: Party = Depends(party)):
    text = _clean_text(body.text, alone=False)
    effort = _effort(body.effort)
    chat_id = "c_" + secrets.token_hex(4)
    now = time.time()
    with app.conn() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?", (body.project_id,)).fetchone():
            raise HTTPException(404, "no such project")
        if not models.known(conn, body.model.strip()):
            raise HTTPException(400, "model: no such model")
        conn.execute("INSERT INTO chats (id, project_id, model, effort, created_at, updated_at)"
                     " VALUES (?, ?, ?, ?, ?, ?)",
                     (chat_id, body.project_id, body.model.strip()[:100], effort, now, now))
        sent = uploads.claim(app, conn, chat_id, body.attachments)
        if text or sent:
            _queue(conn, chat_id, text, sent)
        conn.commit()
    if text or sent:
        app.runner.kick(chat_id)
    with app.conn() as conn:
        return chat_row(app, _chat(conn, chat_id))


@router.get("/chats/{chat_id}")
def read_chat(chat_id: str, after: Optional[int] = None, app: Party = Depends(party)):
    handoff.heal(app, chat_id)
    with app.conn() as conn:
        if after is None:
            # Opened: its failure has been seen.
            conn.execute("UPDATE chats SET error_unseen = 0 WHERE id = ? AND error_unseen = 1", (chat_id,))
            conn.commit()
        chat = chat_row(app, _chat(conn, chat_id))
        if after is None:
            messages = conn.execute("SELECT * FROM messages WHERE chat_id = ? ORDER BY id",
                                    (chat_id,)).fetchall()
            steps = conn.execute("SELECT * FROM steps WHERE chat_id = ? ORDER BY id",
                                 (chat_id,)).fetchall()
        else:
            messages = conn.execute("SELECT * FROM messages WHERE chat_id = ? AND id > ?"
                                    " ORDER BY id", (chat_id, after)).fetchall()
            turn = app.runner.running_turn(chat_id)
            steps = [] if turn is None else conn.execute(
                "SELECT * FROM steps WHERE chat_id = ? AND turn = ? ORDER BY id",
                (chat_id, turn)).fetchall()
    return {"chat": chat, "messages": [message_row(m) for m in messages],
            "steps": [step_row(s) for s in steps]}


class MessageIn(BaseModel):
    text: str = ""
    # Upload ids (POST /uploads). With any, the text may be empty.
    attachments: list[str] = []
    # Answering a reply's questions: its id, and the answers by question. Kept on it, so
    # the card shows what was chosen.
    answer_to: Optional[int] = None
    answers: Optional[dict[str, str]] = None


@router.post("/chats/{chat_id}/messages", status_code=202)
def send_message(chat_id: str, body: MessageIn, app: Party = Depends(party)):
    text = _clean_text(body.text, alone=not body.attachments)
    handoff.heal(app, chat_id, force=True)
    with app.conn() as conn:
        _chat(conn, chat_id)
        if handoff.is_open(conn, chat_id):
            # Two writers on one session fork it: the Claude app has this chat now.
            raise HTTPException(409, "This chat is open in the Claude app. Bring it back to Party to send from here.")
        if app.parties.is_former(conn, chat_id):
            raise HTTPException(409, "You fired this coordinator. Write to the new one, from the party's page.")
        if body.answer_to is not None:
            asked = conn.execute("SELECT questions, answers FROM messages WHERE id = ? AND chat_id = ?"
                                 " AND role = 'assistant'", (body.answer_to, chat_id)).fetchone()
            if not asked or not asked["questions"]:
                raise HTTPException(404, "answer_to: no question there")
            if asked["answers"]:
                raise HTTPException(409, "Those questions are already answered.")
            conn.execute("UPDATE messages SET answers = ? WHERE id = ?",
                         (json.dumps({str(k)[:500]: str(v)[:2000] for k, v in (body.answers or {}).items()}),
                          body.answer_to))
        mid = _queue(conn, chat_id, text, uploads.claim(app, conn, chat_id, body.attachments))
        conn.commit()
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
    app.runner.kick(chat_id)
    return message_row(row)


@router.post("/chats/{chat_id}/stop")
def stop_chat(chat_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        _chat(conn, chat_id)
    if app.runner.stop(chat_id):
        # Let the worker record the stop before answering, so the reply is current.
        deadline = time.time() + 5
        while time.time() < deadline and app.runner.running_turn(chat_id) is not None \
                and chat_id in app.runner._procs:
            time.sleep(0.02)
    with app.conn() as conn:
        return chat_row(app, _chat(conn, chat_id))


class ChatPatch(BaseModel):
    title: Optional[str] = None
    archived: Optional[bool] = None
    # From the next turn on. '' follows the chat_model setting.
    model: Optional[str] = None
    effort: Optional[str] = None


@router.patch("/chats/{chat_id}")
def patch_chat(chat_id: str, body: ChatPatch, app: Party = Depends(party)):
    with app.conn() as conn:
        _chat(conn, chat_id)
        if body.title is not None:
            conn.execute("UPDATE chats SET title = ? WHERE id = ?",
                         (stepmod.one_line(body.title, 200), chat_id))
        if body.archived is not None:
            conn.execute("UPDATE chats SET archived = ? WHERE id = ?", (int(body.archived), chat_id))
        if body.effort is not None:
            conn.execute("UPDATE chats SET effort = ? WHERE id = ?", (_effort(body.effort), chat_id))
        if body.model is not None:
            if not models.known(conn, body.model.strip()):
                raise HTTPException(400, "model: no such model")
            conn.execute("UPDATE chats SET model = ? WHERE id = ?", (body.model.strip()[:100], chat_id))
        conn.commit()
        return chat_row(app, _chat(conn, chat_id))


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str, app: Party = Depends(party)):
    with app.conn() as conn:
        _chat(conn, chat_id)
        # Empty the queue first, so the worker has nothing to go on to.
        conn.execute("UPDATE messages SET pending = 0 WHERE chat_id = ?", (chat_id,))
        conn.commit()
    app.runner.stop(chat_id)
    app.runner.wait_idle(chat_id, timeout=5)
    with app.conn() as conn:
        for table in ("steps", "messages"):
            conn.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
        uploads.forget_chat(app, conn, chat_id)
        conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        conn.commit()
    return Response(status_code=204)
