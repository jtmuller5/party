"""What the coordinator learns from party to party (parties/memory.py)."""
import pytest

from conftest import wait_for
from test_parties import Room, plain, repo, commit  # noqa: F401


@pytest.fixture
def pair(client):
    return [client.post("/roster", json={"name": n, "role": r}).json() for n, r in (("Ada", "researcher"), ("Max", "verifier"))]


def brief(env, goal="Make the thing work"):
    """What the coordinator of the party with this goal is told."""
    def found():
        return next((a for r in env.runs() for a in r.get("argv", []) if "You are the Coordinator" in a and goal in a), None)
    return wait_for(found)


def test_a_flag_is_gone_through_before_the_end_and_the_next_party_knows(env, client, project, pair):
    ada, max_ = pair
    room = Room(env, client, project, crew=[ada["id"], max_["id"]])
    assert "none yet for this team" in brief(env)
    room.call("create_agent", agent="Ada", title="Look", task="look")
    room.say("coordinator")
    room.say("member", "all fine")
    room.say("checker", "FLAG: nothing was read")
    room.say("member", "read it now")
    room.say("checker", "OK: it did")
    room.until("Ada", "done")
    asked = room.call("finish", summary="Done.")
    assert "Not finished yet" in asked and "Ada's checker flagged \"Look\": nothing was read" in asked
    assert room.get()["party"]["status"] == "running"
    assert "Noted as 1" in room.call("remember", about=["Ada"], note="Ask Ada for the files she read.")
    assert "Noted as 2" in room.call("remember", about=["@max", "Ada"], note="Max starts when Ada is done.")
    assert "Noted as 3" in room.call("remember", note="Small tasks go better.")
    assert "over" not in room.call("finish", summary="Done.")
    assert room.get()["party"]["status"] == "done"

    # Both of them again: everything. One alone: not what is about the two.
    Room(env, client, project, goal="Both again", crew=[ada["id"], max_["id"]])
    both = brief(env, "Both again")
    assert "[1] Ada: Ask Ada for the files she read." in both and "Max starts when" in both and "[3] In general: Small" in both
    assert "Ada, researcher (1 tasks passed, flagged 1 times)" in both
    Room(env, client, project, goal="Ada alone", crew=[ada["id"]])
    alone = brief(env, "Ada alone")
    assert "[1] Ada" in alone and "Max starts when" not in alone


def test_notes_are_kept_short_true_and_about_those_who_come_back(env, client, project, pair):
    room = Room(env, client, project, crew=[pair[0]["id"]])
    room.call("create_agent", role="engineer", title="A", task="a")
    assert "does not come back" in room.call("remember", code=409, about=["Engineer 1"], note="x")
    assert "no agent called" in room.call("remember", code=409, about=["Max"], note="x")
    assert "400 characters" in room.call("remember", code=409, note="x" * 401)
    for i in range(6):
        room.call("remember", about="Ada", note=f"note {i}")
    assert "note 0" in room.call("remember", code=409, about=["Ada"], note="one more")
    assert "now says" in room.call("remember", about=["Ada"], note="better", replaces=1)
    room.call("forget", note=2)
    assert "no note 2" in room.call("forget", code=409, note=2)
    assert "no such tool" in room.call("remember", who="Engineer 1", code=409, note="x")
    assert sorted(n["text"] for n in client.get("/party-memories").json()) == ["better", "note 2", "note 3", "note 4", "note 5"]


def test_what_counts_as_an_issue(env, client, project, pair):
    room = Room(env, client, project, crew=[p["id"] for p in pair])
    room.call("create_agent", agent="Ada", title="A", task="a")
    room.until("Ada", "working")
    room.c.post(f"/parties/{room.id}/threads", json={"body": "@Ada you forgot the tests again"})
    room.call("stop_agent", agent="Ada")
    asked = room.call("finish", summary="x")
    assert "you forgot the tests again" in asked and "You stopped Ada" in asked
    room.call("finish", summary="x")
    assert room.get()["party"]["status"] == "done"


def test_the_users_side(client, pair):
    ada, max_ = pair
    n = client.post("/party-memories", json={"text": " Ask   her twice. ", "about": [ada["id"]]}).json()
    assert (n["text"], n["about"], n["party_id"]) == ("Ask her twice.", [ada["id"]], "")
    client.post("/party-memories", json={"text": "Keep it short."})
    assert [x["text"] for x in client.get(f"/party-memories?agent={ada['id']}").json()] == ["Ask her twice."]
    assert client.patch(f"/party-memories/{n['id']}", json={"text": "Ask her once."}).json()["text"] == "Ask her once."
    assert client.patch(f"/party-memories/{n['id']}", json={"text": " "}).status_code == 400
    assert client.post("/party-memories", json={"text": "x", "about": ["pa_no"]}).status_code == 404
    client.delete(f"/roster/{ada['id']}")   # its notes go with it
    left = client.get("/party-memories").json()
    assert [x["text"] for x in left] == ["Keep it short."]
    assert client.delete(f"/party-memories/{left[0]['id']}").status_code == 204
    assert client.delete(f"/party-memories/{left[0]['id']}").status_code == 404
