"""A party given one more question or theme."""
from conftest import wait_for
from test_parties import plain, room  # noqa: F401


def test_more_to_do_joins_the_goal(room):
    url = f"/parties/{room.id}/extend"
    assert room.c.post(url, json={"text": " "}).status_code == 400
    assert room.c.post(url, json={"text": "x" * 20_000}).status_code == 400
    assert room.c.post("/parties/pt_no/extend", json={"text": "x"}).status_code == 404
    # While it runs, the coordinator hears of it after its turn.
    goal = room.c.post(url, json={"text": "And what does it cost?"}).json()["goal"]
    assert room.db("SELECT turn_limit n FROM parties")[0]["n"] == 1300   # more to do, more turns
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
