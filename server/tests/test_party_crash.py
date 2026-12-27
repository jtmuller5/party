"""Crashing a party (parties/crash.py): all stop, critics go over the work, all start again."""
from conftest import wait_for
from test_parties import Room, plain, room  # noqa: F401


def critics(room):
    return [a for a in room.get()["agents"] if a["name"].startswith("Critic")]


def crash(room, text=""):
    r = room.c.post(f"/parties/{room.id}/crash", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def review(room, *reports):
    """Each critic's turn, and its check."""
    for i, text in enumerate(reports, 1):
        room.until(f"Critic {i}", "working")
    for text in reports:
        room.say("member", text)
    for _ in reports:
        room.say("checker", "OK: fair")
    for i in range(1, len(reports) + 1):
        room.until(f"Critic {i}", "done")


def test_nothing_to_crash(room):
    assert room.c.post(f"/parties/{room.id}/crash", json={}).status_code == 409
    assert room.c.post("/parties/pt_no/crash", json={}).status_code == 404


def test_all_stop_are_reviewed_and_start_again(room):
    room.call("create_agent", role="researcher", title="Dig", task="dig here")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT session_id s FROM chats WHERE id = ?", chat)[0]["s"])
    p = crash(room, "It is too slow")
    assert p["crashing"] is True and p["status"] == "running" and p["critics"] == {"of": 3, "done": 0}
    assert (room.get()["updates"][0]["kind"], "You said: It is too slow" in room.get()["updates"][0]["body"]) == ("crash", True)
    assert room.agent("Researcher 1")["status"] == "stopped"
    assert [a["name"] for a in critics(room)] == ["Critic 1", "Critic 2", "Critic 3"]
    assert all("It is too slow" in a["task"] for a in critics(room))
    # Meanwhile nobody else starts, not even when the user writes to one.
    assert "critics are going over" in room.call("create_agent", code=409, role="engineer", title="x", task="x")
    room.c.post(f"/parties/{room.id}/threads/{room.agent('Researcher 1')['thread_id']}/comments", json={"body": "Also look left"})
    assert room.agent("Researcher 1")["status"] == "stopped"
    review(room, "WRONG: one", "WRONG: two", "WRONG: three")
    said = room.heard("Coordinator", "START OVER")
    assert all(x in said for x in ("The user crashed the party", "It is too slow", "WRONG: one", "WRONG: three", "Also look left",
                                   '- Researcher 1 (researcher): "Dig"'))
    assert said.index("WRONG: one") < said.index("START OVER")
    p = room.get()["party"]
    assert p["crashing"] is False and p["status"] == "running" and p["critics"] is None
    u = next(u for u in room.get()["updates"] if u["kind"] == "review")
    assert u["headline"] == "The critics are done, and the work starts again" and "Researcher 1" in u["body"]
    # It starts again: the same agent and chat, a new session, the notes before it.
    n = len(room.runs("You are Researcher 1"))
    room.call("create_agent", agent="Researcher 1", title="Dig better", task="dig there")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    wait_for(lambda: len(room.runs("You are Researcher 1")) > n)
    run = room.runs("You are Researcher 1")[-1]["argv"]
    assert "--resume" not in run and any("WHAT THE CRITICS FOUND" in a and "WRONG: two" in a for a in run)
    assert room.agent("Researcher 1")["chat_id"] == chat
    assert "clean head" in room.heard("Researcher 1", "Your task: Dig better")
    # Critics do not count among the verifiers.
    room.call("create_agent", role="verifier", title="t", task="t")
    assert room.agent("Verifier 1")


def test_a_finished_party_and_a_second_crash(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.call("stop_agent", agent="Researcher 1")
    room.call("finish", summary="ok")
    room.call("finish", summary="ok")
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    crash(room)
    room.until("Critic 1", "working")
    crash(room, "again")   # over the first: its critics stop, three more come
    assert [a["status"] for a in critics(room)][:3] == ["stopped"] * 3 and len(critics(room)) == 6
    for a in critics(room)[3:]:
        assert room.c.post(f"/parties/{room.id}/agents/{a['id']}/stop").status_code == 200
    said = room.heard("Coordinator", "START OVER")
    assert "None of them came back" in said and "Nobody was in the middle" in said


def test_stop_ends_it(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    crash(room)
    assert room.c.post(f"/parties/{room.id}/stop").json()["crashing"] is False
    assert all(a["status"] == "stopped" for a in room.get()["agents"])
    room.c.post(f"/parties/{room.id}/resume", json={})
    assert "started it again" in room.heard("Coordinator", "started it again")


def test_critics_are_spread_over_the_models_allowed(env, client, project):
    room = Room(env, client, project, pools={"verifier": ["opus", "sonnet", "haiku"]})
    room.call("create_agent", role="engineer", title="A", task="a")
    crash(room)
    for i in (1, 2, 3):
        room.until(f"Critic {i}", "working")
    assert {a["model"] for a in critics(room)} == {"opus", "sonnet", "haiku"}
