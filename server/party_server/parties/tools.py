"""The tools of a party's agents (`forum_mcp.py` is their end of it): one function each,
from a call to the words the agent reads. A key says who calls; only the coordinator's
opens the team tools."""
from __future__ import annotations

import os
import secrets
import time
from typing import Optional

from .. import models as party_models
from . import limits, memory, monitor, pictures, pools, questions, store, waits, workspace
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


def _images(eng: Engine, p, args: dict) -> list[dict]:
    try:
        return pictures.take(eng.app, p["id"], args.get("images"))
    except pictures.Bad as e:
        raise Refused(str(e))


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
    out = [f"# {t['title']}\n[{t['kind']}] {t['author']}{' to ' + t['to_name'] if t['to_name'] else ''}\n\n{t['body']}{pictures.lines(eng.app, t)}"]
    out += [f"## {c['author']}{'' if c['kind'] == 'comment' else ' (' + c['kind'] + ')'}\n\n{c['body']}{pictures.lines(eng.app, c)}"
            for c in store.comments(tx.conn, t["id"])]
    return "\n\n".join(out)


def forum_post(eng: Engine, tx, p, me, args) -> str:
    name, role = (me["name"], me["role"]) if me else (COORDINATOR, "coordinator")
    images = _images(eng, p, args)
    n = eng.add_thread(tx, p, name, role, _str(args, "kind"), _str(args, "title"), _str(args, "body"), _str(args, "to", False),
                       args.get("options"), blocking=args.get("blocking") is not False)
    pictures.keep(tx.conn, n, images)
    wait = "" if args.get("kind") != "question" else (
        " If you cannot go on without the answer, end your turn: it will wake you." if args.get("blocking") is not False else " Carry on: the answer reaches you when it comes.")
    return f"Posted as thread {n}.{wait}"


def forum_comment(eng: Engine, tx, p, me, args) -> str:
    name, role = (me["name"], me["role"]) if me else (COORDINATOR, "coordinator")
    images = _images(eng, p, args)
    pictures.keep(tx.conn, eng.add_comment(tx, p, name, role, _thread(args), _str(args, "body")), images)
    return "Commented."


def forum_close(eng: Engine, tx, p, me, args) -> str:
    name, role = (me["name"], me["role"]) if me else (COORDINATOR, "coordinator")
    t = store.get_thread(tx.conn, p["id"], _thread(args))
    if not t or t["kind"] != "question":
        raise Refused(f"thread {args.get('thread')} is not a question")
    if me and t["author"] != name:
        raise Refused(f"thread {t['id']} is {t['author']}'s question, not yours to close: comment on it instead")
    eng.add_comment(tx, p, name, role, t["id"], _str(args, "why"))
    tx.conn.execute("UPDATE party_posts SET closed_at = ? WHERE id = ?", (time.time(), t["id"]))
    return "Closed: nobody is asked any more."


def wait_for(eng: Engine, tx, p, me, args) -> str:
    return waits.ask(tx.conn, me, _str(args, "what"), args.get("pid"), args.get("minutes"), args.get("in_use"))


# --- the team -----------------------------------------------------------------------------

def _model(eng: Engine, conn, p, role: str, said: str) -> Optional[str]:
    """The model for an agent that has none yet: the one asked for, else one of the role's pool."""
    pool = pools.of(p, role)
    if said:
        got = pools.named(conn, pool, said, eng.app.config.gateway, eng.usual(conn))
        if got is None:
            raise Refused(f"model: {said!r} is not one the user allows for a {role}. Allowed: "
                          + ", ".join(party_models.label(conn, x or eng.usual(conn), eng.app.config.gateway) or "the default" for x in pool))
        return got if len(pool) > 1 else None
    return pools.draw(pool, [m["model"] for m in store.members(conn, p["id"]) if m["role"] == role]) if len(pool) > 1 else None


def _on(eng: Engine, conn, p, role: str, model: Optional[str]) -> str:
    return "" if model is None else f", on {party_models.label(conn, model or eng.usual(conn), eng.app.config.gateway) or 'the default model'},"


def _not_now(p) -> None:
    if p["crash"]:
        raise Refused("the user crashed the party, and critics are going over the work: nobody starts before they are done. End your turn; you are woken then")


def create_agent(eng: Engine, tx, p, me, args) -> str:
    _not_now(p)
    title, task = _str(args, "title"), _str(args, "task")
    if _str(args, "agent", False):
        m = _agent(tx.conn, p, args)
        if m["status"] in store.ACTIVE or m["status"] == "waiting":
            raise Refused(f"{m['name']} is busy with \"{m['title']}\" ({m['status']}): message_agent reaches it, or give this to another")
        said = _str(args, "model", False)
        if m["own_model"] or m["chat_id"]:
            if said:
                raise Refused(f"{m['name']} keeps the model it has: leave `model` out")
        else:
            store.update(tx.conn, "party_members", m["id"], model=_model(eng, tx.conn, p, m["role"], said))
        task += limits.ships(tx, p, args, m["role"])
        thread = store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "task", title, task, to=m["name"])
        eng.assign(tx, m, title, task, thread)
        return f"{m['name']} has the task (thread {thread}). It starts now, or as soon as there is room. You are woken when it is done."
    role = _str(args, "role").lower()
    if role not in store.ROLES:
        raise Refused(f"role: one of {', '.join(store.ROLES)}")
    model = _model(eng, tx.conn, p, role, _str(args, "model", False))
    team = store.members(tx.conn, p["id"])
    if len(team) >= AGENTS_MAX:
        raise Refused(f"this party already had {AGENTS_MAX} agents, the most it may have: use message_agent on one of them, or finish")
    name = f"{role.capitalize()} {sum(m['role'] == role and not m['critic'] and (not m['roster_id'] or bool(m['was'])) for m in team) + 1}"
    task += limits.ships(tx, p, args, role)
    now, member_id = time.time(), store.new_id("pm_")
    thread = store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "task", title, task, to=name)
    tx.conn.execute("INSERT INTO party_members (id, party_id, role, name, title, task, agent_key, thread_id, seen_post, model, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (member_id, p["id"], role, name, store.one_line(title), task, secrets.token_urlsafe(24), thread, thread, model, now, now))
    tx.fill.add(p["id"])
    return f"{name}{_on(eng, tx.conn, p, role, model)} has the task (thread {thread}). It starts now, or as soon as there is room. You are woken when it is done."


def list_agents(eng: Engine, tx, p, me, args) -> str:
    def line(m) -> str:
        check = {"ok": "checker: OK", "flag": f"checker FLAGGED: {m['check_note']}", "unclear": "not checked"}.get(m["check_state"], "")
        branch = ("merged" if m["merged_at"] else "not merged") if m["branch"] else ""
        if m["status"] == "idle":
            return f"{m['name']}: idle, a {m['role']} the user picked, no task yet"
        return f"{m['name']}: {m['status']}{' for ' + m['wake_for'] if waits.pending(m) else ''}, \"{m['title']}\" (thread {m['thread_id']})" + "".join(f"; {x}" for x in (check, branch) if x)
    return "\n".join(line(m) for m in store.members(tx.conn, p["id"])) or "You have no agents yet."


def message_agent(eng: Engine, tx, p, me, args) -> str:
    _not_now(p)
    m = _agent(tx.conn, p, args)
    if m["status"] == "idle":
        raise Refused(f"{m['name']} has no task yet: give it one with create_agent and agent \"{m['name']}\"")
    if m["chat_id"] and m["workdir"] and not os.path.isdir(m["workdir"]):
        raise Refused(f"{m['name']}'s worktree was removed after its branch was merged: create a new engineer")
    store.update(tx.conn, "party_members", m["id"], rounds=0, **waits.FREE)
    if monitor.gave_up(tx.conn, m["chat_id"]):
        raise Refused(f"{m['name']} filled {monitor.FRESH_MAX} new sessions in a row without progress: "
                      "split the task and give it to a new agent")
    message = _str(args, "message") + limits.ships(tx, p, args, m["role"])
    working = m["status"] == "working"
    eng._tell(tx, m, f"The Coordinator writes:\n\n{message}", interrupt=bool(args.get("interrupt")))
    return f"Told {m['name']}." + (" It reads it when its current turn ends." if working and not args.get("interrupt") else "")


def stop_agent(eng: Engine, tx, p, me, args) -> str:
    m = _agent(tx.conn, p, args)
    eng._stop_member(tx, m)
    memory.issue(tx.conn, p["id"], m, "stopped", f"You stopped {m['name']} at \"{m['title']}\"")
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
    if m["status"] == "waiting":
        raise Refused(f"{m['name']} has not finished: it waits for something and goes on after that. To take what is there now, stop_agent it first")
    if m["status"] == "checking":
        raise Refused(f"{m['name']}'s checker is still reading the work. End your turn if there is nothing else to do: you are woken when it is through")
    if m["check_state"] == "flag" and args.get("overrule") is not True:
        raise Refused(f"{m['name']}'s checker flagged this work: {m['check_note']}\nIf that is right, message_agent sends it back. If it is wrong, "
                      "call merge_agent again with `overrule` true, and say why in its thread")
    left = workspace.dirty(m["workdir"]) if os.path.isdir(m["workdir"]) else ""
    if left:
        raise Refused(f"{m['name']} left changes it did not commit; have it commit them or throw them away first:\n{left[:1500]}")
    if not workspace.unmerged(folder, m["branch"]):
        return f"Nothing to merge: {m['name']}'s branch has no commits the project lacks."
    ok, said = workspace.merge(folder, m["branch"], f"Merge {m['name']}: {m['title']}")
    if not ok:
        with eng._tx() as tx:
            memory.issue(tx.conn, p["id"], m, "merge", f"{m['name']}'s branch (\"{m['title']}\") did not merge: {said}")
        raise Refused(f"Not merged. {said}\nHave {m['name']} merge the project's current branch into its own, solve the conflicts and "
                      "commit; then try again.")
    with eng._tx() as tx:
        store.update(tx.conn, "party_members", m["id"], merged_at=time.time())
        store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "comment", body=store.MERGED, thread=m["thread_id"])
    return f"Merged.\n{said}"


def finish(eng: Engine, tx, p, me, args) -> str:
    summary = _str(args, "summary")
    team = store.members(tx.conn, p["id"])
    busy = [m["name"] for m in team if m["status"] in store.ACTIVE or m["status"] == "stuck" or waits.pending(m)]
    if busy:
        raise Refused(f"still at work: {', '.join(busy)}. Let them finish, or stop_agent them first")
    folder = tx.conn.execute("SELECT path FROM projects WHERE id = ?", (p["project_id"],)).fetchone()["path"]
    loose = [m["name"] for m in team if m["branch"] and workspace.unmerged(folder, m["branch"])]
    if loose and args.get("leave_unmerged") is not True:
        raise Refused(f"not merged into the project: {', '.join(loose)}. Merge them, or call finish with leave_unmerged true and say why in the summary")
    went = memory.review(tx.conn, p["id"])
    if went:
        return ("Not finished yet: first, what does this party teach you? This went wrong or was said on the way:\n" + went
                + "\n\nLook for what would have prevented it: who got which task, how it was worded, who worked at the same time. Use "
                  "remember for what helps the next party (and what went notably well), replace notes that proved wrong, and write "
                  "nothing where it was chance or you noted it already. Then call finish again.")
    now = time.time()
    store.update(tx.conn, "parties", p["id"], status="done", summary=summary, note="", ended_at=now)
    tx.conn.execute("DELETE FROM party_events WHERE party_id = ?", (p["id"],))
    store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "result", "Finished", summary)
    eng._notify(tx, p, "Party finished", store.one_line(summary, 160))
    for m in team:
        if m["branch"]:
            tx.after.append((workspace.remove, folder, m["workdir"], m["branch"]))
    return "The party is finished. End your turn."


def update_user(eng: Engine, tx, p, me, args) -> str:
    headline, body, finished = _str(args, "headline"), _str(args, "body", False), args.get("finished") is True
    name = " ".join(_str(args, "party_title", False).split())
    if name and p["title"] == store.one_line(p["goal"], 80):   # never over a title the user gave
        store.update(tx.conn, "parties", p["id"], title=store.one_line(name, 50))
        p = store.get_party(tx.conn, p["id"])
    store.add_update(tx.conn, p["id"], store.plain_line(headline) if "\n" in headline else headline, body, finished)
    if finished and p["notify"] == "steps":
        eng._notify(tx, p, store.one_line(headline, 80), store.plain_line(body) or "A step is finished")
        return "It is on the party's page, and their phone tells them."
    return "It is on the party's page."


def _known(tx, p, value):
    """The note with this number, if the coordinator can see it."""
    note = next((r for r in memory.known(tx.conn, store.members(tx.conn, p["id"])) if str(r["id"]) == str(value).strip("[] ")), None)
    if not note:
        raise Refused(f"you have no note {value}")
    return note


def remember(eng: Engine, tx, p, me, args) -> str:
    given = args.get("about") or []
    names = [given] if isinstance(given, str) else given if isinstance(given, list) else []
    team, about = store.members(tx.conn, p["id"]), []
    for name in names:
        m = store.member_named(tx.conn, p["id"], str(name))
        if not m:
            raise Refused(f"about: there is no agent called {name!r}")
        if not m["roster_id"]:
            raise Refused(f"about: {m['name']} was made for this party and does not come back. Word it for any {m['role']} and leave `about` out")
        if m["roster_id"] not in about:
            about.append(m["roster_id"])
    if len(about) > memory.ABOUT_MAX:
        raise Refused(f"about: at most {memory.ABOUT_MAX} agents; for the whole team, leave it out")
    try:
        text = memory.clean(_str(args, "note"))
    except ValueError as e:
        raise Refused(str(e))
    if args.get("replaces") not in (None, ""):
        old = _known(tx, p, args["replaces"])
        memory.replace(tx.conn, old["id"], about, text, p["id"])
        return f"Note {old['id']} now says that."
    same = memory.full(tx.conn, about)
    if same:
        own = {m["roster_id"]: m["name"] for m in team if m["roster_id"]}
        raise Refused("there is no room for another note on this. Merge it into one of these with `replaces`, or forget one:\n" + memory.lines(same, own))
    return f"Noted as {memory.add(tx.conn, about, text, p['id'])}."


def forget(eng: Engine, tx, p, me, args) -> str:
    note = _known(tx, p, args.get("note"))
    memory.drop(tx.conn, note["id"])
    return f"Forgot note {note['id']}."


def forum_keep(eng: Engine, tx, p, me, args) -> str:
    n = _thread(args)
    if n not in [q["id"] for q in store.open_questions(tx.conn, p["id"], to_user=True)]:
        raise Refused(f"thread {n} is not an open question to the user")
    questions.keep(tx.conn, n, _str(args, "why"))
    return "Kept. The user sees why on the question."


MEMBER = {"wait_for": wait_for}
FORUM = {f.__name__: f for f in (forum_list, forum_read, forum_post, forum_comment, forum_close)}
TEAM = {f.__name__: f for f in (create_agent, list_agents, message_agent, stop_agent, forum_keep, update_user, remember, forget, finish)}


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
        why = "this party reached its turn limit" if store.at_limit(p) else "the user stopped this party"
        raise Refused(f"{why}. Only the user starts it again, with Resume in its settings: end your turn")
    if p["status"] == "done" and not asked:
        raise Refused("this party is over: end your turn")
    if not me and name == "merge_agent":
        with eng.merging:
            return merge_agent(eng, p, args)
    tool = FORUM.get(name) or (MEMBER if me else TEAM).get(name)
    if not tool:
        raise Refused(f"no such tool: {name}")
    with eng._tx() as tx:
        said = tool(eng, tx, store.get_party(tx.conn, p["id"]), me, args)
        if not me and name in ("create_agent", "message_agent"):
            eng.go_on(tx, p["id"])
        return said
