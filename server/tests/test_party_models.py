"""A model that is off, or goes off: not offered as if it worked, and stood in for in a party."""
import pytest

from conftest import wait_for
from party_server import gateway, models
from test_parties import Room, arg, plain  # noqa: F401

GW = "http://gateway.test"


@pytest.fixture
def served(env, monkeypatch):
    """A server with a gateway of two local models. `off` names those not being served, `dead`
    those that are listed and do not answer."""
    class State:
        off, dead = set(), set()

    def get(url, timeout=4):
        return {"models": [{"id": i, "label": i.title(), "kind": "openai", "provider": "local"} | (
            {"unavailable": "Not being served"} if i in State.off else {}) for i in ("local:big", "local:small")]}

    monkeypatch.setattr(gateway, "_get", get)
    monkeypatch.setattr(gateway, "report", lambda *a, **k: None)
    monkeypatch.setattr(models, "probe", lambda url, name, key, timeout=20: {"ok": name not in State.dead, "detail": "502: gone"})
    gateway._cache.clear()
    State.client = env.client(gateway=GW)
    State.project = State.client.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()
    yield State
    gateway._cache.clear()


def ran(room, who):
    return [arg(r, "--model") if "--model" in r["argv"] else "" for r in room.runs(f"You are {who}")]


def test_the_list_says_which_are_off(served):
    served.off.add("local:big")
    got = {m["id"]: m.get("unavailable") for m in served.client.get("/models").json()["models"]}
    assert got["gw:local:big"] == "Not being served" and got["gw:local:small"] is None and got["opus"] is None


def test_one_added_here_is_asked_what_it_serves(served, monkeypatch):
    c = served.client
    mine = c.post("/models", json={"label": "Mine", "name": "m1", "base_url": "http://127.0.0.1:9"}).json()
    models._served.clear()
    row = next(m for m in c.get("/models").json()["models"] if m["id"] == mine["id"])
    assert row["unavailable"] == "Its server does not answer"


def test_an_agent_whose_model_is_off_runs_on_the_partys(env, served):
    served.off.add("local:big")
    c = served.client
    ada = c.post("/roster", json={"name": "Ada", "role": "researcher", "model": "local:big"}).json()
    room = Room(env, c, served.project, models={"researcher": "local:small", "checker": "haiku"}, crew=[ada["id"]])
    room.call("create_agent", agent="Ada", title="T", task="t")
    wait_for(lambda: ran(room, "Ada"))
    assert ran(room, "Ada") == ["local:small"]
    a = room.agent("Ada")
    assert a["model"] == "local:big" and a["runs_on"] == "local:small"
    assert a["model_note"] == "Local:Big is off, so it runs on Local:Small until that is back."
    said = room.thread(a["thread_id"])["comments"][0]
    assert said["author"] == "Party" and "Why: Not being served" in said["body"]
    # It is back: so is Ada's own model, and the note goes.
    served.off.clear()
    gateway._cache.clear()
    room.say("member", "r")
    room.say("checker", "OK: fine")
    room.until("Ada", "done")
    room.call("message_agent", agent="Ada", message="More")
    wait_for(lambda: len(ran(room, "Ada")) == 2)
    # Both are on record, and the feed does not speak of agents' models.
    log = [r for r in c.get(f"/parties/{room.id}/models").json() if r["who"] == "Ada"]
    assert [(r["reason"], r["from_name"], r["to_name"], r["turns"]) for r in log] == [("back", "Local:Small", "Local:Big", 0), ("start", "", "Local:Small", 1)]
    assert (log[1]["own_model"], log[1]["why"], log[1]["roster_id"]) == ("local:big", "Not being served", ada["id"])
    assert not [u for u in room.get()["updates"] if u["kind"]]
    assert ran(room, "Ada")[1] == "local:big" and room.agent("Ada")["model_note"] == "" and room.agent("Ada")["runs_on"] == "local:big"


def test_the_coordinators_own(env, served):
    served.off.add("local:big")
    room = Room(env, served.client, served.project, models={"coordinator": "local:big"})
    wait_for(lambda: ran(room, "the Coordinator"))
    assert ran(room, "the Coordinator") != ["local:big"]
    assert "Local:Big is off" in room.get()["party"]["model_note"]
    assert room.get()["party"]["coordinator_runs_on"] != "local:big"
    assert [n["title"] for n in room.db("SELECT title FROM loop_notifications")] == ["The coordinator's model is off"]


def test_the_coordinators_changes_are_told_and_on_record(env, served):
    c = served.client
    room = Room(env, c, served.project, models={"coordinator": "local:big"})
    room.call("create_agent", role="researcher", title="T", task="t")   # somebody is at work, so nothing nudges it
    wait_for(lambda: ran(room, "the Coordinator"))
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    assert c.patch(f"/parties/{room.id}", json={"models": {"coordinator": "local:small"}}).status_code == 200
    chat = room.get()["party"]["coordinator_chat"]
    ask = lambda: c.post(f"/chats/{chat}/messages", json={"text": "And?"})   # noqa: E731
    for n, off in ((2, set()), (3, {"local:small"}), (4, set())):
        served.off.clear()
        served.off.update(off)
        gateway._cache.clear()
        ask()
        wait_for(lambda: len(ran(room, "the Coordinator")) == n)
        room.say("coordinator")
        wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    log = c.get(f"/parties/{room.id}/models").json()
    assert [r["reason"] for r in log if r["role"] == "coordinator"] == ["back", "off", "picked", "start"]
    assert all(r["turns"] == 1 for r in log if r["role"] == "coordinator")
    told = [u["headline"] for u in room.get()["updates"] if u["kind"] == "model"]
    assert told[0] == "The coordinator is back on Local:Small" and told[2] == "The coordinator runs on Local:Small now"
    assert told[1].endswith("for now") and len(told) == 3
    assert "coordinator is back" not in room.get()["party"]["headline"]   # that stays the coordinator's own news
    assert c.delete(f"/parties/{room.id}").status_code == 200 and not room.db("SELECT 1 FROM party_model_changes")
    assert c.get(f"/parties/{room.id}/models").status_code == 404


def test_one_that_goes_in_the_middle_of_a_turn(env, served):
    room = Room(env, served.client, served.project, models={"researcher": "local:big", "checker": "haiku"})
    eng = served.client.app.state.party.parties
    room.call("create_agent", role="researcher", title="T", task="t")
    room.until("Researcher 1", "working")
    wait_for(lambda: ran(room, "Researcher 1"))
    chat = room.agent("Researcher 1")["chat_id"]
    assert eng._went_away(chat) is False            # it failed for another reason
    served.dead.add("local:big")
    assert eng._went_away(chat) is True
    with served.client.app.state.party.conn() as conn:
        msg = conn.execute("SELECT * FROM messages WHERE chat_id = ? AND role = 'user'", (chat,)).fetchone()
        conn.execute("UPDATE messages SET pending = 0 WHERE id = ?", (msg["id"],))   # as its turn's end leaves it
        conn.commit()
    eng.after_turn(chat, msg, None, "502")
    assert room.agent("Researcher 1")["status"] == "working"      # not "failed"
    assert "Your task: T" in room.heard("Researcher 1", "went away in the middle of your turn")
    with served.client.app.state.party.conn() as conn:
        row = conn.execute("SELECT * FROM chats WHERE id = ?", (chat,)).fetchone()
        assert eng.stand_in(row, "local:big") != "local:big"
        # With nothing else to go on with, the turn fails and says why.
        eng._down.update({x: eng._down["local:big"] for x in eng._choices(conn, row, "local:big")})
        assert eng.stand_in(row, "local:big") == "local:big" and eng._went_away(chat) is False
