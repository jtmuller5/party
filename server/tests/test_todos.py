"""Todos live in Party (loops/todos.py, from Loopland 2026-12-06): a run files one on its
project, the app lists them across projects, closes, answers and amends them, adds your
own, and hands one to an agent."""
import time

from party_server import todos


def _project(env, c):
    return c.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()


def test_a_run_files_one_and_the_app_sees_it_on_its_project(env):
    c = env.client()
    p = _project(env, c)
    t = c.post(f"/projects/{p['id']}/todos", json={"text": "Rotate the key", "added_by": "agent"}).json()
    got = c.get("/todos").json()
    assert got["enabled"] and got["error"] == ""
    [row] = got["todos"]
    assert row["id"] == t["id"] and row["project_id"] == p["id"] and row["project_name"] == "Proj"
    assert row["added_by"] == "agent"
    assert c.get(f"/todos?project_id={p['id']}").json()["todos"] == [row]
    assert c.get("/todos?project_id=elsewhere").json()["todos"] == []


def test_close_answer_and_amend(env):
    c = env.client()
    p = _project(env, c)
    d = c.post(f"/projects/{p['id']}/todos", json={
        "text": "Ship it?", "kind": "decision", "options": ["Yes", "Not yet"]}).json()
    amended = c.patch(f"/todos/{d['id']}", json={"detail": "crash-free 99.8%"}).json()
    assert amended["detail"] == "crash-free 99.8%"
    assert c.patch(f"/todos/{d['id']}", json={"answer": "Yes"}).json()["answer"] == "Yes"
    c.patch(f"/todos/{d['id']}", json={"done": True})
    assert c.get("/todos").json()["todos"] == []


def test_add_is_yours_by_project_or_by_folder(env):
    c = env.client()
    p = _project(env, c)
    mine = c.post("/todos", json={"project_id": p["id"], "text": "Buy a UPS battery"}).json()
    assert mine["added_by"] == "joe" and mine["project_id"] == p["id"]
    by_path = c.post("/todos", json={"project_path": str(env.project_dir), "text": "Renew the domain"})
    assert by_path.status_code == 200, by_path.text
    assert c.post("/todos", json={"project_path": "/nowhere", "text": "x"}).status_code == 404
    assert c.post("/todos", json={"text": "x"}).status_code == 400


def test_outcome_reads_the_last_todo_line():
    assert todos.outcome("Booked it.\nTODO: done — booked for Sat") == ("done", "booked for Sat")
    assert todos.outcome("TODO: needs you - pick a date") == ("needs_you", "pick a date")
    assert todos.outcome("All sorted.\nMore words") == ("done", "All sorted.")


def test_handed_to_an_agent_runs_a_chat_and_settles(env):
    c = env.client()
    p = _project(env, c)
    t1 = c.post(f"/projects/{p['id']}/todos", json={"text": "Reboot chonky"}).json()["id"]
    t2 = c.post(f"/projects/{p['id']}/todos", json={
        "text": "Pick one", "kind": "decision", "options": ["A", "B"]}).json()["id"]
    r = c.post(f"/todos/{t1}/agent")
    assert r.status_code == 200 and r.json()["status"] == "working"
    chat_id = r.json()["chat_id"]
    assert c.get(f"/chats/{chat_id}").json()["chat"]["project_id"] == p["id"]
    deadline = time.time() + 15
    while time.time() < deadline:
        agent = next(t for t in c.get("/todos").json()["todos"] if t["id"] == t1).get("agent")
        if agent and agent["status"] != "working":
            break
        time.sleep(0.2)
    # The fake echoes the prompt, whose last TODO: line is the needs-you form.
    assert agent["status"] == "needs_you"
    again = c.post(f"/todos/{t1}/agent").json()
    assert again["status"] == "working" and again["chat_id"] == chat_id
    assert c.post(f"/todos/{t2}/agent").status_code == 409  # a decision
    assert c.post("/todos/nope/agent").status_code == 404


def test_todos_are_files_in_the_project_folder(env):
    import json
    c = env.client()
    p = _project(env, c)
    folder = env.project_dir / ".party" / "todos"
    # An agent writes one by hand, with nothing but its text: Party finds it.
    folder.mkdir(parents=True)
    (folder / "rotate-key.json").write_text(json.dumps({"text": "Rotate the key"}))
    [row] = c.get("/todos").json()["todos"]
    assert row["id"] == "rotate-key" and row["project_id"] == p["id"] and row["added_by"] == "agent"
    # Filed through the API, it is a file too; closing a task deletes it.
    t = c.post(f"/projects/{p['id']}/todos", json={"text": "Renew the domain"}).json()
    assert (folder / f"{t['id']}.json").is_file()
    c.patch(f"/todos/{t['id']}", json={"done": True})
    assert not (folder / f"{t['id']}.json").exists()
    # An answered decision stays until a run has been told the answer.
    d = c.post(f"/projects/{p['id']}/todos", json={
        "text": "Ship it?", "kind": "decision", "options": ["Yes", "No"]}).json()
    c.patch(f"/todos/{d['id']}", json={"answer": "Yes", "done": True})
    assert (folder / f"{d['id']}.json").is_file()
    from party_server.loops import todos as store
    with c.app.state.party.conn() as conn:
        assert [a["answer"] for a in store.answered_undelivered(conn, p["id"])] == ["Yes"]
        store.mark_delivered(conn, p["id"])
    assert not (folder / f"{d['id']}.json").exists()
    assert [x["id"] for x in c.get("/todos").json()["todos"]] == ["rotate-key"]
