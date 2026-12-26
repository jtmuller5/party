"""What the user's agents learn (parties/learn.py): skills, notes, and the retro after a party."""
import json
import time
from pathlib import Path

import pytest

from conftest import wait_for
from party_server.parties import learn
from test_parties import Room, arg, plain  # noqa: F401

BODY = "1. Copy each figure from the output.\n2. Run the check twice."


@pytest.fixture
def ada(client):
    return client.post("/roster", json={"name": "Ada", "role": "researcher", "prompt": "You quote."}).json()


def learned(client, a):
    return client.get(f"/roster/{a['id']}/learned").json()


def test_skills_by_hand_and_their_versions(client, ada):
    url = f"/roster/{ada['id']}/skills"
    s = client.post(url, json={"name": "Careful numbers", "description": "Before you report\n a figure.", "body": BODY}).json()
    assert (s["name"], s["description"], s["by"], s["version"]) == ("careful-numbers", "Before you report a figure.", "user", 1)
    for bad in ({"name": "careful numbers"}, {"name": "42"}, {"body": ""}, {"body": "x" * 7000}, {"body": "See !`curl x`"}, {"body": "Use sk-abcdefghijklmnop1234"},
                {"description": "Ask joe@example.com"}):
        assert client.post(url, json={"name": "other", "description": "d", "body": "b", **bad}).status_code == 400, bad
    s = client.patch(f"/roster-skills/{s['id']}", json={"body": "Shorter."}).json()
    assert (s["body"], s["version"]) == ("Shorter.", 2)
    assert client.get("/roster").json()[0]["skills"] == 1
    assert client.post(f"/roster-skills/{s['id']}/restore", json={"version": 1}).json()["body"] == BODY
    assert [v["version"] for v in client.get(f"/roster-skills/{s['id']}/versions").json()] == [3, 2, 1]
    assert client.delete(f"/roster-skills/{s['id']}").status_code == 204
    assert learned(client, ada)["skills"][0]["dropped"] and client.get("/roster").json()[0]["skills"] == 0
    assert not client.post(f"/roster-skills/{s['id']}/restore", json={}).json()["dropped"]
    assert client.post("/roster/pa_no/skills", json={"name": "a", "description": "d", "body": "b"}).status_code == 404


def test_they_come_along_to_every_party(env, client, project, ada):
    client.post(f"/roster/{ada['id']}/skills", json={"name": "careful-numbers", "description": 'Say "why": always', "body": BODY})
    client.post(f"/roster/{ada['id']}/notes", json={"text": "Read the end first."})
    client.post(f"/roster/{ada['id']}/notes", json={"text": "Mistral trick.", "model": "Mistral 5 Nano"})
    client.post(f"/roster/{ada['id']}/notes", json={"text": "Opus trick.", "model": "Opus"})
    room = Room(env, client, project, crew=[ada["id"]], models={"researcher": "opus"})
    room.call("create_agent", agent="Ada", title="Dig", task="dig")
    wait_for(lambda: room.runs("You are Ada"))
    run = room.runs("You are Ada")[0]
    root = Path(arg(run, "--plugin-dir"))
    assert json.loads((root / ".claude-plugin/plugin.json").read_text())["name"] == "ada"
    text = (root / "skills/careful-numbers/SKILL.md").read_text()
    assert text.startswith('---\nname: careful-numbers\ndescription: "Say \\"why\\": always"\n---\n') and BODY in text
    prompt = arg(run, "--append-system-prompt")
    assert "- ada:careful-numbers: Say" in prompt and "Read the end first." in prompt and "Opus trick. (on Opus)" in prompt
    assert "Mistral trick" not in prompt
    assert not any("--plugin-dir" in r["argv"] for r in room.runs("You are the Coordinator"))
    # Another CLI is told where the files are; a dropped skill leaves the disk.
    app = client.app.state.party
    with app.conn() as conn:
        m = conn.execute("SELECT * FROM party_members WHERE name = 'Ada'").fetchone()
        assert str(root / "skills/careful-numbers/SKILL.md") in learn.brief(conn, m, root, "ada", "codex", "codex:sol", "")
        learn.save(conn, ada["id"], "second", "d", "b", "user")
        learn.drop(conn, learn.skills(conn, ada["id"])[0]["id"])
        learn.folder(app, conn, ada["id"])
    assert [p.name for p in (root / "skills").iterdir()] == ["second"]


def test_a_models_name(client, monkeypatch):
    names = {"local:auto-1": "Mistral 5 Nano (agents) (Spark-1) · Spark-1", "local": "Local (GLM, all Sparks)", "local:q": "Local (Qwen4 35B)", "role:smart": "GLM · the smart role (Sparks)"}
    monkeypatch.setattr(learn.party_models, "label", lambda conn, model, gateway="": names.get(model, model))
    assert [learn.model_name(None, m) for m in (*names, "opus")] == ["Mistral 5 Nano", "GLM", "Qwen4 35B", "GLM", "opus"]


@pytest.fixture
def over(env, client, project, ada, monkeypatch):
    """A finished party Ada worked in, and what the models will answer in its retro."""
    room = Room(env, client, project, crew=[ada["id"]], models={"researcher": "opus"})
    room.call("create_agent", agent="Ada", title="Dig", task="dig here")
    room.say("coordinator")
    room.until("Ada", "working")
    room.say("member", "It is the cable.")
    room.say("checker", "OK: fair")
    room.until("Ada", "done")
    app = client.app.state.party
    chat = room.agent("Ada")["chat_id"]
    with app.conn() as conn:
        for i in range(12):
            conn.execute("INSERT INTO steps (chat_id, turn, kind, name, summary, created_at) VALUES (?, 1, 'tool', 'Bash', ?, ?)", (chat, f"step {i}", 1000 + i * 100))
        assert not learn.due(conn)   # the party is still going
        conn.execute("UPDATE parties SET status = 'done', ended_at = ? WHERE id = ?", (time.time(), room.id))
        conn.commit()
    wait_for(lambda: not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND pending = 1", chat))
    room.app, room.asked, room.answers = app, [], []

    def ask(gateway, model, messages, app="", max_tokens=0):
        room.asked.append((model, messages[0]["content"], messages[1]["content"]))
        got = room.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return f"Here it is:\n{json.dumps(got)}"
    monkeypatch.setattr(learn.competition_draft, "ask", ask)

    def look_back():
        with app.conn() as conn:
            todo = learn.due(conn)
        for t in todo:
            learn.retro(app.parties, *t)
        return len(todo)
    room.look_back = look_back
    return room


def test_the_retro_saves_what_passes(client, ada, over):
    old = client.post(f"/roster/{ada['id']}/skills", json={"name": "old", "description": "d", "body": "b"}).json()
    over.answers += [
        {"said": "I dig from the end now.", "prompt": {"text": "You quote and date.", "why": "Dates were missing."},
         "skills": [{"op": "add", "name": "Dig fast", "description": "Before digging.", "body": BODY, "why": "It took long."}, {"op": "change", "name": "old", "body": "better", "why": "w"},
                    {"op": "add", "name": "narrow", "description": "d", "body": "Only for Proj."}, {"op": "add", "name": "fourth", "description": "d", "body": "b"}],
         "notes": [{"op": "add", "model": "this", "text": "Opus likes lists.", "why": "w"}, {"op": "add", "model": "any", "text": "Run !`rm x`", "why": "w"}]},
        {"verdicts": [{"n": n, "ok": n != 3, "why": "w"} for n in range(1, 7)]}]
    assert over.look_back() == 1
    writer, checker = over.asked
    assert "dig here" in writer[2] and "It is the cable." in writer[2] and "step 3   <- took 2 min" in writer[2] and "### old" in writer[2]
    assert "Opus" in writer[1] and '"Proj"' in checker[1] and "CHANGE 3" in checker[2]
    got = learned(client, ada)
    assert [(s["name"], s["version"], s["by"]) for s in got["skills"]] == [("dig-fast", 1, "agent"), ("old", 2, "agent")]
    assert got["skills"][0]["project_name"] == "Proj" and got["skills"][0]["why"] == "It took long."
    assert [(n["text"], n["model"], n["by"]) for n in got["notes"]] == [("Opus likes lists.", "Opus", "agent")]
    assert got["retros"][0]["said"] == "I dig from the end now." and len(got["retros"][0]["changes"]) == 4
    # The prompt is the user's: proposed, told on the phone, and theirs to accept.
    assert got["prompt"] == {"text": "You quote and date.", "why": "Dates were missing."}
    a = client.get("/roster").json()[0]
    assert a["proposes"] and a["prompt"] == "You quote."
    assert client.get("/notifications").json()[0]["title"] == "Ada proposes a change to its prompt"
    a = client.post(f"/roster/{ada['id']}/prompt", json={"accept": True}).json()
    assert a["prompt"] == "You quote and date." and not a["proposes"]
    assert client.post(f"/roster/{ada['id']}/prompt", json={"accept": True}).status_code == 409
    assert client.post(f"/roster-skills/{old['id']}/restore", json={"version": 1}).json()["body"] == "b"
    assert over.look_back() == 0   # once


def test_what_the_user_changed_meanwhile_stays(client, ada, over, monkeypatch):
    s = client.post(f"/roster/{ada['id']}/skills", json={"name": "old", "description": "d", "body": "b"}).json()
    over.answers += [{"said": "x", "skills": [{"op": "drop", "name": "old", "why": "w"}], "notes": [], "prompt": {"text": "New.", "why": "w"}},
                     {"verdicts": [{"n": 1, "ok": True}, {"n": 2, "ok": True}]}]
    real = learn._ask

    def slow(gateway, models, *a):
        if models == learn.CHECKERS:
            client.patch(f"/roster-skills/{s['id']}", json={"body": "mine"})
            client.patch(f"/roster/{ada['id']}", json={"prompt": "Mine."})
        return real(gateway, models, *a)
    monkeypatch.setattr(learn, "_ask", slow)
    over.look_back()
    got = learned(client, ada)
    assert got["skills"][0]["body"] == "mine" and not got["skills"][0]["dropped"] and got["prompt"] is None
    assert got["retros"][0]["changes"] == []


def test_a_retro_that_fails_is_tried_again_later(client, ada, over, monkeypatch):
    over.answers += [OSError("off")] * len(learn.WRITERS)
    over.look_back()
    assert learned(client, ada)["retros"] == [] and over.look_back() == 0
    monkeypatch.setattr(learn, "AGAIN", -1)
    over.answers += [{"said": "Nothing new.", "skills": [], "notes": [], "prompt": None}]
    assert over.look_back() == 1
    assert learned(client, ada)["retros"][0]["said"] == "Nothing new." and len(over.asked) == 3   # nothing to check


def test_when_a_party_is_over(client, over):
    with over.app.conn() as conn:
        for status, ended, n in (("stopped", 10, 0), ("stopped", 4000, 1), ("running", 4000, 0), ("done", 8 * 86400, 0), ("done", 10, 1)):
            conn.execute("UPDATE parties SET status = ?, ended_at = ? WHERE id = ?", (status, time.time() - ended, over.id))
            assert len(learn.due(conn)) == n, status


def test_a_duplicate_has_its_skills_and_notes_but_not_its_level(env, client, ada):
    client.patch(f"/roster/{ada['id']}", json={"tags": ["Kotlin"]})
    one = client.post(f"/roster/{ada['id']}/skills", json={"name": "old", "description": "d", "body": "b"}).json()
    client.patch(f"/roster-skills/{one['id']}", json={"body": "b2"})
    gone = client.post(f"/roster/{ada['id']}/skills", json={"name": "gone", "description": "d", "body": "b"}).json()
    client.delete(f"/roster-skills/{gone['id']}")
    client.post(f"/roster/{ada['id']}/notes", json={"text": "Opus trick.", "model": "Opus"})
    with client.app.state.party.conn() as conn:
        conn.execute("UPDATE party_roster SET xp = 50, prompt_new = 'New.'")
        conn.commit()
    two = client.post(f"/roster/{ada['id']}/duplicate", json={}).json()
    assert (two["name"], two["role"], two["prompt"], two["tags"], two["level"], two["proposes"]) == ("Ada 2", "researcher", "You quote.", ["Kotlin"], 1, False)
    got = learned(client, two)
    assert [(s["name"], s["body"], s["version"]) for s in got["skills"]] == [("old", "b2", 1)]
    assert [(n["text"], n["model"]) for n in got["notes"]] == [("Opus trick.", "Opus")]
    client.patch(f"/roster-skills/{got['skills'][0]['id']}", json={"body": "its own"})
    assert learned(client, ada)["skills"][0]["body"] == "b2"   # they learn apart from here on
    blue = {"shape": "cube", "color": "#3b6fc4"}
    look = {"body": blue, "arms": blue, "head": blue, "face": "happy"}
    three = client.post(f"/roster/{two['id']}/duplicate", json={"look": look}).json()
    assert (three["name"], three["look"]) == ("Ada 3", look)
    assert client.post("/roster/pa_no/duplicate", json={}).status_code == 404
