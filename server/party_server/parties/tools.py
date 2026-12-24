"""The tools of a party's agents (`forum_mcp.py` is their end of it): one function each,
from a call to the words the agent reads. A key says who calls; only the coordinator's
opens the team tools."""
from __future__ import annotations

import os
import secrets
import time

from . import store, workspace
from .engine import AGENTS_MAX, Engine, Refused
from .store import COORDINATOR


def _str(args: dict, key: str, needed: bool = True) -> str:
    v = args.get(key)
    v = v.strip() if isinstance(v, str) else ""
    if needed and not v:
        raise Refused(f"{key}: it is missing or empty")
    return v[:store.BODY_MAX]


def _thread(args: dict) -> int:
    try:
        return int(args.get("thread"))
    except (TypeError, ValueError):
        raise Refused("thread: give its number, from forum_list")


def _agent(conn, p, args: dict):
    m = store.member_named(conn, p["id"], _str(args, "agent"))
    if not m:
        raise Refused(f"there is no agent called {args.get('agent')!r}; list_agents shows yours")
    return m


# --- the forum ----------------------------------------------------------------------------

def forum_list(eng: Engine, tx, p, me, args) -> str:
    rows = store.thread_rows(tx.conn, p["id"])
    return "\n".join(
        f"{r['id']}. [{r['kind']}{', unanswered' if r['open'] else ''}] {r['title']} (by {r['author']}"
        + (f" to {r['to']}" if r["to"] else "") + (f", for {r['agent']}, {r['agent_status']}" if r["agent"] else "")
        + f", {r['comments']} comments)" for r in rows[:80]) or "The forum is empty."


def forum_read(eng: Engine, tx, p, me, args) -> str:
    t = store.get_thread(tx.conn, p["id"], _thread(args))
    if not t:
        raise Refused(f"there is no thread {args.get('thread')}")
    out = [f"# {t['title']}\n[{t['kind']}] {t['author']}{' to ' + t['to_name'] if t['to_name'] else ''}\n\n{t['body']}"]
    out += [f"## {c['author']}{'' if c['kind'] == 'comment' else ' (' + c['kind'] + ')'}\n\n{c['body']}"
            for c in store.comments(tx.conn, t["id"])]
    return "\n\n".join(out)


def forum_post(eng: Engine, tx, p, me, args) -> str:
    name, role = (me["name"], me["role"]) if me else (COORDINATOR, "coordinator")
    n = eng.add_thread(tx, p, name, role, _str(args, "kind"), _str(args, "title"), _str(args, "body"), _str(args, "to", False))
    wait = " If you cannot go on without the answer, end your turn: it will wake you." if args.get("kind") == "question" else ""
    return f"Posted as thread {n}.{wait}"


def forum_comment(eng: Engine, tx, p, me, args) -> str:
    name, role = (me["name"], me["role"]) if me else (COORDINATOR, "coordinator")
    eng.add_comment(tx, p, name, role, _thread(args), _str(args, "body"))
    return "Commented."


# --- the team -----------------------------------------------------------------------------

def create_agent(eng: Engine, tx, p, me, args) -> str:
    title, task = _str(args, "title"), _str(args, "task")
    if _str(args, "agent", False):
        m = _agent(tx.conn, p, args)
        if m["status"] in store.ACTIVE or m["status"] == "waiting":
            raise Refused(f"{m['name']} is busy with \"{m['title']}\" ({m['status']}): message_agent reaches it, or give this to another")
        thread = store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "task", title, task, to=m["name"])
        eng.assign(tx, m, title, task, thread)
        return f"{m['name']} has the task (thread {thread}). It starts now, or as soon as there is room. You are woken when it is done."
    role = _str(args, "role").lower()
    if role not in store.ROLES:
        raise Refused(f"role: one of {', '.join(store.ROLES)}")
    team = store.members(tx.conn, p["id"])
    if len(team) >= AGENTS_MAX:
        raise Refused(f"this party already had {AGENTS_MAX} agents, the most it may have: use message_agent on one of them, or finish")
    name = f"{role.capitalize()} {sum(m['role'] == role and not m['roster_id'] for m in team) + 1}"
    now, member_id = time.time(), store.new_id("pm_")
    thread = store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "task", title, task, to=name)
    tx.conn.execute("INSERT INTO party_members (id, party_id, role, name, title, task, agent_key, thread_id, seen_post, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (member_id, p["id"], role, name, store.one_line(title), task, secrets.token_urlsafe(24), thread, thread, now, now))
    tx.fill.add(p["id"])
    return f"{name} has the task (thread {thread}). It starts now, or as soon as there is room. You are woken when it is done."


def list_agents(eng: Engine, tx, p, me, args) -> str:
    def line(m) -> str:
        check = {"ok": "checker: OK", "flag": f"checker FLAGGED: {m['check_note']}", "unclear": "not checked"}.get(m["check_state"], "")
        branch = ("merged" if m["merged_at"] else "not merged") if m["branch"] else ""
        if m["status"] == "idle":
            return f"{m['name']}: idle, a {m['role']} the user picked, no task yet"
        return f"{m['name']}: {m['status']}, \"{m['title']}\" (thread {m['thread_id']})" + "".join(f"; {x}" for x in (check, branch) if x)
    return "\n".join(line(m) for m in store.members(tx.conn, p["id"])) or "You have no agents yet."


def message_agent(eng: Engine, tx, p, me, args) -> str:
    m = _agent(tx.conn, p, args)
    if m["status"] == "idle":
        raise Refused(f"{m['name']} has no task yet: give it one with create_agent and agent \"{m['name']}\"")
    if m["chat_id"] and m["workdir"] and not os.path.isdir(m["workdir"]):
        raise Refused(f"{m['name']}'s worktree was removed after its branch was merged: create a new engineer")
    tx.conn.execute("UPDATE party_members SET rounds = 0 WHERE id = ?", (m["id"],))
    working = m["status"] == "working"
    eng._tell(tx, m, f"The Coordinator writes:\n\n{_str(args, 'message')}", interrupt=bool(args.get("interrupt")))
    return f"Told {m['name']}." + (" It reads it when its current turn ends." if working and not args.get("interrupt") else "")


def stop_agent(eng: Engine, tx, p, me, args) -> str:
    m = _agent(tx.conn, p, args)
    eng._stop_member(tx, m)
    tx.fill.add(p["id"])
    return f"Stopped {m['name']}."


def merge_agent(eng: Engine, p, args) -> str:
    """Runs outside the lock (git can be slow); `Engine.merging` keeps merges one at a time."""
    with eng.app.conn() as conn:
        m = _agent(conn, p, args)
        folder = conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()["path"]
    if not m["branch"]:
        raise Refused(f"{m['name']} has no branch: its work is in the project's folder already")
    if m["status"] in ("starting", "working"):
        raise Refused(f"{m['name']} is still working")
    left = workspace.dirty(m["workdir"]) if os.path.isdir(m["workdir"]) else ""
    if left:
        raise Refused(f"{m['name']} left changes it did not commit; have it commit them or throw them away first:\n{left[:1500]}")
    if not workspace.unmerged(folder, m["branch"]):
        return f"Nothing to merge: {m['name']}'s branch has no commits the project lacks."
    ok, said = workspace.merge(folder, m["branch"], f"Merge {m['name']}: {m['title']}")
    if not ok:
        raise Refused(f"Not merged. {said}\nHave {m['name']} merge the project's current branch into its own, solve the conflicts and "
                      "commit; then try again.")
    with eng._tx() as tx:
        store.update(tx.conn, "party_members", m["id"], merged_at=time.time())
        store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "comment", body="Merged into the project.", thread=m["thread_id"])
    return f"Merged.\n{said}"


def finish(eng: Engine, tx, p, me, args) -> str:
    summary = _str(args, "summary")
    team = store.members(tx.conn, p["id"])
    busy = [m["name"] for m in team if m["status"] in store.ACTIVE]
    if busy:
        raise Refused(f"still at work: {', '.join(busy)}. Let them finish, or stop_agent them first")
    folder = tx.conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()["path"]
    loose = [m["name"] for m in team if m["branch"] and workspace.unmerged(folder, m["branch"])]
    if loose and args.get("leave_unmerged") is not True:
        raise Refused(f"not merged into the project: {', '.join(loose)}. Merge them, or call finish with leave_unmerged true and say why in the summary")
    now = time.time()
    store.update(tx.conn, "parties", p["id"], status="done", summary=summary, note="", ended_at=now)
    tx.conn.execute("DELETE FROM party_events WHERE party_id = ?", (p["id"],))
    store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "result", "Finished", summary)
    eng._notify(tx, p, "Party finished", store.one_line(summary, 160))
    for m in team:
        if m["branch"]:
            tx.after.append((workspace.remove, folder, m["workdir"], m["branch"]))
    return "The party is finished. End your turn."


FORUM = {f.__name__: f for f in (forum_list, forum_read, forum_post, forum_comment)}
TEAM = {f.__name__: f for f in (create_agent, list_agents, message_agent, stop_agent, finish)}


def run(eng: Engine, key: str, name: str, args: dict) -> str:
    """One call. Refused (in words for the agent) when it cannot be done; KeyError for a wrong key."""
    with eng.app.conn() as conn:
        p = conn.execute("SELECT * FROM parties WHERE agent_key = ?", (key,)).fetchone() if key else None
        me = conn.execute("SELECT * FROM party_members WHERE agent_key = ?", (key,)).fetchone() if key and not p else None
        if me:
            p = store.get_party(conn, me["party_id"])
    if not p:
        raise KeyError(key)
    # A finished party's coordinator can still be spoken to in its chat, and act on it.
    asked = False
    if not me and p["status"] == "done":
        with eng.app.conn() as conn:
            asked = eng.spoken_to(conn, p["coordinator_chat"])
    if p["status"] == "stopped":
        raise Refused("the user stopped this party. Only they start it again, with Resume in its settings: end your turn")
    if p["status"] == "done" and not asked:
        raise Refused("this party is over: end your turn")
    if not me and name == "merge_agent":
        with eng.merging:
            return merge_agent(eng, p, args)
    tool = FORUM.get(name) or (TEAM.get(name) if not me else None)
    if not tool:
        raise Refused(f"no such tool: {name}")
    with eng._tx() as tx:
        said = tool(eng, tx, store.get_party(tx.conn, p["id"]), me, args)
        if not me and name in ("create_agent", "message_agent"):
            eng.go_on(tx, p["id"])
        return said
