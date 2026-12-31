"""Knowing when to stop: two checks for what may ship, nothing new late, waits for what others hold."""
import time

from conftest import wait_for
from party_server.parties import limits, waits
from test_parties import plain, room  # noqa: F401


def eng(room):
    return room.c.app.state.party.parties


def coordinator_heard(room, text):
    chat = room.get()["party"]["coordinator_chat"]
    return [m["text"] for m in room.db("SELECT text FROM messages WHERE chat_id = ? AND role = 'user'", chat) if text in m["text"]] + [
        e["text"] for e in room.db("SELECT text FROM party_events") if text in e["text"]]


def test_what_may_ship_is_checked_twice(room):
    make = lambda code=200, **kw: room.call("create_agent", code=code, **{"role": "verifier", "title": "Check", "task": "t", **kw})  # noqa: E731
    make(ships="the quick voice")
    task = room.db("SELECT task FROM party_members")[0]["task"]
    assert "number 1 of at most 2" in task and "better than what the user has today" in task
    make(409, role="engineer", ships="the quick voice")
    room.call("message_agent", agent="Verifier 1", message="Once more", ships="The quick voice.")   # the same thing, said a little differently
    assert "number 2 of at most 2" in room.heard("Verifier 1", "Once more")
    said = make(409, ships="the quick voice")
    assert "has had its 2 checks" in said and "drop it" in said
    assert len(room.get()["agents"]) == 1
    make()                                                       # any other check
    make(ships="the thermostat")                                 # another thing has its own two
    make(ships="the quick voice", user_wants_more=True)          # the user's word
    room.c.post(f"/parties/{room.id}/extend", json={"text": "And faster"})
    make(ships="the quick voice")


def test_late_in_a_party_nothing_new_is_started_without_the_user(room):
    room.call("create_agent", role="researcher", title="T", task="t")
    room.until("Researcher 1", "working")
    p = lambda: room.db("SELECT * FROM parties")[0]              # noqa: E731
    assert limits.late(p()) == ""
    with eng(room)._tx() as tx:
        tx.conn.execute("UPDATE parties SET created_at = created_at - ?", (limits.LATE + 60,))
    room.say("coordinator")
    room.say("member", "Found it.")
    assert "going for 3 hours" in room.heard("Coordinator", "Researcher 1 finished")
    room.c.post(f"/parties/{room.id}/extend", json={"text": "And faster"})
    assert limits.late(p()) == ""


def test_a_long_wait_for_what_others_hold_is_told_once(room):
    room.call("create_agent", role="engineer", title="Measure", task="t")
    room.until("Engineer 1", "working")
    room.say("coordinator")
    wait = lambda **kw: room.call("wait_for", who="Engineer 1", what="25 GB on the card", minutes=10, **kw)  # noqa: E731
    now = time.time()
    wait(in_use=True)
    room.say("member", "Later.")
    room.until("Engineer 1", "waiting")
    limits.held(eng(room), now + 14 * 60)
    assert not coordinator_heard(room, "that is in use")
    waits.wake(eng(room), now + 11 * 60)                         # woken in between, and it waits again: one wait
    room.until("Engineer 1", "working")
    wait(in_use=True)
    room.say("member", "Still later.")
    room.until("Engineer 1", "waiting")
    limits.held(eng(room), now + 16 * 60)
    limits.held(eng(room), now + 40 * 60)
    told, = coordinator_heard(room, "that is in use")
    assert "Engineer 1 has waited 1" in told and "minutes for something" in told and "25 GB on the card" in told


def test_an_ordinary_wait_is_nobodys_news(room):
    room.call("create_agent", role="engineer", title="Measure", task="t")
    room.until("Engineer 1", "working")
    room.call("wait_for", who="Engineer 1", what="the memory", minutes=10, in_use=True)
    room.call("wait_for", who="Engineer 1", what="the bench", minutes=100)
    room.say("member", "Later.")
    room.until("Engineer 1", "waiting")
    limits.held(eng(room), time.time() + 60 * 60)
    assert not coordinator_heard(room, "that is in use")


def test_the_agents_are_told_the_rules(room):
    room.call("create_agent", role="verifier", title="Check", task="t")
    room.until("Verifier 1", "working")
    lead = str(wait_for(lambda: room.runs("You are the Coordinator"))[0]["argv"])
    member = str(wait_for(lambda: room.runs("You are Verifier 1"))[0]["argv"])
    assert "KNOWING WHEN TO STOP" in lead and "in proportion to what could go wrong" in member and "in_use" in member
