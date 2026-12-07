import sqlite3
import time

from party_server.projects import project_of


def hook(client, event, sid="s1", **kw):
    r = client.post("/agents/hook", json={"session_id": sid, "hook_event_name": event, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_hook_lifecycle(client, env, project):
    cwd = str(env.project_dir)
    a = hook(client, "SessionStart", cwd=cwd, branch="main", machine="testbox")
    assert a["status"] == "idle" and a["project_id"] == project["id"] and a["branch"] == "main"
    assert a["title"] == "proj" and a["url"] == "" and a["cards"] == []
    assert hook(client, "UserPromptSubmit", cwd=cwd)["status"] == "working"
    a = hook(client, "Notification", cwd=cwd, message="Claude needs your permission to use Bash",
             notification_type="permission_prompt")
    assert a["status"] == "needs_you" and "permission" in a["status_text"]
    a = hook(client, "Stop", cwd=cwd, last_text="Done. Opened the PR.",
             links=[{"url": "https://github.com/o/r/pull/9", "label": "PR #9"}, {"url": "ftp://x"}])
    assert a["status"] == "idle" and a["status_text"] == "Done. Opened the PR."
    assert a["links"] == [{"url": "https://github.com/o/r/pull/9", "label": "PR #9"}]
    a = hook(client, "Stop", cwd=cwd, links=[{"url": "https://github.com/o/r/pull/9", "label": "PR #9"}])
    assert len(a["links"]) == 1
    assert [x["session_id"] for x in client.get("/agents").json()["agents"]] == ["s1"]
    a = hook(client, "SessionEnd", cwd=cwd)
    assert a["status"] == "ended" and a["ended_at"]
    assert client.get("/agents").json()["agents"] == []
    a = hook(client, "SessionStart", cwd=cwd)  # resumed
    assert a["ended_at"] is None


def test_hook_rejects_unknown_events(client):
    assert client.post("/agents/hook", json={"session_id": "s", "hook_event_name": "Nope"}).status_code == 400
    assert client.post("/agents/hook", json={"session_id": " ", "hook_event_name": "Stop"}).status_code == 400


def test_login_notification_is_not_needs_you(client):
    hook(client, "UserPromptSubmit")
    a = hook(client, "Notification", message="Claude Code login successful", notification_type="auth_success")
    assert a["status"] == "working"


def test_identity_bridge_and_naming_rules(client):
    a = hook(client, "SessionStart", cwd="/x/y", name="Fix the login", name_source="user",
             bridge="session_01abc", attended=True)
    assert a["title"] == "Fix the login" and a["url"] == "https://claude.ai/code/session_01abc"
    a = hook(client, "Stop", cwd="/x/y", name="derived thing", name_source="derived", bridge="junk")
    assert a["title"] == "Fix the login"  # a derived name never replaces a given one
    assert a["url"] == "https://claude.ai/code/session_01abc"
    a = hook(client, "Stop", cwd="/x/y", name="AI title", name_source="ai")
    assert a["title"] == "AI title"
    r = client.patch("/agents/s1", json={"title": "FN-1 ticket", "links": [{"url": "https://e.com/1"}]})
    assert r.json()["title"] == "FN-1 ticket" and r.json()["links"][0]["url"] == "https://e.com/1"


def test_headless_runs_hidden_unless_they_have_a_card(client, env, project):
    hook(client, "SessionStart", sid="headless", entrypoint="sdk-cli")
    hook(client, "SessionStart", sid="phone", entrypoint="sdk-cli", attended=True, bridge="session_1")
    hook(client, "SessionStart", sid="term", entrypoint="cli")
    ids = {a["session_id"] for a in client.get("/agents").json()["agents"]}
    assert ids == {"phone", "term"}
    r = client.post("/cards", json={"session_id": "headless", "kind": "secret", "title": "K",
                                    "cwd": str(env.project_dir), "body": {"values": {"K": "v"}}})
    assert r.status_code == 200, r.text
    ids = {a["session_id"] for a in client.get("/agents").json()["agents"]}
    assert "headless" in ids


def test_needs_you_first_then_recent(client, env, project):
    hook(client, "SessionStart", sid="old")
    time.sleep(0.01)
    hook(client, "SessionStart", sid="perm")
    hook(client, "Notification", sid="perm", message="needs permission")
    time.sleep(0.01)
    hook(client, "SessionStart", sid="new")
    time.sleep(0.01)
    hook(client, "SessionStart", sid="asker")
    hook(client, "SessionStart", sid="new")  # newest heard from
    client.post("/cards", json={"session_id": "asker", "kind": "secret", "title": "K",
                                "cwd": str(env.project_dir), "body": {"values": {"K": "v"}}})
    order = [a["session_id"] for a in client.get("/agents").json()["agents"]]
    assert order == ["asker", "perm", "new", "old"]


def test_stale_sessions_drop_off(client, env):
    hook(client, "SessionStart", sid="stale")
    conn = sqlite3.connect(env.db)
    conn.execute("UPDATE agents SET seen_at = ? WHERE session_id = 'stale'", (time.time() - 4 * 86400,))
    conn.commit()
    assert client.get("/agents").json()["agents"] == []
    assert len(client.get("/agents?all=1").json()["agents"]) == 1


def test_project_filter_and_page(client, env, project):
    hook(client, "SessionStart", sid="in", cwd=str(env.project_dir / "sub"))
    hook(client, "SessionStart", sid="out", cwd="/elsewhere")
    assert [a["session_id"] for a in client.get(f"/agents?project_id={project['id']}").json()["agents"]] == ["in"]
    assert [a["session_id"] for a in client.get(f"/projects/{project['id']}").json()["agents"]] == ["in"]
    assert client.get("/projects").json()[0]["last_active"] > 0


def test_forget(client, env, project):
    hook(client, "SessionStart", sid="gone")
    client.post("/cards", json={"session_id": "gone", "kind": "secret", "title": "k", "cwd": str(env.project_dir),
                                "body": {"values": {"Key": "v"}}})
    assert client.delete("/agents/gone").status_code == 204
    assert client.get("/agents?all=1").json()["agents"] == []
    assert client.delete("/agents/gone").status_code == 404


def test_project_of_deepest_same_machine():
    projects = [{"id": "a", "path": "/home/me/projects/app", "machine": "box"},
                {"id": "b", "path": "/home/me/projects/app/server", "machine": "box"},
                {"id": "c", "path": "/home/me/projects/app", "machine": "other"},
                {"id": "d", "path": "/home/me/projects/apple", "machine": "box"}]
    of = lambda cwd, m="box": (project_of(cwd, m, projects) or {}).get("id")
    assert of("/home/me/projects/app") == "a"
    assert of("/home/me/projects/app/") == "a"
    assert of("/home/me/projects/app/client/src") == "a"
    assert of("/home/me/projects/app/server") == "b"
    assert of("/home/me/projects/app/server/x/y") == "b"
    assert of("/home/me/projects/apple") == "d"
    assert of("/home/me/projects/ap") is None
    assert of("/home/me") is None
    assert of("/home/me/projects/app", "other") == "c"
    assert of("/home/me/projects/app/server", "other") == "c"
    assert of("/home/me/projects/app/server", "box.local") == "b"   # hostname variants
    assert of("/home/me/projects/app", "") == "a"
    assert of("", "box") is None


def test_projects_count_working_sessions(client, env, project):
    cwd = str(env.project_dir)
    listed = lambda: next(p for p in client.get("/projects").json() if p["id"] == project["id"])
    assert listed()["working"] == 0
    hook(client, "UserPromptSubmit", sid="a", cwd=cwd)
    hook(client, "UserPromptSubmit", sid="b", cwd=cwd)
    hook(client, "UserPromptSubmit", sid="headless", cwd=cwd, entrypoint="sdk-cli")  # a chat's own run
    assert listed()["working"] == 2
    hook(client, "Stop", sid="a", cwd=cwd)
    hook(client, "Notification", sid="b", cwd=cwd, message="needs permission")
    assert listed()["working"] == 0
    assert client.get(f"/projects/{project['id']}").json()["project"]["working"] == 0


def test_a_session_whose_process_is_gone_is_ended(client, env, project):
    """No SessionEnd arrives for a killed session: the sessions folder says who is alive."""
    import json
    import os
    sessions = env.tmp / "claude" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": "alive"}))
    (sessions / "999999999.json").write_text(json.dumps({"sessionId": "dead-with-file"}))
    for sid in ("alive", "dead-with-file", "dead", "fresh", "elsewhere"):
        client.post("/agents/hook", json={"session_id": sid, "hook_event_name": "Stop", "cwd": str(env.project_dir),
                                          "machine": "macbook" if sid == "elsewhere" else "testbox"})
    conn = sqlite3.connect(env.db)
    conn.execute("UPDATE agents SET seen_at = seen_at - 600 WHERE session_id != 'fresh'")
    conn.commit()
    shown = {a["session_id"] for a in client.get("/agents").json()["agents"]}
    assert shown == {"alive", "fresh", "elsewhere"}


def test_a_session_archived_in_the_claude_app_is_ended_though_its_process_lives(client, env, project):
    """Archiving a Remote Control session leaves its process running; its transcript says."""
    import json
    import os
    claude = env.tmp / "claude"
    (claude / "sessions").mkdir(parents=True)
    cwd = str(env.project_dir)
    slug = "".join(ch if ch.isalnum() else "-" for ch in cwd)
    (claude / "projects" / slug).mkdir(parents=True)
    note = {"type": "system", "content": "Remote Control disconnected — this session was ended or archived from another device or app (code 4090)"}
    lines = {"archived": [{"type": "assistant"}, note, {"type": "bridge-session"}],
             "resumed": [note, {"type": "user"}], "working": [{"type": "assistant"}]}
    for n, sid in enumerate(lines):
        (claude / "sessions" / f"{os.getpid() if n == 0 else os.getppid() if n == 1 else 1}.json").write_text(json.dumps({"sessionId": sid}))
        (claude / "projects" / slug / f"{sid}.jsonl").write_text("\n".join(json.dumps(x) for x in lines[sid]) + "\n")
        client.post("/agents/hook", json={"session_id": sid, "hook_event_name": "Notification", "cwd": cwd,
                                          "machine": "testbox", "message": "Claude is waiting for your input"})
    conn = sqlite3.connect(env.db)
    conn.execute("UPDATE agents SET seen_at = seen_at - 600")
    conn.commit()
    shown = {a["session_id"] for a in client.get("/agents").json()["agents"]}
    assert shown == {"resumed", "working"}
