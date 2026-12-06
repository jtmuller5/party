import json
import os
import subprocess
import uuid

import pytest

from conftest import wait_for
from party_server import handoff


@pytest.fixture(autouse=True)
def own_tmux(monkeypatch):
    sock = "party-test-" + uuid.uuid4().hex[:8]
    monkeypatch.setenv("PARTY_TMUX_SOCKET", sock)
    yield
    subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)


def idle(c, chat_id):
    return wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(c.get(f"/chats/{chat_id}").json()))


def say(file, text, reply, tool=None, kind="user"):
    """What someone typing in the Claude app leaves in the transcript."""
    stamp = "2026-12-03T20:00:00.000Z"
    with open(file, "a") as f:
        f.write(json.dumps({"type": "user", "timestamp": stamp, "message": {"content": text}}) + "\n")
        blocks = ([{"type": "tool_use", "id": "t9", "name": "Bash", "input": {"command": tool}}] if tool else [])
        f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-03T20:06:00.000Z",
                            "message": {"content": blocks + [{"type": "text", "text": reply}]}}) + "\n")
        f.write(json.dumps({"type": "user", "isMeta": True, "timestamp": stamp, "message": {"content": "<command-name>/x"}}) + "\n")


def test_open_in_claude_and_bring_it_back(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi", "effort": "high"}).json()
    got = idle(client, chat["id"])
    sid = got["chat"]["session_id"]
    xp_before = client.get("/projects").json()[0]["xp"]

    r = client.post(f"/chats/{chat['id']}/open-in-claude")
    assert r.status_code == 200, r.text
    opened = r.json()
    assert opened["url"] == f"https://claude.ai/code/session_fake{sid[:8].replace('-', '')}"
    assert opened["chat"]["claude_open"] and opened["chat"]["claude_url"] == opened["url"]
    assert opened["tmux"].startswith("party-chat-") and handoff.alive(opened["tmux"])
    run = [x for x in env.runs() if x.get("event") == "remote"][-1]
    argv = run["argv"]
    assert argv[argv.index("--resume") + 1] == sid and argv[argv.index("--effort") + 1] == "high"
    assert "--remote-control" in argv and run["cwd"] == str(env.project_dir)
    # Again: the same session, not a second one.
    again = client.post(f"/chats/{chat['id']}/open-in-claude").json()
    assert again["already"] and again["tmux"] == opened["tmux"]

    # While it is open, Party sends nothing on it.
    r = client.post(f"/chats/{chat['id']}/messages", json={"text": "from party"})
    assert r.status_code == 409 and "Claude app" in r.json()["detail"]

    file = handoff.transcript(client.app.state.party, sid)
    say(file, "what changed?", "Two files.", tool="git status")
    back = client.post(f"/chats/{chat['id']}/close-claude").json()
    assert back["imported"] == 2 and not back["chat"]["claude_open"] and not handoff.alive(opened["tmux"])
    d = client.get(f"/chats/{chat['id']}").json()
    assert [(m["role"], m["text"]) for m in d["messages"]][-2:] == [("user", "what changed?"), ("assistant", "Two files.")]
    assert any(s["name"] == "Bash" and "git status" in s["summary"] for s in d["steps"])
    assert client.get("/projects").json()[0]["xp"] == xp_before + 2   # a six-minute turn
    # Twice is once.
    assert client.post(f"/chats/{chat['id']}/close-claude").json()["imported"] == 0

    # And Party goes on with the same session.
    client.post(f"/chats/{chat['id']}/messages", json={"text": "and now?"})
    idle(client, chat["id"])
    last = env.runs()[-1]["argv"]
    assert last[last.index("--resume") + 1] == sid


def test_a_session_that_ended_comes_back_by_itself(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    sid = idle(client, chat["id"])["chat"]["session_id"]
    opened = client.post(f"/chats/{chat['id']}/open-in-claude").json()
    say(handoff.transcript(client.app.state.party, sid), "one more", "Done.")
    subprocess.run(["tmux", "-L", os.environ["PARTY_TMUX_SOCKET"], "kill-session", "-t", opened["tmux"]])
    # Sending heals first: the chat is back, with what was said there, and the send goes.
    r = client.post(f"/chats/{chat['id']}/messages", json={"text": "back here"})
    assert r.status_code == 202, r.text
    d = idle(client, chat["id"])
    texts = [m["text"] for m in d["messages"]]
    assert texts.index("one more") < texts.index("back here") and not d["chat"]["claude_open"]


def test_a_clear_in_the_claude_app_moves_the_chat_on(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    sid = idle(client, chat["id"])["chat"]["session_id"]
    client.post(f"/chats/{chat['id']}/open-in-claude")
    old = handoff.transcript(client.app.state.party, sid)
    new = old.parent / "11111111-2222-3333-4444-555555555555.jsonl"
    new.write_text(json.dumps({"type": "derived-from", "sessions": [{"id": sid, "via": "clear"}]}) + "\n")
    say(new, "fresh start", "Sure.")
    back = client.post(f"/chats/{chat['id']}/close-claude").json()
    assert back["imported"] == 2 and back["chat"]["session_id"] == new.stem


def test_refusals(client, env, project):
    fresh = client.post("/chats", json={"project_id": project["id"]}).json()
    r = client.post(f"/chats/{fresh['id']}/open-in-claude")
    assert r.status_code == 409 and "no session yet" in r.json()["detail"]
    chat = client.post("/chats", json={"project_id": project["id"], "text": "sleep 3"}).json()
    wait_for(lambda: client.get(f"/chats/{chat['id']}").json()["chat"]["busy"])
    r = client.post(f"/chats/{chat['id']}/open-in-claude")
    assert r.status_code == 409 and "turn is running" in r.json()["detail"]
    assert client.post("/chats/c_nope/open-in-claude").status_code == 404
    # A chat that is not open closes as a no-op.
    idle(client, chat["id"])
    assert client.post(f"/chats/{chat['id']}/close-claude").json()["imported"] == 0
