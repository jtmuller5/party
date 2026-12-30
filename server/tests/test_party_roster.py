"""The user's own agents (parties/roster.py): made, picked for a party, tagged, levelled up."""
import json

import pytest

from conftest import wait_for
from test_parties import Room, plain, room  # noqa: F401


@pytest.fixture
def ada(client):
    r = client.post("/roster", json={"name": "Ada", "role": "researcher", "prompt": "Quote your sources."})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_roster(client, ada):
    assert (ada["level"], ada["xp"], ada["tasks"], ada["parties"], ada["working"]) == (1, 0, 0, 0, False)
    for name, code in (("ada", 409), ("Engineer 2", 400), ("Coordinator", 400), ("", 400), ("@x", 400), ("x" * 25, 400)):
        assert client.post("/roster", json={"name": name, "role": "engineer"}).status_code == code, name
    assert client.post("/roster", json={"name": "Bob", "role": "cook"}).status_code == 400
    assert client.post("/roster", json={"name": "Bob", "role": "engineer", "model": "m_nope"}).status_code == 400
    new = client.patch(f"/roster/{ada['id']}", json={"name": "Ada Two", "prompt": "Be brief."}).json()
    assert (new["name"], new["prompt"], new["role"]) == ("Ada Two", "Be brief.", "researcher")
    blue = {"shape": "cube", "color": "#3b6fc4"}
    look = {"body": blue, "arms": {"shape": "ball", "color": "#e0a030"}, "head": blue, "face": "happy"}
    assert ada["look"] is None and client.patch(f"/roster/{ada['id']}", json={"look": look}).json()["look"] == look
    for bad in ({**look, "body": {"shape": "cube", "color": "red"}}, {**look, "face": "<svg>"}, {"face": "happy"}):
        assert client.patch(f"/roster/{ada['id']}", json={"look": bad}).status_code == 422
    assert client.delete(f"/roster/{ada['id']}").status_code == 204
    assert client.get("/roster").json() == []
    assert client.post("/roster", json={"name": "Ada Two", "role": "engineer"}).status_code == 200   # the name is free


def test_picked_told_to_the_coordinator_and_given_a_task(env, client, project, ada):
    room = Room(env, client, project, crew=[ada["id"]])
    assert client.get("/parties/defaults").json()["crew"] == [ada["id"]]
    assert room.agent("Ada")["look"] is None and room.agent("Ada")["roster_id"] == ada["id"]
    assert room.agent("Ada")["status"] == "idle" and room.agent("Ada")["level"] == 1
    argv = " ".join(wait_for(lambda: room.runs("THE USER'S OWN AGENTS"))[0]["argv"])
    assert "- Ada, researcher: Quote your sources." in argv
    assert "no task yet" in room.call("message_agent", code=409, agent="Ada", message="hi")
    assert "Ada has the task" in room.call("create_agent", agent="ada", title="A", task="look around")
    assert "Researcher 1" in room.call("create_agent", role="researcher", title="B", task="b")
    assert "busy" in room.call("create_agent", code=409, agent="Ada", title="C", task="c")
    room.say("coordinator")
    room.until("Ada", "working")
    wait_for(lambda: room.runs("You are Ada"))
    assert any("HOW THE USER WANTS YOU TO WORK" in a and "Quote your sources." in a for r in room.runs("You are Ada") for a in r["argv"])


def test_it_levels_up_and_takes_another_task(env, client, project, ada):
    room = Room(env, client, project, crew=[ada["id"]])
    room.call("create_agent", agent="Ada", title="A", task="a")
    room.say("coordinator")
    room.say("member", "found it")
    room.say("checker", "OK: fine")
    room.until("Ada", "done")
    now = client.get("/roster").json()[0]
    assert (now["xp"], now["level"], now["tasks"], now["parties"]) == (4, 2, 1, 1)   # a turn, and a check passed
    first = room.agent("Ada")
    room.call("create_agent", agent="Ada", title="B", task="b")
    room.heard("Ada", "Your task: B")
    second = room.agent("Ada")
    assert second["chat_id"] == first["chat_id"] and second["thread_id"] != first["thread_id"]


def test_tagging_one_with_nothing_to_do_gives_it_that(env, client, project, ada):
    room = Room(env, client, project, crew=[ada["id"]])
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"] or True)
    room.c.post(f"/parties/{room.id}/threads", json={"body": "@Ada what is the capital of Peru?"})
    room.until("Ada", "working")
    assert "capital of Peru" in room.heard("Ada", "Your report answers the user, in thread 1")
    assert [t["agent"] for t in room.get()["threads"]] == ["Ada"]   # the user's own thread, and no other
    chat = room.get()["party"]["coordinator_chat"]
    assert not room.db("SELECT id FROM messages WHERE chat_id = ? AND text LIKE '%Peru%'", chat)
    room.say("member", "Lima.")
    room.until("Ada", "checking")
    assert [c["body"] for c in room.thread(1)["comments"]] == ["Lima."]


def test_a_longer_name_is_not_also_the_shorter(env, client, project, ada):
    two = client.post("/roster", json={"name": "Ada Two", "role": "verifier"}).json()
    room = Room(env, client, project, crew=[ada["id"], two["id"]])
    room.c.post(f"/parties/{room.id}/threads", json={"body": "@Ada Two look"})
    room.until("Ada Two", "working")
    assert room.agent("Ada")["status"] == "idle"


def test_brought_in_later_with_its_own_model(env, client, project, room):
    bob = client.post("/roster", json={"name": "Bob", "role": "verifier", "model": "haiku"}).json()
    assert client.post(f"/parties/{room.id}/crew", json={"agent": bob["id"]}).status_code == 200
    assert client.post(f"/parties/{room.id}/crew", json={"agent": bob["id"]}).status_code == 409
    assert client.post(f"/parties/{room.id}/crew", json={"agent": "pa_no"}).status_code == 404
    room.call("create_agent", agent="Bob", title="A", task="a")
    room.until("Bob", "working")
    chat = room.agent("Bob")["chat_id"]
    client.patch(f"/parties/{room.id}", json={"models": {"verifier": "sonnet"}})
    assert client.get(f"/chats/{chat}").json()["chat"]["model"] == "haiku"
    assert json.loads(room.db("SELECT models FROM parties WHERE id = ?", room.id)[0]["models"])["verifier"] == "sonnet"


def test_drafted_from_a_description(env, monkeypatch):
    from party_server import competition_draft
    client, asked = env.client(gateway="http://gateway"), []
    client.post("/roster", json={"name": "Ada", "role": "researcher"})

    def ask(gateway, model, messages, app):
        asked.append(messages)
        if len(asked) == 1:
            raise OSError("down")
        return 'Here:\n```json\n{"name": "Ada", "role": "Verifier", "prompt": " You try to break it. "}\n```'
    monkeypatch.setattr(competition_draft, "ask", ask)
    assert client.post("/roster/draft", json={"text": "  "}).status_code == 400
    got = client.post("/roster/draft", json={"text": "someone who breaks things"}).json()
    assert got == {"name": "Scout", "role": "verifier", "prompt": "You try to break it.", "tags": [], "voice": ""}   # Ada is taken
    assert "taken: Ada" in asked[1][0]["content"] and asked[1][1]["content"] == "someone who breaks things"
    assert len(client.get("/roster").json()) == 1   # nothing saved
    monkeypatch.setattr(competition_draft, "ask", lambda *a, **k: "I cannot")
    assert client.post("/roster/draft", json={"text": "x"}).status_code == 502


def test_groups(client, ada):
    bob = client.post("/roster", json={"name": "Bob", "role": "engineer"}).json()
    both = [bob["id"], ada["id"]]
    g = client.post("/party-groups", json={"name": " App  crew ", "agents": both + both}).json()
    assert (g["name"], g["agents"]) == ("App crew", both)
    for body, code in (({"name": "app crew", "agents": both}, 409), ({"name": " ", "agents": both}, 400),
                       ({"name": "x", "agents": []}, 400), ({"name": "x", "agents": ["pa_no"]}, 404)):
        assert client.post("/party-groups", json=body).status_code == code, body
    assert client.patch(f"/party-groups/{g['id']}", json={"name": "APP crew"}).json()["name"] == "APP crew"
    client.delete(f"/roster/{bob['id']}")
    assert client.get("/party-groups").json()[0]["agents"] == [ada["id"]]   # a retired one is not offered
    assert client.delete(f"/party-groups/{g['id']}").status_code == 204
    assert client.get("/party-groups").json() == [] and len(client.get("/roster").json()) == 1
    assert client.patch(f"/party-groups/{g['id']}", json={"name": "x"}).status_code == 404


def test_agents_at_once_is_remembered(env, client, project):
    last = lambda: client.get("/parties/defaults").json()["max_agents"]   # noqa: E731
    assert last() == 4
    room = Room(env, client, project, max_agents=8)
    assert last() == 8
    client.patch(f"/parties/{room.id}", json={"max_agents": 2})
    assert last() == 2 and Room(env, client, project).get()["party"]["max_agents"] == 2


def test_one_the_coordinator_made_is_kept(env, client, project, monkeypatch):
    room = Room(env, client, project)
    room.call("create_agent", role="researcher", title="Roads", task="Find out who mends the roads")
    room.call("create_agent", role="researcher", title="Law", task="Find the law")
    room.until("Researcher 1", "working")
    room.call("forum_post", who="Researcher 1", kind="question", title="Which country?", body="?", to="user")
    m = room.agent("Researcher 1")
    url = f"/parties/{room.id}/agents/{m['id']}/keep"
    assert client.post(url, json={"name": "Researcher 9", "role": "researcher"}).status_code == 400
    got = client.post(url, json={"name": "Rae", "role": "researcher", "prompt": "You name your sources."})
    assert got.status_code == 200 and got.json()["parties"] == 1 and got.json()["working"]
    a = room.agent("Rae")
    assert (a["id"], a["roster_id"], a["status"], a["level"]) == (m["id"], got.json()["id"], "working", 1)
    assert room.agent("Researcher 1") == {} and [q["author"] for q in room.get()["questions"]] == ["Rae"]
    assert client.post(url, json={"name": "Rex", "role": "researcher"}).status_code == 409
    # Its old name still finds it, and nobody else gets that name.
    assert "Told Rae" in room.call("message_agent", agent="Researcher 1", message="Go on")
    assert "Researcher 3" in room.call("create_agent", role="researcher", title="T", task="t")
    n = room.thread(a["thread_id"])["thread"]["id"]
    room.call("forum_comment", thread=n, body="@Researcher 1 and @Rae: look")
    assert [x["name"] for x in client.get("/roster").json()] == ["Rae"]


def test_a_draft_from_what_an_agent_did(env, project, monkeypatch):
    client, asked = env.client(gateway="http://gateway"), []
    room = Room(env, client, client.post("/projects", json={"name": "Q", "path": str(env.project_dir), "kind": "app"}).json()
                if not client.get("/projects").json() else client.get("/projects").json()[0])
    room.call("create_agent", role="verifier", title="Try the form", task="Send it empty")
    from party_server.parties import roster
    monkeypatch.setattr(roster.competition_draft, "ask", lambda g, model, messages, app: asked.append(messages[1]["content"])
                        or '{"name": "Vic", "role": "engineer", "prompt": "You try the odd cases."}')
    m = room.agent("Verifier 1")
    got = client.post(f"/parties/{room.id}/agents/{m['id']}/draft").json()
    assert got == {"name": "Vic", "role": "verifier", "prompt": "You try the odd cases.", "tags": [], "voice": ""}
    assert "Send it empty" in asked[0] and client.get("/roster").json() == []


def test_tags_find_it_by_specialty_or_stack(env, client, project, ada):
    assert ada["tags"] == []
    tag = lambda tags: client.patch(f"/roster/{ada['id']}", json={"tags": tags})   # noqa: E731
    assert tag(["#React Native", " react  native ", "", "C#"]).json()["tags"] == ["React Native", "C#"]
    assert client.patch(f"/roster/{ada['id']}", json={"name": "Ada"}).json()["tags"] == ["React Native", "C#"]   # left alone
    bob = client.post("/roster", json={"name": "Bob", "role": "engineer", "tags": ["REACT NATIVE", "testing"]}).json()
    assert bob["tags"] == ["React Native", "testing"]   # spelled as on the others
    assert tag(["x" * 25]).status_code == 400 and tag([str(n) for n in range(9)]).status_code == 400
    room = Room(env, client, project, crew=[ada["id"]])
    assert "- Ada, researcher [React Native, C#]: Quote your sources." in " ".join(wait_for(lambda: room.runs("THE USER'S OWN AGENTS"))[0]["argv"])


def test_a_draft_comes_with_tags(client, ada):
    from party_server.parties import roster
    client.patch(f"/roster/{ada['id']}", json={"tags": ["Flutter"]})
    with client.app.state.party.conn() as conn:
        got = roster.read_draft(conn, json.dumps({"name": "Pip", "role": "engineer", "prompt": "You build.", "tags": ["flutter", 3, "x" * 40, "speed"]}))
        assert got["tags"] == ["Flutter", "speed"]
        assert roster.read_draft(conn, '{"name": "Pip", "prompt": "You build.", "tags": null}')["tags"] == []


def test_pinned_to_projects(client, project, ada):
    pid = project["id"] if isinstance(project, dict) else project
    assert ada["pins"] == []
    assert client.patch(f"/roster/{ada['id']}", json={"pins": [pid, pid]}).json()["pins"] == [pid]
    assert client.patch(f"/roster/{ada['id']}", json={"pins": ["p_no"]}).status_code == 400
    assert client.post(f"/roster/{ada['id']}/duplicate", json={}).json()["pins"] == []   # its double is for something else
    assert client.post("/roster", json={"name": "Bob", "role": "engineer", "pins": [pid]}).json()["pins"] == [pid]
    with client.app.state.party.conn() as conn:
        conn.execute("UPDATE party_roster SET pins = '[\"p_gone\"]' WHERE id = ?", (ada["id"],))
        conn.commit()
    assert next(a for a in client.get("/roster").json() if a["id"] == ada["id"])["pins"] == []


def test_what_each_is_doing(env, client, project, ada):
    assert (ada["now"], ada["last"]) == ([], None)
    room = Room(env, client, project, crew=[ada["id"]])
    room.call("create_agent", agent="Ada", title="Look around", task="a")
    room.say("coordinator")
    room.until("Ada", "working")
    a = client.get("/roster").json()[0]
    assert a["last"] is None and [(j["title"], j["status"], j["party_id"]) for j in a["now"]] == [("Look around", "working", room.id)]
    assert a["now"][0]["chat_id"] == room.agent("Ada")["chat_id"] != ""
    room.say("member", "found it")
    room.say("checker", "OK: fine")
    room.until("Ada", "done")
    a = client.get("/roster").json()[0]
    assert a["now"] == [] and (a["last"]["title"], a["last"]["status"]) == ("Look around", "done")
