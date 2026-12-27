"""Firing the coordinator (parties/fire.py): a new one takes over, and the agents work on."""
import pytest

from conftest import wait_for
from test_parties import Room, plain, room  # noqa: F401


def fire(room, code=200, **body):
    r = room.c.post(f"/parties/{room.id}/fire", json=body)
    assert r.status_code == code, r.text
    return r.json()


def idle(room):
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])


def test_a_new_one_takes_over_and_the_agents_work_on(room):
    room.call("create_agent", role="researcher", title="Dig", task="dig here")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    idle(room)
    old = room.get()["party"]["coordinator_chat"]
    key = room.db("SELECT agent_key k FROM parties WHERE id = ?", room.id)[0]["k"]
    # The old one is in a turn, on the user's words, when it is fired.
    room.c.post(f"/chats/{old}/messages", json={"text": "Use the blue one"})
    wait_for(lambda: room.get()["party"]["coordinator_busy"])
    p = fire(room, model="opus", text="It forgets {things}")
    assert p["coordinator_chat"] != old and p["models"]["coordinator"] == "opus" and p["status"] == "running"
    assert p["headline"].startswith("You fired the coordinator")
    said = room.heard("Coordinator", "You are the new Coordinator")
    assert all(x in said for x in ("It forgets {things}", 'Researcher 1 (researcher): working, "Dig", thread 1', "Use the blue one"))
    assert room.agent("Researcher 1")["status"] == "working"
    assert next(u for u in room.get()["updates"] if u["kind"] == "fire")["body"].endswith("You said: It forgets {things}")
    log = [r for r in room.c.get(f"/parties/{room.id}/models").json() if r["role"] == "coordinator"]
    assert [(r["reason"], r["to_model"]) for r in log][0] == ("fired", "opus") and log[0]["from_model"] == log[1]["to_model"]
    chat = room.db("SELECT model, session_id FROM chats WHERE id = ?", p["coordinator_chat"])[0]
    assert chat["model"] == "opus"
    # The old one is out: its key, and its chat.
    assert room.c.post("/party-agent/list_agents", json={}, headers={"X-Party-Agent": key, "Authorization": ""}).status_code == 401
    assert "fired" in room.c.post(f"/chats/{old}/messages", json={"text": "Hey"}).json()["detail"]
    assert not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", old)
    # The agent's result reaches the new one.
    room.say("coordinator")
    idle(room)
    room.say("member", "It is the cable.")
    room.say("checker", "OK: fair")
    assert "It is the cable." in room.heard("Coordinator", "Researcher 1 finished")
    assert room.c.delete(f"/parties/{room.id}").status_code == 200
    assert not room.db("SELECT 1 FROM chats WHERE id IN (?, ?)", old, p["coordinator_chat"])


def test_the_same_model_and_a_model_that_is_none(room):
    before = room.get()["party"]
    fire(room, code=400, model="m_gone")
    assert room.get()["party"]["coordinator_chat"] == before["coordinator_chat"]
    assert fire(room)["models"] == before["models"]
    assert "nobody has been given a task" in room.heard("Coordinator", "You are the new Coordinator")
    assert room.c.post("/parties/pt_no/fire", json={}).status_code == 404


def test_a_stopped_party_stays_stopped_and_a_stuck_one_goes_on(room):
    room.c.post(f"/parties/{room.id}/stop")
    assert fire(room)["status"] == "stopped"
    chat = room.get()["party"]["coordinator_chat"]
    assert not room.db("SELECT 1 FROM messages WHERE chat_id = ?", chat)
    room.c.post(f"/parties/{room.id}/resume", json={})
    assert "started it again" in room.heard("Coordinator", "You are the new Coordinator")
    wait_for(lambda: chat in room.c.app.state.party.runner._procs)
    room.c.post(f"/chats/{chat}/stop")
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert fire(room)["status"] == "running"
    room.heard("Coordinator", "You are the new Coordinator")


def test_a_turn_being_set_up_when_it_is_fired_does_not_run(room):
    old = room.db("SELECT * FROM chats WHERE id = ?", room.get()["party"]["coordinator_chat"])[0]
    fire(room)
    with pytest.raises(RuntimeError, match="fired"):
        room.c.app.state.party.parties.turn_args(old, "claude")
