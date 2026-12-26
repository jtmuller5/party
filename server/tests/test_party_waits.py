"""Waiting without holding a place, places that stand empty, and questions that hold nothing up."""
import subprocess
import time

import pytest

from party_server.parties import questions, waits
from test_parties import Room, plain, room  # noqa: F401


@pytest.fixture
def job():
    p = subprocess.Popen(["sleep", "60"])
    yield p
    p.kill()
    p.wait()


def eng(room):
    return room.c.app.state.party.parties


def hand_out(room, who="Researcher 1"):
    room.call("create_agent", role="researcher", title="Render it", task="Render all")
    return room.until(who, "working")


def test_a_wait_gives_the_place_to_another_and_ends_with_the_process(env, client, project, job):
    room = Room(env, client, project, max_agents=1)
    hand_out(room)
    room.say("coordinator")
    room.call("create_agent", role="researcher", title="Next", task="n")
    assert room.agent("Researcher 2")["status"] == "queued"
    turns = room.db("SELECT turns FROM parties")[0]["turns"]
    assert "End your turn" in room.call("wait_for", who="Researcher 1", what="the renders", pid=job.pid)
    room.say("member", "Rendering.")
    a = room.until("Researcher 1", "waiting")
    assert a["waiting_for"] == "the renders"
    room.until("Researcher 2", "working")
    assert room.db("SELECT turns FROM parties")[0]["turns"] <= turns + 1          # the coordinator's alone
    assert not [c for c in room.thread(a["thread_id"])["comments"] if c["kind"] == "result"]
    assert "Researcher 1" in room.call("finish", code=409, summary="x")
    waits.wake(eng(room), time.time())
    assert room.agent("Researcher 1")["status"] == "waiting"
    job.kill()
    job.wait()
    waits.wake(eng(room), time.time())
    assert "(the renders) has ended" in room.heard("Researcher 1", "has ended")
    a = room.agent("Researcher 1")
    assert a["status"] == "working" and a["waiting_for"] == ""


def test_a_wait_for_a_time_and_what_is_refused(room, job):
    hand_out(room)
    call = lambda code=200, **kw: room.call("wait_for", who="Researcher 1", what="eight o'clock", code=code, **kw)  # noqa: E731
    assert "minutes" in call(409)
    assert "from 1 to" in call(409, minutes=5000)
    assert "give a number" in call(409, pid="12")
    gone = subprocess.Popen(["true"])
    gone.wait()
    assert "has ended already" in call(409, pid=gone.pid)
    room.call("wait_for", code=409, what="x", minutes=5)                       # not the coordinator's
    call(minutes=30)
    room.say("member", "Later.")
    room.until("Researcher 1", "waiting")
    waits.wake(eng(room), time.time() + 29 * 60)
    assert room.agent("Researcher 1")["status"] == "waiting"
    waits.wake(eng(room), time.time() + 31 * 60)
    room.heard("Researcher 1", "The time you asked for is up")
    call(minutes=30)
    assert "nothing" in call(minutes=0)
    room.say("member", "It is done.")
    room.until("Researcher 1", "checking")


def test_a_stopped_agent_is_not_woken(room):
    hand_out(room)
    room.call("wait_for", who="Researcher 1", what="x", minutes=5)
    room.say("member", "Later.")
    room.until("Researcher 1", "waiting")
    room.call("stop_agent", agent="Researcher 1")
    waits.wake(eng(room), time.time() + 3600)
    assert room.agent("Researcher 1")["status"] == "stopped"


def test_empty_places_are_asked_about_once(room):
    hand_out(room)
    room.say("coordinator", "Handed out.")
    chat = room.get()["party"]["coordinator_chat"]
    def asked():
        return [m["text"] for m in room.db("SELECT text FROM messages WHERE chat_id = ? AND role = 'user'", chat) if "places stand empty" in m["text"]]
    from conftest import wait_for
    wait_for(lambda: not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", chat))
    waits.spare(eng(room), time.time() + 60)
    assert not asked()
    waits.spare(eng(room), time.time() + 1300)
    assert len(asked()) == 1 and "1 of 4 places are taken: Researcher 1" in asked()[0]
    room.say("coordinator", "Nothing can run beside it.")
    wait_for(lambda: not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", chat))
    waits.spare(eng(room), time.time() + 9000)
    assert len(asked()) == 1
    room.say("member", "Found it.")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK: fine")
    assert "0 of 4 places are taken" in room.heard("Coordinator", "Researcher 1 finished")


def ask(room, who=None, **kw):
    room.call("forum_post", who=who, kind="question", title="Red or blue?", body="b", to="user", **kw)


def test_a_question_does_not_stop_the_party_without_one_more_look(room):
    ask(room)
    room.say("coordinator", "I asked.")
    assert "does not depend on the answers" in room.heard("Coordinator", "Nobody is working")
    room.say("coordinator", "All of it waits.")
    time.sleep(0.4)
    assert room.get()["party"]["status"] == "running"
    assert room.db("SELECT COUNT(*) n FROM messages WHERE role = 'user'")[0]["n"] == 2


def test_a_question_that_holds_nothing_up(room):
    hand_out(room)
    said = ask(room, "Researcher 1", blocking=False)
    q, = room.c.get("/party-questions").json()
    assert q["blocking"] is False and said is None
    questions.remind(eng(room), time.time() + 3 * 3600, 12)
    assert [n["title"] for n in room.db("SELECT title FROM loop_notifications")] == ["Researcher 1 asks"]
    room.say("member", "Done, in blue.")
    room.until("Researcher 1", "checking")                                      # not waiting for the answer
