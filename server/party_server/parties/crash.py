"""CRASHING A PARTY: everybody stops where they are, a few critics who had no part in the work
go over it, and then the agents start again with a clean head and the critics' notes.

While the critics are at it `parties.crash` is set, and the coordinator is not woken: what
happens is kept (`party_events`) and reaches it in one message when the last critic is done
(`over`, asked by `Engine._wake`). The notes go in `parties.review`, which is in every
agent's prompt from then on.
"""
from __future__ import annotations

import json
import secrets
import time
from typing import TYPE_CHECKING

from . import pools, store
from .store import COORDINATOR

if TYPE_CHECKING:
    from .engine import Engine

NOTES_MAX = 2500   # of each critic, in the prompts

LOOK_AT = (
    ("Is it what was asked for?",
     "Hold what is there now against the goal, part by part. Open it and use it as the user would. What is missing, what was not asked for, "
     "and what would disappoint them?"),
    ("Does it hold up?",
     "Take the claims in the reports and in the forum, and test the ones that matter yourself. What is broken, untested or untrue? "
     "What will break next?"),
    ("Is this the right way to go about it?",
     "Look at the plan, how the work was split, and what it all rests on. Which assumption is wrong or was never checked? Where did effort go "
     "to waste? Is there a simpler way, or a better one that nobody looked at?"),
)

TASK = """The user crashed the party: everybody was stopped where they were. You had no part in the work, and that is why you are asked: go over it with fresh eyes and say plainly what is wrong with it.

YOUR QUESTION: {title}
{look}

Read the forum first (forum_list, forum_read): the plan, the tasks, the reports and what the checkers flagged. Then look at the work itself. {where}{words}

Change nothing. Do not ask the user or the Coordinator anything: say what you could not find out. Two other critics have other questions, so keep to yours.

Your report is notes for the agents who start over after you, and it is put before each of them. At most 300 words, concrete, with file names and what you ran:
- KEEP: what is good and must not be redone.
- WRONG: what is wrong, the worst first, and how you know.
- DO DIFFERENTLY: what they should do instead."""


def is_critic(m) -> bool:
    return bool(m["critic"])


def _note(tx, party_id: str, text: str) -> None:
    tx.conn.execute("INSERT INTO party_events (party_id, text, created_at, quiet) VALUES (?, ?, ?, 0)", (party_id, text, time.time()))


def begin(eng: "Engine", tx, p, words: str) -> None:
    team = [m for m in store.members(tx.conn, p["id"]) if not is_critic(m)]
    stopped = [m for m in team if m["status"] in store.ACTIVE or m["status"] in ("waiting", "stuck")]
    # Critics of an earlier crash that is itself crashed go too.
    for m in store.members(tx.conn, p["id"]):
        if m["status"] in store.ACTIVE or m["status"] in ("waiting", "stuck"):
            eng._stop_member(tx, m)
    eng._silence(tx, p["coordinator_chat"])
    earlier = json.loads(p["crash"])["stopped"] if p["crash"] else []
    names = list(dict.fromkeys(earlier + [m["name"] for m in stopped]))
    store.update(tx.conn, "parties", p["id"], status="running", note="", ended_at=None, nudges=0, review="",
                 turn_limit=max(p["turn_limit"], p["turns"] + store.MORE_TURNS), crash=json.dumps({"stopped": names, "at": time.time()}))
    tx.conn.execute("UPDATE party_members SET fresh = 1 WHERE party_id = ? AND critic = 0 AND chat_id != ''", (p["id"],))
    # Not Engine._event: with no critics made yet, that would find them all finished.
    _note(tx, p["id"], "The user crashed the party: everybody was stopped, you too, and critics went over the work."
          + (f"\nThe user says: {words}" if words else ""))
    loose = [f"{m['name']}: branch {m['branch']}, in {m['workdir']}" for m in team if m["branch"] and not m["merged_at"]]
    where = ("Work that is not in the project's folder yet:\n" + "\n".join(f"- {x}" for x in loose) + "\n") if loose else ""
    pool, given = pools.of(p, "verifier"), []
    taken = {store.plain(m["name"]) for m in store.members(tx.conn, p["id"])}
    n = 0
    for title, look in LOOK_AT:
        n += 1
        while store.plain(f"Critic {n}") in taken:
            n += 1
        name, now = f"Critic {n}", time.time()
        task = TASK.format(title=title, look=look, where=where, words=f"\nThe user says: {words}" if words else "")
        thread = store.post(tx.conn, p["id"], COORDINATOR, "coordinator", "task", title, task, to=name)
        # Spread over the models allowed for a verifier: different eyes.
        model = pools.draw(pool, given) if len(pool) > 1 else None
        given.append(model)
        tx.conn.execute("INSERT INTO party_members (id, party_id, role, name, title, task, agent_key, thread_id, seen_post, model, critic, created_at, updated_at)"
                        " VALUES (?, ?, 'verifier', ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                        (store.new_id("pm_"), p["id"], name, title, task, secrets.token_urlsafe(24), thread, thread, model, now, now))
    tx.fill.add(p["id"])
    store.add_update(tx.conn, p["id"], "You crashed the party, and critics are going over the work",
                     f"Everybody has stopped. {len(LOOK_AT)} critics who had no part in it are looking at what was done. "
                     "Then the agents start again, with a clean head and the critics' notes."
                     + (f"\n\nYou said: {words}" if words else ""), kind="crash")


def over(eng: "Engine", tx, p) -> bool:
    """Called whenever something happened: have the critics finished? Then the coordinator is
    told how to start again (in the same message as their reports)."""
    since = json.loads(p["crash"])["at"]
    critics = [m for m in store.members(tx.conn, p["id"]) if is_critic(m) and m["created_at"] >= since]
    if any(m["status"] in store.ACTIVE or m["status"] in ("waiting", "stuck") for m in critics):
        return False
    notes = "\n\n".join(f"{m['title']}\n{m['report'][:NOTES_MAX]}" for m in critics if m["status"] == "done" and m["report"])
    names = json.loads(p["crash"])["stopped"]
    team = {m["name"]: m for m in store.members(tx.conn, p["id"])}
    lines = "\n".join(f"- {n} ({team[n]['role']}): \"{team[n]['title']}\"" + (", its branch is not merged" if team[n]["branch"] and not team[n]["merged_at"] else "")
                      for n in names if n in team)
    store.update(tx.conn, "parties", p["id"], crash="", review=notes)
    text = ("The critics are done. " + ("Their notes are above, and every agent you start from now on has them too." if notes else
                                        "None of them came back with anything: look at the work yourself before you go on.")
            + "\n\nSTART OVER:\n- Judge the critique. Where it is right, change the plan; where it is wrong, say why. Post the new plan, and "
              "tell the user with update_user what changes because of it.\n")
    text += (f"- These were stopped in the middle of their work:\n{lines}\n  Start each of them again with create_agent and `agent`, with its task "
             "written anew from what the critics found. They begin with a clean head: they remember nothing, but what they had made is still there. "
             "Leave one out only if its work should not go on.\n" if lines else
             "- Nobody was in the middle of anything. Hand out what the critique calls for, or finish if it calls for nothing.\n")
    text += "- The other agents also begin with a clean head if you give them another task."
    _note(tx, p["id"], text)
    store.add_update(tx.conn, p["id"], "The critics are done, and the work starts again",
                     ("The coordinator makes a new plan from their notes, and every agent gets them. What they found is in their posts." if notes else
                      "None of them came back with anything, so the coordinator looks at the work itself.")
                     + (f"\n\nStopped in the middle: {', '.join(names)}." if names else ""), kind="review")
    return True


def clean_head(tx, m) -> bool:
    """An agent from before the crash goes on in a new session; its chat keeps the old transcript."""
    if not m["fresh"]:
        return False
    tx.conn.execute("UPDATE chats SET session_id = NULL WHERE id = ?", (m["chat_id"],))
    tx.conn.execute("UPDATE party_members SET fresh = 0 WHERE id = ?", (m["id"],))
    return True
