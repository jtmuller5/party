"""Agents with a way of working at random (parties/outlooks.py), and a party given more to do."""
from conftest import wait_for
from party_server.parties import outlooks
from test_parties import Room, plain, room  # noqa: F401


def test_each_once_before_any_twice():
    for role, known in outlooks.OUTLOOKS.items():
        taken = []
        for _ in known:
            taken.append(outlooks.draw(role, taken))
        assert sorted(taken) == sorted(known)
        assert outlooks.draw(role, taken) in known


def test_random_agents(env, client, project):
    room = Room(env, client, project, varied=True)
    assert client.get("/parties/defaults").json()["varied"] is True
    assert wait_for(lambda: room.runs("DIFFERENT EYES"))
    said = room.call("create_agent", role="researcher", title="A", task="a")
    room.call("create_agent", role="researcher", title="B", task="b")
    first, second = (room.agent(f"Researcher {n}")["outlook"] for n in (1, 2))
    assert first and second and first != second and f"the {first}" in said
    room.say("coordinator")
    wait_for(lambda: room.runs(f"YOUR WAY OF WORKING: {first}"))
    # Off again: for those made after, and for the next party.
    assert client.patch(f"/parties/{room.id}", json={"varied": False}).json()["varied"] is False
    room.call("create_agent", role="researcher", title="C", task="c")
    assert room.agent("Researcher 3")["outlook"] == "" and room.agent("Researcher 1")["outlook"] == first
    assert client.get("/parties/defaults").json()["varied"] is False


def test_not_unless_asked_for(room):
    room.call("create_agent", role="engineer", title="A", task="a")
    assert room.agent("Engineer 1")["outlook"] == "" and room.get()["party"]["varied"] is False
    assert not room.runs("DIFFERENT EYES")


def test_more_to_do_joins_the_goal(room):
    url = f"/parties/{room.id}/extend"
    assert room.c.post(url, json={"text": " "}).status_code == 400
    assert room.c.post(url, json={"text": "x" * 20_000}).status_code == 400
    assert room.c.post("/parties/pt_no/extend", json={"text": "x"}).status_code == 404
    # While it runs, the coordinator hears of it after its turn.
    goal = room.c.post(url, json={"text": "And what does it cost?"}).json()["goal"]
    assert goal == "Make the thing work\n\nAdded later:\nAnd what does it cost?"
    room.say("coordinator")
    assert "added this to the goal" in room.heard("Coordinator", "And what does it cost?")
    wait_for(lambda: room.runs("Added later:"))
    # One that was finished, or stopped, goes on with it.
    room.call("finish", summary="It works.")
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    assert room.get()["party"]["status"] == "done"
    assert room.c.post(url, json={"text": "Is it safe?"}).json()["status"] == "running"
    assert "reopened" in room.heard("Coordinator", "Is it safe?")
    room.c.post(f"/parties/{room.id}/stop")
    assert room.c.post(url, json={"text": "Is it fast?"}).json()["status"] == "running"
    assert "Is it fast?" in room.heard("Coordinator", "Is it fast?")
