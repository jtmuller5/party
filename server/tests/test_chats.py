import os
import sqlite3
import subprocess
import time

from conftest import FAKE, wait_for


def idle(client, chat_id, timeout=15):
    return wait_for(lambda: (lambda c: c if not c["chat"]["busy"] else None)(
        client.get(f"/chats/{chat_id}").json()), timeout=timeout)


def test_first_turn_and_resume(client, env, project):
    tricky = "hello $HOME `whoami` \"quoted\" 'single'"
    r = client.post("/chats", json={"project_id": project["id"], "text": tricky})
    assert r.status_code == 200, r.text
    chat = r.json()
    assert chat["id"].startswith("c_") and chat["title"].startswith("hello $HOME")
    got = idle(client, chat["id"])
    assert [(m["role"], m["text"]) for m in got["messages"]] == [("user", tricky), ("assistant", f"echo: {tricky}")]
    assert got["chat"]["error"] == "" and got["chat"]["last_text"] == f"echo: {tricky}"
    sid = got["chat"]["session_id"]
    assert sid and sid != "not-this-one"  # the notices on stdout were ignored
    kinds = [(s["kind"], s["name"], s["summary"]) for s in got["steps"]]
    assert ("tool", "Bash", "ls -la") in kinds and ("thinking", "", "Let me look around.") in kinds
    assert all(s["turn"] == 1 for s in got["steps"])
    run = env.runs()[0]
    assert run["prompt"] == tricky and tricky not in " ".join(run["argv"])  # stdin, never argv
    assert run["cwd"] == str(env.project_dir)
    assert run["argv"][:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    assert "--permission-mode" in run["argv"] and "acceptEdits" in run["argv"]
    assert "--dangerously-skip-permissions" not in run["argv"] and "--resume" not in run["argv"]

    r = client.post(f"/chats/{chat['id']}/messages", json={"text": "second"})
    assert r.status_code == 202 and r.json()["role"] == "user"
    got = idle(client, chat["id"])
    assert got["messages"][-1]["text"] == "echo: second"
    assert env.runs()[-1]["argv"][-2:] == ["--resume", sid]
    assert {s["turn"] for s in got["steps"]} == {1, 2}
    assert client.get("/projects").json()[0]["chats"] == 1
    assert client.get("/projects").json()[0]["last_active"] > 0


def test_skip_permissions_and_model(env, project):
    c = env.client(skip_permissions=True)
    c.patch("/settings", json={"chat_model": "sonnet"})
    chat = c.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    idle(c, chat["id"])
    argv = env.runs()[-1]["argv"]
    assert "--dangerously-skip-permissions" in argv and "--permission-mode" not in argv
    assert argv[argv.index("--model") + 1] == "sonnet"
    chat = c.post("/chats", json={"project_id": project["id"], "text": "hi", "model": "opus"}).json()
    assert chat["model"] == "opus"
    idle(c, chat["id"])
    argv = env.runs()[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "opus"


def test_one_worker_queue_in_order(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "one sleep 0.6"}).json()
    wait_for(lambda: env.runs())
    for t in ("two", "three sleep 0.2", "four"):
        assert client.post(f"/chats/{chat['id']}/messages", json={"text": t}).status_code == 202
    mid = client.get(f"/chats/{chat['id']}").json()
    assert mid["chat"]["busy"] is True
    assert client.get("/projects").json()[0]["busy"] is True
    assert sum(m["pending"] for m in mid["messages"]) >= 3
    got = idle(client, chat["id"])
    replies = [m["text"] for m in got["messages"] if m["role"] == "assistant"]
    assert replies == ["echo: one sleep 0.6", "echo: two", "echo: three sleep 0.2", "echo: four"]
    runs = env.runs()
    assert not any(r["concurrent"] for r in runs)
    starts = [r["t"] for r in runs if r["event"] == "start"]
    ends = [r["t"] for r in runs if r["event"] == "end"]
    assert all(starts[i + 1] >= ends[i] for i in range(len(ends) - 1))  # never overlapping
    assert client.get("/projects").json()[0]["busy"] is False


def test_after_returns_new_messages_and_running_steps(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "first"}).json()
    first = idle(client, chat["id"])
    last_id = first["messages"][-1]["id"]
    client.post(f"/chats/{chat['id']}/messages", json={"text": "slow sleep 1"})
    got = wait_for(lambda: (lambda d: d if d["steps"] else None)(
        client.get(f"/chats/{chat['id']}?after={last_id}").json()))
    assert [m["text"] for m in got["messages"]] == ["slow sleep 1"]
    assert {s["turn"] for s in got["steps"]} == {2}
    idle(client, chat["id"])
    got = client.get(f"/chats/{chat['id']}?after={last_id}").json()
    assert [m["role"] for m in got["messages"]] == ["user", "assistant"] and got["steps"] == []


def test_stop_kills_turn_and_keeps_queue(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "long sleep 30"}).json()
    wait_for(lambda: env.runs())
    client.post(f"/chats/{chat['id']}/messages", json={"text": "after"})
    t0 = time.time()
    r = client.post(f"/chats/{chat['id']}/stop")
    assert r.status_code == 200
    got = idle(client, chat["id"])
    assert time.time() - t0 < 10
    assert [m["text"] for m in got["messages"] if m["role"] == "assistant"] == ["echo: after"]
    assert any(s["kind"] == "error" and s["summary"] == "Stopped" for s in got["steps"])
    assert not any(m["pending"] for m in got["messages"])
    assert client.post(f"/chats/{chat['id']}/stop").json()["busy"] is False  # nothing to stop


def test_failures_are_reported_not_retried(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "please fail"}).json()
    got = idle(client, chat["id"])
    assert "exited with code 1" in got["chat"]["error"] and "boom" in got["chat"]["error"]
    assert [m["role"] for m in got["messages"]] == ["user"] and not got["messages"][0]["pending"]
    assert got["steps"][-1]["kind"] == "error"
    client.post(f"/chats/{chat['id']}/messages", json={"text": "an error result"})
    got = idle(client, chat["id"])
    assert got["chat"]["error"].startswith("echo: an error result")
    client.post(f"/chats/{chat['id']}/messages", json={"text": "fine now"})
    got = idle(client, chat["id"])
    assert got["chat"]["error"] == "" and got["messages"][-1]["text"] == "echo: fine now"
    assert len(env.runs()) == 1 + 2 + 2  # fail logs only a start


def test_missing_binary(env, project):
    c = env.client(claude_bin=str(env.tmp / "no-such-claude"))
    chat = c.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    got = idle(c, chat["id"])
    assert "could not start" in got["chat"]["error"]


def test_resume_across_restart_and_kill_orphans(env, project):
    c1 = env.client()
    chat = c1.post("/chats", json={"project_id": project["id"]}).json()
    assert chat["busy"] is False and chat["title"] == ""
    # A previous server died mid-turn: its message is still pending on disk, and the
    # claude it started is still running.
    orphan = subprocess.Popen([FAKE, "-p", "--output-format", "stream-json", "--verbose"],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              start_new_session=True, text=True)
    orphan.stdin.write("orphan sleep 60")
    orphan.stdin.close()
    conn = sqlite3.connect(env.db)
    conn.execute("INSERT INTO messages (chat_id, role, text, pending, turn, created_at)"
                 " VALUES (?, 'user', 'left over', 1, 1, ?)", (chat["id"], time.time()))
    conn.execute("UPDATE chats SET worker_pid = ? WHERE id = ?", (orphan.pid, chat["id"]))
    conn.commit()
    c2 = env.client()
    assert orphan.wait(timeout=5) is not None  # the leftover claude was stopped
    got = idle(c2, chat["id"])
    assert got["messages"][-1]["text"] == "echo: left over"


def test_patch_archive_delete(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    idle(client, chat["id"])
    assert client.patch(f"/chats/{chat['id']}", json={"title": "Named"}).json()["title"] == "Named"
    assert client.patch(f"/chats/{chat['id']}", json={"archived": True}).json()["archived"] is True
    assert client.get(f"/chats?project_id={project['id']}").json() == []
    assert len(client.get("/chats?archived=1").json()) == 1
    assert client.get("/projects").json()[0]["chats"] == 0
    client.patch(f"/chats/{chat['id']}", json={"archived": False})
    # Delete while a turn runs: the turn is killed and the chat is gone.
    client.post(f"/chats/{chat['id']}/messages", json={"text": "sleep 30"})
    wait_for(lambda: len(env.runs()) >= 3)
    assert client.delete(f"/chats/{chat['id']}").status_code == 204
    assert client.get(f"/chats/{chat['id']}").status_code == 404
    assert client.post("/chats", json={"project_id": "p_nope"}).status_code == 404
    assert client.post("/chats/c_nope/messages", json={"text": "x"}).status_code == 404
    assert client.post(f"/chats", json={"project_id": project["id"], "text": "   "}).json()["busy"] is False


def test_list_sorted_by_updated(client, project):
    a = client.post("/chats", json={"project_id": project["id"]}).json()
    time.sleep(0.01)
    b = client.post("/chats", json={"project_id": project["id"]}).json()
    assert [c["id"] for c in client.get("/chats").json()] == [b["id"], a["id"]]
    client.patch(f"/chats/{a['id']}", json={"title": "x"})  # a title alone does not reorder
    client.post(f"/chats/{a['id']}/messages", json={"text": "hi"})
    assert client.get("/chats").json()[0]["id"] == a["id"]
    assert client.post(f"/chats/{a['id']}/messages", json={"text": ""}).status_code == 400


def test_a_question_is_kept_on_the_reply_and_answered(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "ask me something"}).json()
    got = idle(client, chat["id"])
    reply = got["messages"][-1]
    assert reply["role"] == "assistant" and reply["text"] == ""
    assert reply["questions"] == [{"question": "Which colour?", "header": "Colour",
                                   "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue"}]}]
    assert "answers" not in reply
    assert got["chat"]["last_text"] == "Which colour?"
    assert ("tool", "mcp__party__ask_user", "Which colour?") in [(s["kind"], s["name"], s["summary"]) for s in got["steps"]]
    argv = env.runs()[-1]["argv"]
    assert argv[argv.index("--allowedTools") + 1] == "mcp__party__ask_user"
    assert "ask_mcp.py" in argv[argv.index("--mcp-config") + 1]

    r = client.post(f"/chats/{chat['id']}/messages",
                    json={"text": "Which colour?\n→ Blue", "answer_to": reply["id"], "answers": {"Which colour?": "Blue"}})
    assert r.status_code == 202, r.text
    got = idle(client, chat["id"])
    assert got["messages"][1]["answers"] == {"Which colour?": "Blue"}
    assert env.runs()[-1]["prompt"] == "Which colour?\n→ Blue"
    # Once only, and only to a reply that asked.
    again = {"text": "Red", "answer_to": reply["id"], "answers": {"Which colour?": "Red"}}
    assert client.post(f"/chats/{chat['id']}/messages", json=again).status_code == 409
    first = got["messages"][0]["id"]
    assert client.post(f"/chats/{chat['id']}/messages", json={**again, "answer_to": first}).status_code == 404


def test_the_ask_tool_speaks_mcp():
    import json
    import sys
    from party_server import chats
    reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "ask_user", "arguments": {"questions": []}}},
            {"jsonrpc": "2.0", "id": 4, "method": "nope"}]
    out = subprocess.run([sys.executable, str(chats.ASK_MCP)], input="\n".join(json.dumps(r) for r in reqs) + "\n",
                         capture_output=True, text=True, timeout=10).stdout.splitlines()
    got = [json.loads(line) for line in out]
    assert [g["id"] for g in got] == [1, 2, 3, 4]
    assert got[0]["result"]["protocolVersion"] == "2025-06-18"
    assert got[1]["result"]["tools"][0]["name"] == "ask_user"
    assert "End your turn" in got[2]["result"]["content"][0]["text"]
    assert got[3]["error"]["code"] == -32601


def test_a_turn_knows_its_chat(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    wait_for(lambda: not client.get(f"/chats/{chat['id']}").json()["chat"]["busy"])
    assert env.runs()[-1]["party"] == {"PARTY_CHAT_ID": chat["id"], "PARTY_PROJECT_ID": project["id"]}


def test_a_failed_turn_marks_its_project_until_the_chat_is_opened(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "fail"}).json()
    wait_for(lambda: not client.get(f"/chats/{chat['id']}?after=999999").json()["chat"]["busy"])
    assert client.get("/projects").json()[0]["chats_failed"] == 1
    assert client.get(f"/chats/{chat['id']}?after=999999").json()["chat"]["error_unseen"]   # a poll is not a look
    got = client.get(f"/chats/{chat['id']}").json()                                        # opening it is
    assert got["chat"]["error"] and not got["chat"]["error_unseen"]
    assert client.get("/projects").json()[0]["chats_failed"] == 0
    # A turn that goes through takes the error away for good.
    client.post(f"/chats/{chat['id']}/messages", json={"text": "fail again"})
    wait_for(lambda: not client.get(f"/chats/{chat['id']}?after=999999").json()["chat"]["busy"])
    assert client.get("/projects").json()[0]["chats_failed"] == 1
    client.post(f"/chats/{chat['id']}/messages", json={"text": "fine"})
    wait_for(lambda: not client.get(f"/chats/{chat['id']}?after=999999").json()["chat"]["busy"])
    assert client.get("/projects").json()[0]["chats_failed"] == 0
