"""Several models for a role, for the coordinator to choose from (parties/pools.py)."""
from conftest import wait_for
from test_parties import Room, arg, plain, room  # noqa: F401
from test_party_models import GW, ran, served  # noqa: F401


def of(room, who):
    return room.agent(who)["model"]


def test_the_coordinator_chooses(env, client, project):
    room = Room(env, client, project, pools={"researcher": ["opus", "sonnet"], "engineer": ["haiku"]})
    p = room.get()["party"]
    assert p["pools"] == {"engineer": ["haiku"], "researcher": ["opus", "sonnet"], "verifier": [""]}
    assert (p["models"]["researcher"], p["models"]["engineer"]) == ("opus", "haiku")
    argv = " ".join(wait_for(lambda: room.runs("MODELS TO CHOOSE FROM"))[0]["argv"])
    said = argv.split("MODELS TO CHOOSE FROM")[1].split("- Choose by the task")[0]
    assert "- researcher: " in said and "sonnet" in said and "- engineer: " not in said
    got = room.call("create_agent", role="researcher", title="A", task="a", model="Sonnet")
    assert "Researcher 1, on " in got and "onnet" in got
    no = room.call("create_agent", code=409, role="researcher", title="B", task="b", model="haiku")
    assert "not one the user allows for a researcher" in no
    room.say("coordinator")
    room.until("Researcher 1", "working")
    wait_for(lambda: ran(room, "Researcher 1"))
    assert ran(room, "Researcher 1") == ["sonnet"] and of(room, "Researcher 1") == "sonnet"
    # Left out, the one that fewest have.
    room.call("create_agent", role="researcher", title="B", task="b")
    room.until("Researcher 2", "working")
    assert of(room, "Researcher 2") == "opus"
    # The next party starts with the same.
    assert client.get("/parties/defaults").json()["pools"] == {"researcher": ["opus", "sonnet"]}


def test_one_model_leaves_nothing_to_choose(room):
    assert not room.runs("MODELS TO CHOOSE FROM")
    assert "has the task" in room.call("create_agent", role="engineer", title="A", task="a")


def test_your_own_agents(env, client, project):
    ada = client.post("/roster", json={"name": "Ada", "role": "researcher"}).json()["id"]
    max_ = client.post("/roster", json={"name": "Max", "role": "researcher", "model": "haiku"}).json()["id"]
    room = Room(env, client, project, crew=[ada, max_], pools={"researcher": ["opus", "sonnet"]})
    assert "keeps the model" in room.call("create_agent", code=409, agent="Max", title="A", task="a", model="opus")
    room.call("create_agent", agent="Ada", title="A", task="a", model="sonnet")
    room.call("create_agent", agent="Max", title="A", task="a")
    room.say("coordinator")
    room.until("Ada", "working")
    room.until("Max", "working")
    assert (of(room, "Ada"), of(room, "Max")) == ("sonnet", "haiku")


def test_changing_what_is_allowed(env, client, project):
    room = Room(env, client, project, pools={"researcher": ["opus", "sonnet"]})
    for m in ("opus", "sonnet"):
        room.call("create_agent", role="researcher", title=m, task="t", model=m)
    room.say("coordinator")
    room.until("Researcher 2", "working")
    room.until("Researcher 1", "working")
    url = f"/parties/{room.id}"
    client.patch(url, json={"pools": {"researcher": ["haiku", "sonnet"]}})
    assert (of(room, "Researcher 1"), of(room, "Researcher 2")) == ("haiku", "sonnet")
    p = client.patch(url, json={"models": {"researcher": "opus"}}).json()   # one alone, as an older app sends it
    assert p["pools"]["researcher"] == ["opus"] and of(room, "Researcher 2") == "opus"
    for bad in ({"researcher": []}, {"checker": ["haiku"]}, {"engineer": ["m_gone"]}):
        assert client.patch(url, json={"pools": bad}).status_code == 400
        assert client.post("/parties", json={"goal": "g", "project_id": project["id"], "pools": bad}).status_code == 400


def test_one_that_is_off_is_stood_in_for_by_the_others(env, served):
    served.off.add("local:big")
    room = Room(env, served.client, served.project, pools={"researcher": ["local:big", "local:small"]}, models={"checker": "haiku"})
    argv = " ".join(wait_for(lambda: room.runs("MODELS TO CHOOSE FROM"))[0]["argv"])
    assert "Local:Big (`local:big`), off now; Local:Small" in argv
    room.call("create_agent", role="researcher", title="T", task="t", model="Local:Big")
    room.say("coordinator")
    wait_for(lambda: ran(room, "Researcher 1"))
    assert ran(room, "Researcher 1") == ["local:small"]
