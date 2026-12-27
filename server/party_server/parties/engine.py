"""What happens in a party, and when.

EVERYTHING IS AN ORDINARY PARTY CHAT (chats.py), marked `source = 'party'`: the
coordinator, each agent, each agent's checker. The chat runner runs their turns; this
module says what a turn's end means (`after_turn`) and queues the next one. Nobody waits
inside a turn: an agent that needs something ends its turn and is woken by a message.

    coordinator turn ends   -> what happened meanwhile is delivered, else it sleeps
    agent turn ends         -> its report is posted, its checker reads the work
    checker says OK         -> the coordinator is told, the next queued agent starts
    checker flags           -> the agent gets the flag back, at most ROUNDS times

One lock covers every change of state. A change is made in `_tx`: rows are committed
first, then the chats it queued are kicked and the turns it interrupts are stopped.
Git runs outside the lock: a checkout can take a minute.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Optional, Sequence

from fastapi import HTTPException

from .. import models as party_models
from . import changes, crash, fire, learn, memory, monitor, pictures, pools, prompts, questions, roster, store, waits, workspace
from .store import COORDINATOR, USER

if TYPE_CHECKING:
    from ..state import Party

ROUNDS = 2                 # how often a checker sends one task back before the coordinator decides
DOWN_FOR = 600.0           # a model that failed a turn is left alone this long
CHECK_EVERY = 600.0        # a running turn is looked at this often...
CHECK_STEPS = 10           # ...once this much more has happened in it
TICK = 30.0
NUDGES = 2
AGENTS_MAX = 60            # in one party, ever: a coordinator that keeps making more is lost
STEPS_SHOWN, STEP_CHARS = 120, 300
REPORT_MAX = 6000
# Claude Code's own ways to start agents, wait and ask: a party has its own for each.
NOT_FOR_AGENTS = ["Agent", "Task", "Workflow", "AskUserQuestion", "ScheduleWakeup", "CronCreate"]
NO_EDITS = ["Edit", "Write", "NotebookEdit"]


# How `_done` and `_failed` tell the coordinator of an agent's work.
OUTCOME = re.compile(r'^.+ (finished "|\(.*\) failed: )', re.M)


class Refused(Exception):
    """A tool call that cannot be done; the words are for the agent."""


class _Tx:
    def __init__(self, conn):
        self.conn = conn
        self.kicks: list[str] = []
        self.stops: list[str] = []
        self.fill: set[str] = set()
        self.after: list = []
        self.notified = False


class Engine:
    def __init__(self, app: "Party"):
        self.app = app
        self.lock = threading.RLock()
        self._closing = threading.Event()
        self._down: dict[str, tuple[float, str]] = {}   # models that failed a turn: when, and why (stand_in)
        self.looking_back = threading.Lock()   # one retro at a time (learn.py)
        self.merging = threading.Lock()   # one merge at a time (tools.py)

    # --- the lock and the database ---------------------------------------------------

    @contextmanager
    def _tx(self):
        with self.lock:
            with self.app.conn() as conn:
                tx = _Tx(conn)
                yield tx
                starting = [m for pid in tx.fill for m in self._fill(tx, pid)]
                conn.commit()
            for chat_id in tx.stops:
                self.app.runner.stop(chat_id)
            for chat_id in dict.fromkeys(tx.kicks):
                self.app.runner.kick(chat_id)
        for member_id in starting:
            self._thread(self._start_member, member_id)
        for fn, *args in tx.after:
            self._thread(fn, *args)
        if tx.notified:
            from ..loops import loop_notify
            with loop_notify._new:
                loop_notify._new.notify_all()

    def _thread(self, fn, *args) -> None:
        def run():
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001 -- say it: a silent party looks like a working one
                print(f"party: {fn.__name__}{args} failed: {e!r}", file=sys.stderr, flush=True)
        threading.Thread(target=run, daemon=True, name=f"party-{fn.__name__}").start()

    # --- chats -----------------------------------------------------------------------

    def _new_chat(self, tx, project_id: str, title: str, model: str, workdir: Optional[str]) -> str:
        chat_id, now = store.new_id("c_"), time.time()
        tx.conn.execute("INSERT INTO chats (id, project_id, title, model, source, machine_id, workdir, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, 'party', 'local', ?, ?, ?)",
                        (chat_id, project_id, title, model, workdir, now, now))
        return chat_id

    def _say(self, tx, chat_id: str, text: str, kind: str = store.FROM_PARTY) -> None:
        now = time.time()
        turn = tx.conn.execute("SELECT COUNT(*) FROM messages WHERE chat_id = ? AND role = 'user'", (chat_id,)).fetchone()[0] + 1
        tx.conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at, kind)"
                        " VALUES (?, 'user', ?, 1, ?, ?, ?)", (chat_id, text, turn, now, kind))
        tx.conn.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now, chat_id))
        tx.kicks.append(chat_id)

    @staticmethod
    def _queued(conn, chat_id: str) -> bool:
        """Is a message waiting or being answered in this chat?"""
        return bool(chat_id) and conn.execute("SELECT 1 FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1",
                                              (chat_id,)).fetchone() is not None

    # --- starting and stopping a party -------------------------------------------------

    def default_checker(self) -> str:
        """A checker reads a lot and runs often, so it does not default to the plan's best
        model: the gateway's swarm if there is one, else the plan's small one."""
        from .. import gateway
        ids = [m["id"].removeprefix(gateway.PREFIX) for m in gateway.models(self.app.config.gateway) if not m.get("unavailable")]
        return next((m for m in ("swarm:agents", "swarm") if m in ids), "haiku")

    # --- a model that is off ----------------------------------------------------------

    def _off(self, conn, model: str) -> str:
        at, why = self._down.get(model, (0.0, ""))
        return why if why and time.time() - at < DOWN_FOR else party_models.off(conn, model, self.app.config.gateway)

    def _small(self, conn, model: str) -> str:
        """Why this model has no room for an agent's work, '' when it has."""
        return party_models.too_small(conn, model or self.usual(conn), self.app.config.gateway)

    def _choices(self, conn, chat, runs: str) -> list[str]:
        """What a chat of a party may run on, best first: its own model, those the party allows
        for its role, and what chats use. A session cannot move to another CLI."""
        usual = self.usual(conn)
        p, m, checker = self._whose(conn, chat["id"])
        out = [runs]
        if checker:
            out.append(self.default_checker())
        elif m:
            out += [x or usual for x in pools.of(p, m["role"])]
        out += [] if checker else [usual]
        cli = "claude" if checker else (chat["harness"] or "claude") if chat["session_id"] else ""
        return [x for i, x in enumerate(out) if x not in out[:i] and (not cli or party_models.harness(x) == cli)
                and (x == runs or not self._small(conn, x))]

    def stand_in(self, chat, runs: str) -> str:
        """The model for a turn: `runs`, or while that one is off the next that is on. Its own
        comes back by itself. With none on, `runs`, whose turn then fails and says why."""
        with self.app.conn() as conn:
            choices = self._choices(conn, chat, runs)
            why = self._off(conn, runs)
            use = next((x for x in choices if not (why if x == runs else self._off(conn, x))), runs)
            name = lambda x: party_models.label(conn, x, self.app.config.gateway)   # noqa: E731
            note = f"{name(runs)} is off, so it runs on {name(use)} until that is back." if use != runs else ""
        with self._tx() as tx:
            p, m, checker = self._whose(tx.conn, chat["id"])
            if p:
                changes.record(tx, p, m, checker, chat, runs, use, why, self.app.config.gateway)
            if p and not checker and (m or p)["model_note"] != note:
                store.update(tx.conn, "party_members" if m else "parties", (m or p)["id"], model_note=note)
                if note and m:
                    store.post(tx.conn, p["id"], "Party", "party", "comment", body=f"{note}\n\nWhy: {why}", thread=m["thread_id"])
                elif note:
                    self._notify(tx, p, "The coordinator's model is off", note, ok=False)
        return use

    def _went_away(self, chat_id: str) -> bool:
        """A turn failed: was it its model that went, with another one to go on with?"""
        with self.app.conn() as conn:
            chat = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
            ran = chat["last_model"] if chat else ""
            why = party_models.off(conn, ran or "", self.app.config.gateway, ask=True) if ran else ""
            if not why:
                return False
            # Not tried again for a while, so this ends when there is none left.
            self._down[ran] = (time.time(), why)
            return any(not self._off(conn, x) for x in self._choices(conn, chat, chat["model"] or ran))

    def defaults(self, conn) -> dict:
        """The models of the last party, so they are chosen once."""
        r = conn.execute("SELECT value FROM settings WHERE key = 'party_models'").fetchone()
        saved = json.loads(r["value"]) if r else {}
        out = {k: "" for k in store.MODEL_KEYS} | {"checker": self.default_checker()}
        out.update({k: v for k, v in saved.items() if k in out and party_models.known(conn, v) and not self._small(conn, v)})
        return out

    @staticmethod
    def last_max(conn) -> int:
        """How many worked at once, as it was last set."""
        r = (conn.execute("SELECT value AS n FROM settings WHERE key = 'party_max_agents'").fetchone()
             or conn.execute("SELECT max_agents AS n FROM parties ORDER BY created_at DESC LIMIT 1").fetchone())
        return int(r["n"]) if r else 4

    @staticmethod
    def _keep_max(conn, n: int) -> None:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('party_max_agents', ?)", (str(n),))

    def last_pools(self, conn) -> dict:
        r = conn.execute("SELECT value FROM settings WHERE key = 'party_pools'").fetchone()
        saved = {k: [x for x in v if party_models.known(conn, x) and not self._small(conn, x)] for k, v in (json.loads(r["value"]) if r else {}).items() if k in store.ROLES}
        return {k: v for k, v in saved.items() if len(v) > 1}

    @staticmethod
    def _keep_models(conn, models: dict, allowed: dict) -> None:
        for key, value in (("party_models", models), ("party_pools", allowed)):
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    @staticmethod
    def usual(conn) -> str:
        """What chats run on."""
        from ..projects import get_settings
        return get_settings(conn)["chat_model"]

    @staticmethod
    def last_crew(conn) -> list[str]:
        """Who of the roster came along last time, and is still on it."""
        r = conn.execute("SELECT value FROM settings WHERE key = 'party_crew'").fetchone()
        now = {a["id"] for a in roster.active(conn)}
        return [i for i in (json.loads(r["value"]) if r else []) if i in now]

    def bring(self, party_id: str, roster_id: str) -> None:
        """One more of the user's agents, in a party that is going."""
        with self._tx() as tx:
            r = roster.picked(tx.conn, [roster_id])[0]
            roster.join(tx.conn, party_id, r)
            self._event(tx, party_id, f"The user brought {r['name']} ({r['role']}) into the party.", quiet=True)

    def earn(self, conn, chat_id: str, amount: int) -> None:
        roster.earn(conn, chat_id, amount)

    def assign(self, tx, m, title: str, task: str, thread: int) -> None:
        """A task for an agent that has none, or is done with its last."""
        if crash.clean_head(tx, m):
            task += ("\n\n(The party was stopped and started over, and you begin with a clean head: you do not remember what you did before. "
                     "Your thread and the forum have it.)")
        if m["branch"]:
            task += ("\n\n(You worked in this party before. The project may have moved on: first merge its current branch into yours.)")
        store.update(tx.conn, "party_members", m["id"], title=store.one_line(title), task=task, thread_id=thread, status="queued",
                     rounds=0, check_state="", check_note="", report="", merged_at=None)
        if m["chat_id"]:
            monitor.reset(tx.conn, m["chat_id"])
        tx.fill.add(m["party_id"])

    def check_models(self, conn, given: dict) -> dict:
        out = {}
        for k, v in (given or {}).items():
            if k not in store.MODEL_KEYS:
                raise HTTPException(400, f"models: no such role {k!r} (use {', '.join(store.MODEL_KEYS)})")
            v = str(v or "").strip()[:100]
            if not party_models.known(conn, v):
                raise HTTPException(400, f"models.{k}: no such model")
            if k == "checker" and party_models.harness(v) != "claude":
                raise HTTPException(400, "models.checker: a checker runs in Claude Code, which can be held to reading only. "
                                         "Pick a Claude, local or swarm model.")
            if why := self._small(conn, v):
                raise HTTPException(400, f"models.{k}: {why}. Pick another.")
            out[k] = v
        return out

    def check_pools(self, conn, given: Optional[dict]) -> dict:
        out = {}
        for role, ids in (given or {}).items():
            if role not in store.ROLES:
                raise HTTPException(400, f"pools: no such role {role!r} (use {', '.join(store.ROLES)})")
            ids = list(dict.fromkeys(str(x or "").strip()[:100] for x in ids))
            if not ids:
                raise HTTPException(400, f"pools.{role}: allow at least one model")
            for x in ids:
                if not party_models.known(conn, x):
                    raise HTTPException(400, f"pools.{role}: no such model")
                if why := self._small(conn, x):
                    raise HTTPException(400, f"pools.{role}: {why}. Pick another.")
            out[role] = ids
        return out

    def create(self, project_id: str, goal: str, title: str, models: dict, max_agents: Optional[int] = None, crew: Sequence[str] = (),
               allowed: Optional[dict] = None) -> str:
        party_id, now = store.new_id("pt_"), time.time()
        with self._tx() as tx:
            chosen, allowed = pools.merged(self.defaults(tx.conn), self.last_pools(tx.conn), self.check_models(tx.conn, models),
                                           self.check_pools(tx.conn, allowed))
            # What was not picked is the last party's, or what chats run on: that too has to do.
            self.check_models(tx.conn, chosen)
            max_agents = max_agents or self.last_max(tx.conn)
            self._keep_max(tx.conn, max_agents)
            tx.conn.execute("INSERT INTO parties (id, project_id, title, goal, models, max_agents, pools, ask, agent_key, turn_limit, created_at, updated_at)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (party_id, project_id, store.one_line(title or goal, 80), goal, json.dumps(chosen), max_agents, json.dumps(allowed), questions.last_ask(tx.conn),
                             secrets.token_urlsafe(24), store.TURNS, now, now))
            self._keep_models(tx.conn, chosen, allowed)
            chat = self._new_chat(tx, project_id, f"{COORDINATOR} · {store.one_line(title or goal, 60)}", chosen["coordinator"], None)
            store.update(tx.conn, "parties", party_id, coordinator_chat=chat)
            picked = roster.picked(tx.conn, crew)
            for r in picked:
                roster.join(tx.conn, party_id, r)
            tx.conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('party_crew', ?)", (json.dumps([r["id"] for r in picked]),))
            self._say(tx, chat, "The party starts now. Look around, plan, post the plan in the forum and hand out the first tasks.")
        return party_id

    def stop(self, party_id: str, note: str = "Stopped by you") -> None:
        with self._tx() as tx:
            self._stop(tx, store.get_party(tx.conn, party_id), note)

    def _stop(self, tx, p, note: str) -> None:
        store.update(tx.conn, "parties", p["id"], status="stopped", note=note, ended_at=time.time(), crash="")
        self._silence(tx, p["coordinator_chat"])
        for m in store.members(tx.conn, p["id"]):
            if m["status"] in store.ACTIVE or m["status"] in ("waiting", "stuck"):
                self._stop_member(tx, m)

    def _silence(self, tx, chat_id: str) -> None:
        if chat_id:
            tx.conn.execute("UPDATE messages SET pending = 0 WHERE chat_id = ? AND pending = 1", (chat_id,))
            tx.stops.append(chat_id)

    def _stop_member(self, tx, m) -> None:
        store.update(tx.conn, "party_members", m["id"], status="stopped", **waits.NONE)
        self._silence(tx, m["chat_id"])
        self._silence(tx, m["checker_chat"])

    def _stall(self, tx, p, why: str) -> None:
        """The coordinator cannot go on by itself. Agents at work carry on; their results
        wait for it."""
        store.update(tx.conn, "parties", p["id"], status="stalled", note=why)
        self._notify(tx, p, "Party stuck", why, ok=False)

    def resume(self, party_id: str, words: str = "") -> None:
        with self._tx() as tx:
            if store.get_party(tx.conn, party_id)["status"] == "running":
                raise HTTPException(409, "This party is already running.")
            self._resume(tx, party_id, words)

    def extend(self, party_id: str, words: str, goal_max: int) -> None:
        """One more question or theme. It becomes part of the goal, which every agent and
        checker is given anew each turn, and a party that had ended goes on with it."""
        with self._tx() as tx:
            p = store.get_party(tx.conn, party_id)
            goal = f"{p['goal']}\n\nAdded later:\n{words}"
            if len(goal) > goal_max:
                raise HTTPException(400, f"With this the goal would be over {goal_max} characters. Throw a new party for it.")
            # More to do needs more turns, also while it runs.
            store.update(tx.conn, "parties", party_id, goal=goal, turn_limit=max(p["turn_limit"], p["turns"]) + store.MORE_TURNS)
            text = ("The user added this to the goal; the goal you are given has it now:\n\n" + words +
                    "\n\nPlan it in beside what is under way, post the new plan, and hand out the work. Everything asked before still counts.")
            if p["status"] == "running":
                self._event(tx, party_id, text)
            else:
                self._resume(tx, party_id, text)

    def crash(self, party_id: str, words: str = "") -> None:
        with self._tx() as tx:
            p = store.get_party(tx.conn, party_id)
            if not any(m["title"] and not m["critic"] for m in store.members(tx.conn, party_id)):
                raise HTTPException(409, "Nobody has done anything in this party yet.")
            crash.begin(self, tx, p, words)

    is_former = staticmethod(fire.is_former)   # before the method of the module's name

    def fire(self, party_id: str, model: Optional[str] = None, words: str = "") -> None:
        with self._tx() as tx:
            fire.fire(self, tx, store.get_party(tx.conn, party_id), model, words)

    def heard(self, tx, party_id: str) -> None:
        """What the user writes gets an answer: a party that finished or got stuck goes on.
        One they stopped stays stopped until they start it again."""
        if store.get_party(tx.conn, party_id)["status"] in ("done", "stalled"):
            events = tx.conn.execute("SELECT quiet FROM party_events WHERE party_id = ?", (party_id,)).fetchall()
            # Another agent is answering: the coordinator hears of it when that agent is done.
            self._resume(tx, party_id, quiet=bool(events) and all(e["quiet"] for e in events))

    @staticmethod
    def spoken_to(conn, chat_id: str) -> bool:
        """Is this chat answering, or about to answer, something the user typed in it?"""
        return conn.execute("SELECT 1 FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1 AND kind IS NULL",
                            (chat_id,)).fetchone() is not None

    def go_on(self, tx, party_id: str) -> None:
        """The coordinator put an agent to work: a party that had ended or stalled runs again."""
        p = store.get_party(tx.conn, party_id)
        if p["status"] in ("done", "stalled"):
            store.update(tx.conn, "parties", party_id, status="running", note="", ended_at=None, nudges=0,
                         turn_limit=max(p["turn_limit"], p["turns"] + store.MORE_TURNS))
            tx.fill.add(party_id)

    def _turn_starts(self, chat, msg) -> str:
        """Start the watcher's clock. A message of the user's forgives what was counted and
        brings a stuck agent back. Returns what a new session has to be told first."""
        with self._tx() as tx:
            p, m, checker = self._whose(tx.conn, chat["id"])
            if not p:
                return ""
            if not msg["kind"]:
                monitor.touch(tx.conn, chat["id"])
                if m and not checker and m["status"] == "stuck":
                    store.update(tx.conn, "party_members", m["id"], status="working")
            monitor.begin(tx.conn, chat["id"], msg["turn"])
            said = "" if checker else monitor.take_brief(tx.conn, chat["id"])
            return self._afresh(tx, p, m, said) if said else ""

    def typed(self, chat, msg) -> str:
        """A message as its agent gets it: the user's own, in a coordinator's chat, marked as theirs."""
        if chat["source"] != "party":
            return msg["text"]
        brief = ""
        try:
            brief = self._turn_starts(chat, msg)
        except Exception as e:  # noqa: BLE001 -- watching must not end a turn
            print(f"party: watching {chat['id']} failed: {e!r}", file=sys.stderr, flush=True)
        return brief + self._marked(chat, msg)

    def _marked(self, chat, msg) -> str:
        if msg["kind"]:
            return msg["text"]
        with self.app.conn() as conn:
            p, m, _ = self._whose(conn, chat["id"])
        if not p or m:
            return msg["text"]
        # Fired while the party had ended: the hand-over waits for it to go on, so this comes first.
        new = ("[You are new here: the user fired the Coordinator before you. Read the forum (forum_list) and list_agents before you answer.]\n"
               if p["status"] in ("done", "stopped") and not chat["session_id"] and p["former"] != "[]" else "")
        return f"{new}[The user writes to you directly, in this chat. Answer here, in your reply.]\n\n{msg['text']}"

    def _resume(self, tx, party_id: str, words: str = "", quiet: bool = False) -> None:
        p = store.get_party(tx.conn, party_id)
        limit = max(p["turn_limit"], p["turns"] + store.MORE_TURNS)
        store.update(tx.conn, "parties", party_id, status="running", note="", ended_at=None, nudges=0, turn_limit=limit)
        stopped = [m["name"] for m in store.members(tx.conn, party_id) if m["status"] == "stopped"]
        text = {"done": "The user reopened the party after you finished it.",
                "stalled": "The user asks you to carry on."}.get(p["status"], "The party had reached its turn limit, and the user started it again." if store.at_limit(p)
                                               else "The party was stopped and the user started it again.")
        if stopped and p["status"] == "stopped":
            text += f" Stopped agents: {', '.join(stopped)}. message_agent starts one again where it was."
        self._event(tx, party_id, text + (f"\nThey say: {words}" if words else ""), quiet)
        tx.fill.add(party_id)

    def delete(self, party_id: str) -> list[str]:
        """Remove the party and its chats. Returns the worktrees kept because they hold work."""
        from ..chats import delete_chat
        self.stop(party_id)
        with self.app.conn() as conn:
            p, team = store.get_party(conn, party_id), store.members(conn, party_id)
            project = conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()
        for chat_id in [p["coordinator_chat"], *json.loads(p["former"])] + [c for m in team for c in (m["chat_id"], m["checker_chat"]) if c]:
            delete_chat(chat_id, self.app)
        kept = [m["workdir"] for m in team if project and m["branch"]
                and not workspace.remove(project["path"], m["workdir"], m["branch"])]
        with self._tx() as tx:
            for table in ("party_events", "party_posts", "party_members", "party_model_changes"):
                tx.conn.execute(f"DELETE FROM {table} WHERE party_id = ?", (party_id,))
            tx.conn.execute("DELETE FROM parties WHERE id = ?", (party_id,))
            pictures.drop(self.app, party_id)
            tx.conn.execute("DELETE FROM loop_notifications WHERE loop_id = ?", (f"party:{p['project_id']}:{party_id}",))
        return kept

    def change(self, party_id: str, title: Optional[str], models: Optional[dict], max_agents: Optional[int], notify: Optional[str] = None, ask: Optional[str] = None,
               allowed: Optional[dict] = None) -> None:
        """New models hold from each agent's next turn, unless that would move it to another
        CLI, where it could not carry its session on: then only for agents made after."""
        with self._tx() as tx:
            p = store.get_party(tx.conn, party_id)
            if title:
                store.update(tx.conn, "parties", party_id, title=store.one_line(title, 80))
            if notify:
                store.update(tx.conn, "parties", party_id, notify=notify)
            if ask:
                store.update(tx.conn, "parties", party_id, ask=ask)
                tx.conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('party_ask', ?)", (ask,))
            if max_agents:
                store.update(tx.conn, "parties", party_id, max_agents=max_agents)
                self._keep_max(tx.conn, max_agents)
                tx.fill.add(party_id)
            if models or allowed:
                new, new_pools = self.check_models(tx.conn, models), self.check_pools(tx.conn, allowed)
                chosen, now = pools.merged(json.loads(p["models"]), json.loads(p["pools"]), new, new_pools)
                store.update(tx.conn, "parties", party_id, models=json.dumps(chosen), pools=json.dumps(now))
                self._keep_models(tx.conn, chosen, now)
                chats = [(p["coordinator_chat"], "coordinator")]
                for m in store.members(tx.conn, party_id):
                    if m["role"] in {*new, *new_pools} and m["model"] not in (now.get(m["role"]) or []):
                        store.update(tx.conn, "party_members", m["id"], model=None)
                    chats += [(m["chat_id"], "" if m["own_model"] else m["role"]), (m["checker_chat"], "checker")]
                for chat_id, role in chats:
                    c = tx.conn.execute("SELECT model FROM chats WHERE id = ?", (chat_id,)).fetchone()
                    if c and role in {*new, *new_pools} and c["model"] not in now.get(role, []) and party_models.harness(c["model"]) == party_models.harness(chosen[role]):
                        tx.conn.execute("UPDATE chats SET model = ? WHERE id = ?", (chosen[role], chat_id))

    # --- agents ------------------------------------------------------------------------

    def _fill(self, tx, party_id: str) -> list[str]:
        """Start queued agents while there is room. Returns those to set up (outside the lock)."""
        p = store.get_party(tx.conn, party_id)
        if not p or p["status"] not in ("running", "stalled"):
            return []
        team = store.members(tx.conn, party_id)
        busy = [m for m in team if m["status"] in ("starting", "working", "checking")]
        room, started = p["max_agents"] - len(busy), []
        project = tx.conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()
        waiting = [m for m in team if m["status"] == "queued"]
        if not waiting or room <= 0:
            return []
        # One engineer at a time in a shared folder (workspace.py).
        branches = bool(project) and workspace.can_branch(project["path"])
        shared = any(m["role"] == "engineer" and not m["branch"] for m in busy + [m for m in team if waits.pending(m)])
        for m in waiting:
            if room <= 0:
                break
            if m["role"] == "engineer" and not branches:
                if shared:
                    continue
                shared = True
            store.update(tx.conn, "party_members", m["id"], status="starting")
            started.append(m["id"])
            room -= 1
        return started

    def _start_member(self, member_id: str) -> None:
        with self.app.conn() as conn:
            m = store.get_member(conn, member_id)
            p = store.get_party(conn, m["party_id"])
            path = conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()["path"]
        workdir, branch, base = path, "", workspace.head(path)
        if m["role"] == "engineer" and workspace.can_branch(path):
            slug = f"{p['id'].replace('_', '-')}-{store.plain(m['name'])}"
            try:
                workdir, branch, base = workspace.create(path, slug)
            except RuntimeError as e:
                with self._tx() as tx:
                    self._failed(tx, store.get_member(tx.conn, member_id), str(e))
                return
        with self._tx() as tx:
            m = store.get_member(tx.conn, member_id)
            if not m:
                return
            chat = m["chat_id"] or self._new_chat(tx, p["project_id"], f"{m['name']} · {m['title']}",
                                                  m["own_model"] or (pools.of(store.get_party(tx.conn, p["id"]), m["role"])[0] if m["model"] is None else m["model"]), workdir)
            store.update(tx.conn, "party_members", member_id, chat_id=chat, workdir=workdir, branch=branch, base=base)
            if m["status"] == "starting":   # not stopped meanwhile
                store.update(tx.conn, "party_members", member_id, status="working", checked_at=time.time())
                self._say(tx, chat, f"Your task: {m['title']}\n\n{m['task']}")

    def _tell(self, tx, m, text: str, interrupt: bool = False, author: str = COORDINATOR) -> None:
        """Put words before an agent; it starts again if it had finished. In a party the user
        stopped nobody starts: the coordinator has the words, for when it goes on."""
        p = store.get_party(tx.conn, m["party_id"])
        if p["status"] == "stopped":
            return
        if p["crash"] and not crash.is_critic(m):
            return self._event(tx, p["id"], f"{author} wrote to {m['name']} while the critics were at work, and it has not read it:\n{text}", quiet=True)
        if m["status"] == "idle":
            # One of the user's agents, spoken to before it had anything to do: that is its task.
            title = store.one_line(text.split("\n\n", 1)[-1], 80)
            return self.assign(tx, m, title, text, store.post(tx.conn, m["party_id"], author, "user" if author == USER else "coordinator",
                                                              "task", title, text, to=m["name"]))
        if m["status"] in ("queued", "starting") or not m["chat_id"]:
            # Its task is all it will be told first, so it goes there.
            tx.conn.execute("UPDATE party_members SET task = task || ? WHERE id = ?", (f"\n\n{text}", m["id"]))
            if m["status"] in ("stopped", "failed"):   # before it ever began
                store.update(tx.conn, "party_members", m["id"], status="queued")
                tx.fill.add(m["party_id"])
            return
        crash.clean_head(tx, m)
        monitor.touch(tx.conn, m["chat_id"])
        news = self._news(tx, m["party_id"], m["name"], m["seen_post"], "party_members", m["id"], text)
        self._say(tx, m["chat_id"], text + news)
        store.update(tx.conn, "party_members", m["id"], status="working", checked_at=time.time())
        if interrupt:
            # Not asked first whether it is busy: this transaction holds the database, and the
            # runner holds its lock while it writes to it. Stopping an idle chat does nothing.
            tx.stops.append(m["chat_id"])

    def _afresh(self, tx, p, m, said: str) -> str:
        """What a new session needs when the old one was too full: for an agent its task, thread
        and branch; for the coordinator where to look. And the message that did not fit."""
        if not m:
            return ("[Your last session was too full to go on: this is a new one without its history. Read the forum "
                    f"(forum_list) and list_agents first.]\n\nThe message that did not fit:\n{said}\n\nNow:\n")
        thread = store.get_thread(tx.conn, m["party_id"], m["thread_id"])
        where = f"forum thread {m['thread_id']}" + (f", \"{thread['title']}\" (forum_read shows it)" if thread else "")
        state = ""
        if m["workdir"]:
            loose = workspace.dirty(m["workdir"])
            state = (f"\n\nBranch {m['branch'] or '(none)'} in {m['workdir']}, at {workspace.head(m['workdir']) or 'no commit'}."
                     f"\nUncommitted files:\n{loose[:3000] or '(none)'}\n"
                     + workspace.changes(m["workdir"], m["base"])[:6000])
        return ("[Your last session was too full to go on: this is a new one without its history. Work already done "
                f"is in your folder.]\n\nYour task, in {where}:\n{m['task'][:6000]}{state}\n\nNow:\n")

    def _too_full(self, tx, p, m, msg) -> str:
        """Drop the session that no longer fits, and say what happens next."""
        chat_id = m["chat_id"] if m else p["coordinator_chat"]
        if not monitor.too_full(tx.conn, chat_id, msg["text"]):
            why = (f"{monitor.CONTEXT_FULL} {monitor.FRESH_MAX} new sessions in a row filled up without progress, so "
                   "no more are started: split the task into smaller ones" + (" for new agents." if m else "."))
            self._notify(tx, p, "Context full again", why, ok=False)
            return why
        tx.conn.execute("UPDATE chats SET session_id = NULL WHERE id = ?", (chat_id,))
        return (f"{monitor.CONTEXT_FULL} The next message to it starts a new session without its history, "
                "told its task and branch again." if m else
                f"{monitor.CONTEXT_FULL} Write or press Resume: the coordinator starts a new session without its "
                "history, and the message that did not fit is sent to it again.")

    def _failed(self, tx, m, why: str) -> None:
        store.update(tx.conn, "party_members", m["id"], status="failed", report=why, **waits.NONE)
        memory.issue(tx.conn, m["party_id"], m, "failed", f"{m['name']} failed at \"{m['title']}\": {why}")
        store.post(tx.conn, m["party_id"], m["name"], m["role"], "result", body=f"Failed: {why}", thread=m["thread_id"])
        self._event(tx, m["party_id"], f"{m['name']} ({m['title']}) failed: {why}\nmessage_agent has it try again.")
        tx.fill.add(m["party_id"])

    def _done(self, tx, m, checked: str) -> None:
        store.update(tx.conn, "party_members", m["id"], status="done")
        report = m["report"]
        if len(report) > REPORT_MAX:
            report = report[:REPORT_MAX] + f"\n[cut: all of it is in thread {m['thread_id']}]"
        branch = f"\nIts work is on its branch: merge_agent \"{m['name']}\" brings it in." if m["branch"] else ""
        self._event(tx, m["party_id"], f"{m['name']} finished \"{m['title']}\" (thread {m['thread_id']}).\n"
                                       f"Its checker: {checked}{branch}\n<report>\n{report}\n</report>")
        tx.fill.add(m["party_id"])

    # --- the coordinator ----------------------------------------------------------------

    def _event(self, tx, party_id: str, text: str, quiet: bool = False) -> None:
        """Something the coordinator is to know. A `quiet` one goes along with whatever wakes it next."""
        tx.conn.execute("INSERT INTO party_events (party_id, text, created_at, quiet) VALUES (?, ?, ?, ?)",
                        (party_id, text, time.time(), int(quiet)))
        self._wake(tx, party_id)

    def _wake(self, tx, party_id: str) -> bool:
        """Give the coordinator what happened, all of it in one turn, if it is not in one now."""
        p = store.get_party(tx.conn, party_id)
        if p["crash"] and (p["status"] != "running" or not crash.over(self, tx, p)):
            return False
        events = tx.conn.execute("SELECT id, text, quiet FROM party_events WHERE party_id = ? ORDER BY id", (party_id,)).fetchall()
        if all(e["quiet"] for e in events) or p["status"] != "running" or self._queued(tx.conn, p["coordinator_chat"]):
            return False
        tx.conn.execute("DELETE FROM party_events WHERE party_id = ? AND id <= ?", (party_id, events[-1]["id"]))
        store.update(tx.conn, "parties", party_id, nudges=0, spare_told=0)
        text = "\n\n---\n\n".join(e["text"] for e in events)
        news = self._news(tx, party_id, COORDINATOR, p["seen_post"], "parties", party_id, text)
        self._say(tx, p["coordinator_chat"], text + news + questions.old_ones(tx.conn, party_id) + waits.places(p, store.members(tx.conn, party_id)))
        return True

    def _news(self, tx, party_id: str, name: str, seen: int, table: str, row_id: str, told: str) -> str:
        """The titles of what others posted since this agent last heard, so it knows to look,
        less what [told], the message it goes with, already says."""
        rows = tx.conn.execute(
            "SELECT p.*, t.title AS on_title FROM party_posts p LEFT JOIN party_posts t ON t.id = p.parent_id"
            " WHERE p.party_id = ? AND p.id > ? AND p.author != ? AND p.kind IN ('question', 'discussion', 'progress', 'comment')"
            " ORDER BY p.id", (party_id, seen, name)).fetchall()
        newest = tx.conn.execute("SELECT MAX(id) FROM party_posts WHERE party_id = ?", (party_id,)).fetchone()[0] or 0
        store.update(tx.conn, table, row_id, seen_post=newest)
        rows = [r for r in rows if r["body"] not in told]
        if not rows:
            return ""
        lines = [f"- thread {r['parent_id'] or r['id']} \"{r['on_title'] or r['title']}\": {r['author']}"
                 + (f" commented: {store.one_line(r['body'], 160)}" if r["parent_id"] else f" started it ({r['kind']})")
                 for r in rows[-12:]]
        return "\n\n(New in the forum since you last heard:\n" + "\n".join(lines) + "\nforum_read shows a thread.)"

    def _notify(self, tx, p, title: str, body: str, ok: bool = True) -> None:
        """A line on the user's phone (the watcher of loops/loop_notify.py)."""
        tx.conn.execute("INSERT INTO loop_notifications (loop_id, loop_name, chat_id, kind, ok, title, body, created_at)"
                        " VALUES (?, ?, NULL, 'party', ?, ?, ?, ?)",
                        (f"party:{p['project_id']}:{p['id']}", p["title"], int(ok), title,
                         store.one_line(f"{p['title']}: {body}", 240), time.time()))
        tx.notified = True

    # --- the end of a turn ---------------------------------------------------------------

    def _whose(self, conn, chat_id: str):
        """(party, member or None, is it the member's checker)"""
        p = conn.execute("SELECT * FROM parties WHERE coordinator_chat = ?", (chat_id,)).fetchone()
        if p:
            return p, None, False
        m = conn.execute(f"{store.MEMBERS} WHERE m.chat_id = ? OR m.checker_chat = ?", (chat_id, chat_id)).fetchone()
        return (store.get_party(conn, m["party_id"]), m, m["checker_chat"] == chat_id) if m else (None, None, False)

    def watch_action(self, chat_id: str, turn: int, action: dict) -> None:
        """Act on what the watcher saw, if it still may: a turn Party started, of an agent at
        work (or the coordinator), in a running party. Checked under the lock the stop is made in."""
        with self._tx() as tx:
            p, m, checker = self._whose(tx.conn, chat_id)
            if not p or checker or p["status"] != "running" or p["crash"]:
                return
            if m and (m["status"] != "working" or waits.pending(m, True)):
                return
            if not monitor.own_turn(tx.conn, chat_id, turn):
                return
            summary = action["summary"]
            name = m["name"] if m else "the coordinator"
            what = (f"for {monitor.minutes(self.app.config.silence_after)} it made only the same few calls with the "
                    "same answers" if action["window"]
                    else f"the same call gave the same answer {self.app.config.repeat_at} times in a row")
            if action["kind"] == "still":   # a slow loop only ever interrupts once
                monitor.told_still(tx.conn, chat_id)
                text = f"{name} is still going round after I interrupted it: {what}: {summary}. I have not stopped it."
                if m:
                    self._event(tx, p["id"], text)
                else:
                    self._notify(tx, p, "Coordinator going round", text, ok=False)
                return
            # Anything written to it meanwhile comes first, and is a new approach by itself.
            waiting = tx.conn.execute("SELECT 1 FROM messages WHERE chat_id = ? AND role = 'user' AND pending = 1"
                                      " AND turn > ?", (chat_id, turn)).fetchone()
            # No database write before this: the runner holds its own lock while it writes.
            if not self.app.runner.halt(chat_id, turn):
                return   # it ended, or somebody else stopped it
            if waiting:
                monitor.touch(tx.conn, chat_id)
                return
            if action["kind"] == "interrupt":
                way = (" If you are waiting for a job or a time, that is fine, but use Party's `wait_for` tool (`pid` "
                       "or `minutes`) and end your turn." if m else " If you are waiting, end your turn: you are woken.")
                text = f"Party stopped you because {what}: {summary}.{way} Otherwise try another way; do not repeat it."
                if m:
                    self._tell(tx, m, text, author="Party")
                    self._event(tx, p["id"], f"I interrupted {name} because {what}: {summary}. "
                                             "I asked it to try another way or to use wait_for.")
                else:
                    self._say(tx, chat_id, text)
                monitor.struck(tx.conn, chat_id, action)
                return
            why = f"It went on with the same loop after I interrupted it: {summary}."
            if not m:
                self._stall(tx, p, f"The coordinator went on with the same loop after I interrupted it: {summary}. "
                                   "Write or press Resume to choose the next step.")
                return
            store.update(tx.conn, "party_members", m["id"], status="stuck", report=why, **waits.NONE)
            store.post(tx.conn, p["id"], m["name"], m["role"], "result", body=f"Stuck: {why}", thread=m["thread_id"])
            self._event(tx, p["id"], f"{name} ({m['title']}) is stuck: {why} I stopped its turn. "
                                     "message_agent gives it another way to try; stop_agent ends it.")
            tx.fill.add(p["id"])

    def observe_event(self, chat_id: str, event: dict, turn: int, kind: str) -> None:
        """Watch a party stream without changing the runner's own error handling. Only turns
        Party started: the user's own are theirs."""
        if self._closing.is_set() or not kind:
            return
        action = None
        with self._tx() as tx:
            p, m, checker = self._whose(tx.conn, chat_id)
            if not p or p["status"] not in ("running", "stalled") or p["crash"]:
                return
            if checker:
                monitor.beat(tx.conn, chat_id, event)
            else:
                action = monitor.observe(tx.conn, chat_id, event, turn, repeat_at=self.app.config.repeat_at)
        if action:
            self.watch_action(chat_id, turn, action)

    def after_turn(self, chat_id: str, msg, reply: Optional[str], error: str) -> None:
        """Called by the chat runner when a turn of one of our chats is stored. `reply` is
        None when it failed (`error`) or was stopped (no error)."""
        if self._closing.is_set():
            return   # the server is going down and took the turn with it: `recover` goes on
        again = bool(error) and not monitor.context_failure(error) and self._went_away(chat_id)
        with self._tx() as tx:
            p, m, checker = self._whose(tx.conn, chat_id)
            if not p or p["status"] not in ("running", "stalled"):
                return
            if again and not self._queued(tx.conn, chat_id) and not (m and m["status"] == "stopped"):
                return self._say(tx, chat_id, msg["text"] if checker else
                                 "The model you ran on went away in the middle of your turn, and you are on another now. "
                                 f"Look at where you were and carry on. The message you were on:\n\n{msg['text']}", kind=msg["kind"])
            if checker:
                return self._checked(tx, p, m, msg["kind"], reply, error)
            # A turn that ends in a wait is half a turn: the limit is there for a party that runs wild.
            waited = bool(m) and waits.pending(m, m["status"] == "working") and reply is not None
            if not waited:
                store.update(tx.conn, "parties", p["id"], turns=p["turns"] + 1)
            if not waited and p["turns"] + 1 >= p["turn_limit"]:
                note = f"{store.AT_LIMIT} {p['turns'] + 1} turns, the limit. Resume gives it {store.MORE_TURNS} more."
                self._stop(tx, p, note)
                return self._notify(tx, p, "Party stopped", note, ok=False)
            if not waited and p["turn_limit"] - p["turns"] - 1 == store.TURNS_LEFT:
                self._notify(tx, p, "Party near its limit", f"{store.TURNS_LEFT} turns are left before it stops. Adding to its goal gives it "
                             f"{store.MORE_TURNS} more now, and Resume does once it has stopped.")
            if self._queued(tx.conn, chat_id):
                return   # there is more for it to read: it is not finished
            if m:
                self._member_turn(tx, m, msg, reply, error)
            else:
                self._keep_update(tx, p, msg, reply)
                if monitor.context_failure(error) and not p["crash"]:
                    error = self._too_full(tx, p, None, msg)
                self._coordinator_turn(tx, p, reply, error)

    @staticmethod
    def _keep_update(tx, p, msg, reply: Optional[str]) -> None:
        """An agent finished or failed, and the coordinator said so in its chat alone: what it
        said there is the update."""
        if reply and msg["kind"] == store.FROM_PARTY and OUTCOME.search(msg["text"]) and store.plain_line(reply) and not tx.conn.execute(
                "SELECT 1 FROM party_updates WHERE party_id = ? AND kind = '' AND created_at >= ?", (p["id"], msg["created_at"])).fetchone():
            store.add_update(tx.conn, p["id"], store.plain_line(reply), reply)

    def _coordinator_turn(self, tx, p, reply: Optional[str], error: str) -> None:
        if p["status"] != "running" or (p["crash"] and reply is None):
            return   # (a crash stopped its turn)
        if reply is None:
            return self._stall(tx, p, f"The coordinator's turn failed: {error}" if error else "You stopped the coordinator's turn.")
        monitor.finish(tx.conn, p["coordinator_chat"])
        if self._wake(tx, p["id"]):
            return
        # A stuck agent does nothing by itself, so it does not count: the nudge below names it.
        if any(m["status"] in store.ACTIVE or waits.pending(m)
               for m in store.members(tx.conn, p["id"])):
            return   # somebody's result will wake it
        holding = [q for q in store.open_questions(tx.conn, p["id"], to_user=True) if q["blocking"]]
        if holding:
            if p["nudges"]:
                return   # it looked, and all that is left waits for the user
            store.update(tx.conn, "parties", p["id"], nudges=1)
            return self._say(tx, p["coordinator_chat"], "Nobody is working, and these questions to the user are open:\n"
                             + "\n".join(f"- thread {q['id']}: {q['title']}" for q in holding)
                             + "\n\nThe user may be away for hours. Is there anything towards the goal that does not depend on the answers? Then hand it out "
                               "now. If one of them is a choice that can be undone, make it yourself, close the question and say what you chose. If all that is "
                               "left really waits for the user, end your turn: the answer wakes you.")
        if p["nudges"] >= NUDGES:
            return self._stall(tx, p, "The coordinator stopped without finishing. Open its chat to see why, or press Resume.")
        store.update(tx.conn, "parties", p["id"], nudges=p["nudges"] + 1)
        asked = [f"thread {q['id']} from {q['author']}: {q['title']}" for q in store.open_questions(tx.conn, p["id"])
                 if q["author"] != COORDINATOR]
        self._say(tx, p["coordinator_chat"], "Nobody is working, and the party is not finished, so nothing will wake you. "
                  "Hand out the next task, ask the user in the forum, or call finish."
                  + "".join(f"\n{m['name']} is stuck: message_agent or stop_agent." for m in store.members(tx.conn, p["id"])
                            if m["status"] == "stuck")
                  + (f"\nUnanswered questions: {'; '.join(asked)}" if asked else ""))

    def _member_turn(self, tx, m, msg, reply: Optional[str], error: str) -> None:
        if m["status"] in ("stopped", "stuck"):
            return
        monitor.finish(tx.conn, m["chat_id"], ok=not error and reply is not None)
        if monitor.context_failure(error):
            error = self._too_full(tx, store.get_party(tx.conn, m["party_id"]), m, msg)
        if error:
            return self._failed(tx, m, error)
        if reply is None:   # its Stop button, in its own chat
            store.update(tx.conn, "party_members", m["id"], status="stopped", **waits.NONE)
            self._event(tx, m["party_id"], f"The user stopped {m['name']} ({m['title']}).")
            tx.fill.add(m["party_id"])
            return
        asked = [q for q in store.open_questions(tx.conn, m["party_id"], author=m["name"]) if q["created_at"] >= msg["created_at"]
                 and (q["blocking"] or q["to_name"] != "user")]
        store.update(tx.conn, "party_members", m["id"], report=reply)
        if waits.pending(m, True):
            store.update(tx.conn, "party_members", m["id"], status="waiting")
            tx.fill.add(m["party_id"])
            return
        if asked:
            store.update(tx.conn, "party_members", m["id"], status="waiting")
            tx.fill.add(m["party_id"])
            return
        store.post(tx.conn, m["party_id"], m["name"], m["role"], "result", body=reply or "(It ended its turn without a report.)",
                   thread=m["thread_id"])
        store.update(tx.conn, "party_members", m["id"], status="checking")
        tx.after.append((self.start_check, m["id"], True))

    # --- checking -------------------------------------------------------------------------

    def start_check(self, member_id: str, final: bool) -> None:
        """Put an agent's work before its checker."""
        with self.app.conn() as conn:
            m = store.get_member(conn, member_id)
            if not m:
                return
            p = store.get_party(conn, m["party_id"])
            rows = conn.execute("SELECT id, kind, name, summary FROM steps WHERE chat_id = ? AND id > ? ORDER BY id",
                                (m["chat_id"], m["checked_step"])).fetchall()
            earlier = [f"{c['author']}: {c['body']}" for c in store.comments(conn, m["thread_id"]) if c["kind"] in ("flag", "check", "result")]
        steps = [f"[{r['kind']}{' ' + r['name'] if r['name'] else ''}] {store.one_line(r['summary'], STEP_CHARS)}" for r in rows]
        if len(steps) > STEPS_SHOWN:
            half = STEPS_SHOWN // 2
            steps = steps[:half] + [f"... {len(steps) - STEPS_SHOWN} steps left out ..."] + steps[-half:]
        # A shared folder's changes are only this agent's if it is the one engineer in it.
        changed = workspace.changes(m["workdir"], m["base"]) if m["role"] == "engineer" else ""
        # The report itself is given apart: what is left of the thread is the history.
        text = prompts.check_request(p, m, steps, changed, earlier[:-1] if final else earlier, final)
        with self._tx() as tx:
            now = store.get_member(tx.conn, member_id)
            if not now or now["status"] != ("checking" if final else "working"):
                return   # it was sent back to work, or stopped, meanwhile
            chat = now["checker_chat"]
            if not chat:
                model = json.loads(store.get_party(tx.conn, p["id"])["models"])["checker"]
                chat = self._new_chat(tx, p["project_id"], f"Checker of {m['name']}", model, m["workdir"])
            store.update(tx.conn, "party_members", member_id, checker_chat=chat, checked_at=time.time(),
                         checked_step=rows[-1]["id"] if rows else m["checked_step"])
            self._say(tx, chat, text, kind="check" if final else "midcheck")

    def _checked(self, tx, p, m, kind: Optional[str], reply: Optional[str], error: str) -> None:
        if kind not in ("check", "midcheck"):
            return   # the user wrote to the checker: an answer, not a check
        if reply is None:
            state, line, more = "unclear", f"The check did not run: {error or 'it was stopped'}", ""
        else:
            state, line, more = prompts.verdict(reply)
        final = kind == "check" and m["status"] == "checking"
        said = "\n\n".join(x for x in (line, more) if x)
        store.update(tx.conn, "party_members", m["id"], check_state=state, check_note=line)
        if state == "flag":
            memory.issue(tx.conn, p["id"], m, "flag", f"{m['name']}'s checker flagged \"{m['title']}\": {line}")
        if state == "flag" or final:
            store.post(tx.conn, p["id"], f"{m['name']}'s checker", "checker", "flag" if state == "flag" else "check",
                       body=said, thread=m["thread_id"])
        if not final:
            # Seen while it works: the coordinator can step in; the agent hears when its turn ends.
            if state == "flag" and m["status"] == "working":
                self._event(tx, p["id"], f"{m['name']}'s checker flagged its work while it is still going: {said}\n"
                            f"If that is right, message_agent with interrupt stops and corrects it. If not, leave it.")
            return
        if state == "flag" and m["rounds"] < ROUNDS:
            store.update(tx.conn, "party_members", m["id"], rounds=m["rounds"] + 1)
            m = store.get_member(tx.conn, m["id"])
            return self._tell(tx, m, f"Your checker flagged your work:\n\n{said}\n\nFix it if it is right. If it is wrong, say why "
                                     "with evidence. Then end your turn with your full report again.")
        if state == "ok" and m["roster_id"]:
            roster.task_done(tx.conn, m["roster_id"])
        self._done(tx, m, {"ok": f"OK. {line}", "flag": f"STILL FLAGGED after {m['rounds']} tries: {said}",
                           "unclear": f"NOT CHECKED. {line}"}[state])

    def look_in(self) -> None:
        """Check on agents deep in a long turn (`CHECK_EVERY`)."""
        due = []
        with self.app.conn() as conn:
            for m in conn.execute("SELECT m.* FROM party_members m JOIN parties p ON p.id = m.party_id"
                                  " WHERE m.status = 'working' AND p.status IN ('running', 'stalled') AND m.checked_at < ?",
                                  (time.time() - CHECK_EVERY,)).fetchall():
                n = conn.execute("SELECT COUNT(*) FROM steps WHERE chat_id = ? AND id > ?",
                                 (m["chat_id"], m["checked_step"])).fetchone()[0]
                if n >= CHECK_STEPS and not self._queued(conn, m["checker_chat"]):
                    due.append(m["id"])
        for member_id in due:
            self.start_check(member_id, False)

    # --- the forum --------------------------------------------------------------------------

    def add_thread(self, tx, p, author: str, role: str, kind: str, title: str, body: str, to: str = "", options=None, blocking: bool = True) -> int:
        if kind not in ("progress", "question", "discussion"):
            raise Refused("kind: one of progress, question, discussion")
        if not (title or "").strip():
            raise Refused("title: say what it is about, in one line")
        who = None
        if kind == "question":
            to = (to or "").strip()
            if store.plain(to) in ("user", "you", "theuser"):
                to = "user"
            elif store.plain(to) in ("", store.plain(COORDINATOR)):
                to = COORDINATOR if author != COORDINATOR else "user"
            else:
                who = store.member_named(tx.conn, p["id"], to)
                if not who:
                    raise Refused(f"to: there is no agent called {to!r}")
                to = who["name"]
        else:
            to = ""
        thread = store.post(tx.conn, p["id"], author, role, kind, title, body, to)
        if to == "user":
            tx.conn.execute("UPDATE party_posts SET options = ?, blocking = ? WHERE id = ?", (json.dumps(questions.options(options)), int(blocking), thread))
        words = f"{self._called(author)} {'asks' if kind == 'question' else 'posted'} in thread {thread}, \"{store.one_line(title)}\":\n\n{body}"
        if kind == "question":
            words += f"\n\nAnswer with forum_comment on thread {thread}."
        told = {author}
        if who:
            self._tell(tx, who, words)
            told.add(who["name"])
        elif to == "user":
            if p["ask"] != "off":
                self._notify(tx, p, f"{author} asks", store.one_line(title))
        elif role == "user":
            self._hear(tx, p, self._named(tx, p, body) or [COORDINATOR], words, thread)
            return thread
        elif to == COORDINATOR:
            self._event(tx, p["id"], words)
            told.add(COORDINATOR)
        self._mentions(tx, p, body, words, told)
        return thread

    def add_comment(self, tx, p, author: str, role: str, thread_id: int, body: str) -> int:
        t = store.get_thread(tx.conn, p["id"], thread_id)
        if not t:
            raise Refused(f"there is no thread {thread_id} (comments go on threads, not on other comments)")
        if not (body or "").strip():
            raise Refused("body: it is empty")
        waiting = any(q["id"] == t["id"] for q in store.open_questions(tx.conn, p["id"], to_user=True))
        pid = store.post(tx.conn, p["id"], author, role, "comment", body=body, thread=t["id"])
        told = {author}
        answers = t["kind"] == "question" and t["author"] != author
        if role == "user":
            words = (f"The user {'answered your question' if answers else 'commented'} in thread {t['id']}, "
                     f"\"{t['title']}\":\n\n{body}")
            self._hear(tx, p, self._for_whom(tx, p, t, body, waiting), words, t["id"])
            return pid
        words = (f"{self._called(author)} {'answered your question' if answers else 'commented'} in thread {t['id']}, "
                 f"\"{t['title']}\":\n\n{body}")
        owner = t["author"] if answers else ""
        if owner and owner != COORDINATOR:
            m = store.member_named(tx.conn, p["id"], owner)
            if m and m["status"] != "stopped":
                self._tell(tx, m, words)
                told.add(owner)
        if owner == COORDINATOR:
            self._event(tx, p["id"], words)
            told.add(COORDINATOR)
        self._mentions(tx, p, body, words, told)
        return pid

    @staticmethod
    def _called(author: str) -> str:
        return "The user" if author == USER else author

    @staticmethod
    def _named(tx, p, body: str) -> list[str]:
        """Who is mentioned as @Engineer 1."""
        low, out = (body or "").lower(), []
        # The longest names first, each taken out once found: "@Ada Two" is not also "@Ada".
        team = store.members(tx.conn, p["id"])
        called = {m["was"]: m["name"] for m in team if m["was"]} | {m["name"]: m["name"] for m in team} | {COORDINATOR: COORDINATOR}
        for n in sorted(called, key=len, reverse=True):
            low, hits = re.subn(r"@" + re.escape(n.lower()) + r"(?!\w)", " ", low)
            if hits and called[n] not in out:
                out.append(called[n])
        return out

    def _mentions(self, tx, p, body: str, words: str, told: set) -> None:
        for name in self._named(tx, p, body):
            if name in told:
                continue
            if name == COORDINATOR:
                self._event(tx, p["id"], words)
                continue
            m = store.member_named(tx.conn, p["id"], name)
            if m["status"] != "stopped":
                self._tell(tx, m, words)

    def _for_whom(self, tx, p, t, body: str, waiting: bool) -> list[str]:
        """Who answers what the user wrote in a thread: whoever they name, else the one whose
        thread it is. One who waits there for the user's answer always gets it."""
        names = ([t["author"]] if waiting else []) + self._named(tx, p, body)
        if not names:
            team = store.members(tx.conn, p["id"])
            names = [m["name"] for m in team if m["thread_id"] == t["id"] or (t["kind"] == "task" and m["name"] == t["to_name"])] or [m["name"] for m in team if m["name"] == t["author"]]
        return list(dict.fromkeys(names)) or [COORDINATOR]

    def _hear(self, tx, p, names: list[str], words: str, thread: int) -> None:
        """Put the user's words before those they are for, and nobody else (2026-12-24: an
        engineer and the coordinator both answered one comment). The coordinator learns of
        them with its next turn, or now if the agent cannot answer yet."""
        stopped = store.get_party(tx.conn, p["id"])["status"] == "stopped"
        if not words.startswith("The user answered"):
            memory.issue(tx.conn, p["id"], None, "user", f"To {', '.join(names)}: {words}")
        answering = []
        for name in names:
            m = store.member_named(tx.conn, p["id"], name) if name != COORDINATOR else None
            if not m:
                continue
            if (m["chat_id"] and m["status"] not in ("queued", "starting") or m["status"] == "idle") and not stopped:
                answering.append(name)
            if m["status"] == "idle" and not stopped and not any(x["thread_id"] == thread for x in store.members(tx.conn, p["id"])):
                # Words for an agent with nothing to do are its task, and their thread is its thread.
                title = tx.conn.execute("SELECT title FROM party_posts WHERE id = ?", (thread,)).fetchone()["title"]
                self.assign(tx, m, title, f"{words}\n\n(This is all of your task. Your report answers the user, in thread {thread}: "
                                          "do not answer there as well. The Coordinator does not answer it.)", thread)
                continue
            self._tell(tx, m, f"{words}\n\n(This is yours to answer, with forum_comment on thread {thread}. The Coordinator "
                              "does not answer it. If it goes beyond your task, tell the Coordinator with @Coordinator in a comment.)", author=USER)
        if COORDINATOR in names or not answering:
            return self._event(tx, p["id"], words)
        self._event(tx, p["id"], words.replace("answered your question", "answered")
                    + f"\n\n({', '.join(answering)} answers this, not you.)", quiet=True)

    # --- the server's life ---------------------------------------------------------------------

    def start(self, tick: bool) -> None:
        self._closing.clear()
        self.recover()
        if tick:
            self._thread(self._ticker)

    def _ticker(self) -> None:
        while not self._closing.wait(TICK):
            try:
                self.look_in()
                waits.wake(self, time.time())
                waits.spare(self, time.time())
                learn.tick(self)
                questions.remind(self, time.time(), time.localtime().tm_hour)
            except Exception as e:  # noqa: BLE001 -- the next tick tries again
                print(f"party: checking in failed: {e!r}", file=sys.stderr, flush=True)
            try:   # on its own, so a fault in watching never holds up a wait or a wake
                monitor.tick(self, time.time())
            except Exception as e:  # noqa: BLE001
                print(f"party: watching failed: {e!r}", file=sys.stderr, flush=True)

    def shutdown(self) -> None:
        self._closing.set()

    def recover(self) -> None:
        """Carry on after a restart. A turn that died with its message still queued is
        answered by the chat runner; what is left here is where nothing is queued."""
        with self._tx() as tx:
            for p in tx.conn.execute("SELECT * FROM parties WHERE status IN ('running', 'stalled')").fetchall():
                for m in store.members(tx.conn, p["id"]):
                    if m["status"] == "starting":
                        store.update(tx.conn, "party_members", m["id"], status="queued")
                    elif m["status"] == "working" and not self._queued(tx.conn, m["chat_id"]):
                        self._say(tx, m["chat_id"], "The server restarted while you were working. Look at where you were and carry on.")
                    elif m["status"] == "checking" and not self._queued(tx.conn, m["checker_chat"]):
                        tx.after.append((self.start_check, m["id"], True))
                if p["status"] == "running" and not self._queued(tx.conn, p["coordinator_chat"]) and not self._wake(tx, p["id"]):
                    if tx.conn.execute("SELECT error FROM chats WHERE id = ?", (p["coordinator_chat"],)).fetchone()["error"]:
                        self._say(tx, p["coordinator_chat"], "The server restarted during your turn. Look at where you were and carry on.")
                tx.fill.add(p["id"])

    # --- how a turn runs (chats.py asks) ----------------------------------------------------------

    def _brief(self, conn, p, branches: bool, harness: str) -> str:
        team = store.members(conn, p["id"])
        notes = memory.lines(memory.known(conn, team), {m["roster_id"]: m["name"] for m in team if m["roster_id"]})
        return prompts.coordinator(p, branches, harness, team, notes, {m["id"]: memory.flags(conn, m["roster_id"]) for m in team if m["roster_id"]},
                                   pools.lines(conn, p, store.ROLES, self.app.config.gateway, self.usual(conn), self._off))

    def turn_args(self, chat, harness: str) -> tuple[list[str], bool]:
        """(what `claude` is given besides the usual, whether the session is carried on)"""
        from ..loops import host as loophost
        with self.app.conn() as conn:
            p, m, checker = self._whose(conn, chat["id"])
            if not p:
                if fire.is_former(conn, chat["id"]):   # fired while this turn was being set up
                    raise RuntimeError("this coordinator was fired")
                return [], True
            project = conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()
            path = project["path"] if project else ""
            if checker:
                # Reading only, none of the user's own settings, and a new session each time:
                # everything a check needs is in its message.
                return ["--tools", "Read,Grep,Glob", "--strict-mcp-config", "--setting-sources", "",
                        "--system-prompt", prompts.checker(m)], False
            skills, learnt = None, ""
            if m and m["roster_id"]:
                skills, plugin = learn.folder(self.app, conn, m["roster_id"])
                runs = conn.execute("SELECT last_model, model FROM chats WHERE id = ?", (chat["id"],)).fetchone()
                learnt = learn.brief(conn, m, skills, plugin, harness, runs["last_model"] or runs["model"] or self.usual(conn), self.app.config.gateway)
            prompt = (prompts.member(p, m, path, workspace.owns_repo(path), harness, learnt) if m
                      else self._brief(conn, p, workspace.can_branch(path), harness))
            servers = json.loads(loophost.mcp_args(conn, chat)[-1])["mcpServers"]
        if harness != "claude":
            return ["--append-system-prompt", prompt], True
        servers["party"] = {"type": "stdio", "command": sys.executable, "args": [str(prompts.TOOL)]}
        may_edit = bool(m) and m["role"] == "engineer"
        return [*(["--plugin-dir", str(skills)] if skills else []),
                "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}), "--allowedTools", "mcp__party",
                "--disallowedTools", ",".join(NOT_FOR_AGENTS + ([] if may_edit else NO_EDITS)),
                "--append-system-prompt", prompt], True

    def turn_env(self, chat) -> dict:
        from ..loops import host as loophost
        with self.app.conn() as conn:
            p, m, checker = self._whose(conn, chat["id"])
        if not p or checker:
            return {}
        return {"PARTY_AGENT_URL": loophost.api_url(), "PARTY_AGENT_ID": m["agent_key"] if m else p["agent_key"],
                "PARTY_AGENT_ROLE": m["role"] if m else "coordinator"}
