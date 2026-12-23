import json
import os
import time
from datetime import date, datetime, timedelta

import pytest

from conftest import wait_for
from party_server import requests_files as rf

QUESTIONS = [
    {"id": "client_id", "label": "Paste the client ID", "help": "Console > Clients",
     "link": "https://console.example.com", "placeholder": "abc"},
    {"id": "env", "label": "Which env?", "type": "choice", "options": ["prod", "staging"]},
    {"id": "scopes", "label": "Scopes", "type": "multi", "options": ["read", "write"], "optional": True},
    {"id": "ok", "label": "Published?", "type": "yes_no"},
    {"id": "n", "label": "How many?", "type": "number", "optional": True},
    {"id": "notes", "label": "Anything odd?", "type": "long", "optional": True},
]


def write(project_dir, rid=None, status="open", questions=QUESTIONS, **kw):
    rid = rid or f"r_{int(time.time())}_{os.urandom(3).hex()}"
    d = rf.ensure_dir(str(project_dir))
    now = time.time()
    data = {"version": 1, "id": rid, "session_id": "s1", "title": "OAuth", "intro": "Two things.",
            "questions": questions, "status": status, "answers": {}, "note": "",
            "created_at": now, "updated_at": now, "answered_at": None, "by": "fix-login", **kw}
    (d / f"{rid}.json").write_text(json.dumps(data))
    return rid


def page(client, project):
    return client.get(f"/projects/{project['id']}").json()


def test_gitignore_and_dir(env):
    d = rf.ensure_dir(str(env.project_dir))
    assert d == env.project_dir / ".party" / "requests" and d.is_dir()
    assert (env.project_dir / ".party" / "requests" / ".gitignore").read_text() == "*\n"


def test_watcher_sees_create_answer_revise_delete(client, env, project):
    assert page(client, project)["requests"] == [] and client.get("/projects").json()[0]["requests_open"] == 0
    rid = write(env.project_dir)
    p = page(client, project)
    assert [r["id"] for r in p["requests"]] == [rid]
    req = p["requests"][0]
    assert req["project_id"] == project["id"] and req["status"] == "open" and req["by"] == "fix-login"
    assert [q["id"] for q in req["questions"]] == [q["id"] for q in QUESTIONS]
    listed = client.get("/projects").json()[0]
    assert listed["requests_open"] == 1 and listed["needs_you"] is True
    assert p["project"]["requests_open"] == 1

    r = client.post(f"/projects/{project['id']}/requests/{rid}/answer", json={
        "answers": {"client_id": " 123 ", "env": "prod", "scopes": ["read"], "ok": True, "n": 3},
        "note": "all good"})
    assert r.status_code == 200, r.text
    on_disk = json.loads((env.project_dir / ".party" / "requests" / f"{rid}.json").read_text())
    assert on_disk["status"] == "answered" and on_disk["note"] == "all good" and on_disk["answered_at"]
    assert on_disk["answers"] == {"client_id": "123", "env": "prod", "scopes": ["read"], "ok": True,
                                  "n": 3, "notes": None}
    assert "project_id" not in on_disk and on_disk["version"] == 1 and on_disk["id"] == rid
    assert r.json()["status"] == "answered" and r.json()["project_id"] == project["id"]
    assert client.get("/projects").json()[0]["requests_open"] == 0
    assert client.post(f"/projects/{project['id']}/requests/{rid}/answer", json={"answers": {}}).status_code == 409
    assert client.post(f"/projects/{project['id']}/requests/{rid}/dismiss").status_code == 409

    # The agent revises: new questions, reopened, answers cleared.
    time.sleep(0.01)
    write(env.project_dir, rid=rid, questions=["One more?"])
    reqs = page(client, project)["requests"]
    assert reqs[0]["status"] == "open" and reqs[0]["questions"][0]["label"] == "One more?"
    assert client.post(f"/projects/{project['id']}/requests/{rid}/dismiss").json()["status"] == "dismissed"
    (env.project_dir / ".party" / "requests" / f"{rid}.json").unlink()
    assert page(client, project)["requests"] == []


def test_background_poller(env, project, monkeypatch):
    monkeypatch.setattr(rf, "POLL_SECONDS", 0.1)
    c = env.client()
    store = c.app.state.party.requests
    rid = write(env.project_dir)
    wait_for(lambda: rid in store._by_project.get(project["id"], {}), timeout=5)


def test_order_open_first_then_recent(client, env, project):
    old = write(env.project_dir, status="answered", updated_at=time.time() - 8 * 86400)
    done = write(env.project_dir, status="dismissed")
    a = write(env.project_dir, created_at=time.time() - 10)
    b = write(env.project_dir)
    assert [r["id"] for r in page(client, project)["requests"]] == [a, b, done]
    assert old not in [r["id"] for r in page(client, project)["requests"]]


def test_malformed_files_ignored(client, env, project, caplog):
    d = rf.ensure_dir(str(env.project_dir))
    good = write(env.project_dir)
    (d / "r_1_abcdef.json").write_text("{not json")
    (d / "r_2_abcdef.json").write_text(json.dumps({"version": 1, "id": "r_wrong", "status": "open",
                                                    "questions": ["x"]}))
    (d / "r_3_abcdef.json").write_text(json.dumps({"version": 1, "id": "r_3_abcdef", "status": "open",
                                                    "questions": [{"label": "x", "type": "date"}]}))
    (d / "r_4_abcdef.json").write_text(json.dumps({"version": 2, "id": "r_4_abcdef"}))
    (d / "notes.json").write_text("{}")
    with caplog.at_level("WARNING", logger="party.requests"):
        assert [r["id"] for r in page(client, project)["requests"]] == [good]
        page(client, project)
    warned = [r for r in caplog.records if "ignoring request file" in r.getMessage()]
    assert len(warned) == 4  # once each, not on every read
    assert client.post(f"/projects/{project['id']}/requests/r_1_abcdef/answer",
                       json={"answers": {}}).status_code == 409
    assert client.post(f"/projects/{project['id']}/requests/r_9_abcdef/answer",
                       json={"answers": {}}).status_code == 404
    assert client.post(f"/projects/{project['id']}/requests/..%2F..%2Fx/dismiss").status_code == 404
    assert client.post(f"/projects/p_nope/requests/{good}/dismiss").status_code == 404


@pytest.mark.parametrize("answers,why", [
    ({"env": "prod", "ok": True}, "client_id missing"),
    ({"client_id": "  ", "env": "prod", "ok": True}, "blank is missing"),
    ({"client_id": "x", "env": "dev", "ok": True}, "not an option"),
    ({"client_id": "x", "env": "prod", "ok": "yes"}, "yes_no must be bool"),
    ({"client_id": "x", "env": "prod", "ok": True, "scopes": ["admin"]}, "multi not an option"),
    ({"client_id": "x", "env": "prod", "ok": True, "scopes": "read"}, "multi must be list"),
    ({"client_id": "x", "env": "prod", "ok": True, "n": "3"}, "number must be number"),
    ({"client_id": "x", "env": "prod", "ok": True, "n": True}, "bool is not a number"),
    ({"client_id": 5, "env": "prod", "ok": True}, "text must be text"),
])
def test_answer_validation_is_422(client, env, project, answers, why):
    rid = write(env.project_dir)
    r = client.post(f"/projects/{project['id']}/requests/{rid}/answer", json={"answers": answers})
    assert r.status_code == 422, why
    assert isinstance(r.json()["detail"], str)
    assert json.loads((env.project_dir / ".party" / "requests" / f"{rid}.json").read_text())["status"] == "open"


def test_archived_and_other_machine_projects_not_watched(client, env, project):
    write(env.project_dir)
    client.patch(f"/projects/{project['id']}", json={"archived": True})
    assert client.get("/projects?archived=1").json()[0]["requests_open"] == 0
    other = client.post("/projects", json={"path": str(env.project_dir / "sub"), "machine": "laptop"}).json()
    write(env.project_dir / "sub")
    assert client.get(f"/projects/{other['id']}").json()["requests"] == []


def test_needs_you_sorts_first(client, env, project):
    other = client.post("/projects", json={"path": str(env.project_dir / "sub")}).json()
    client.post("/agents/hook", json={"session_id": "s", "hook_event_name": "Stop", "cwd": str(env.project_dir / "sub")})
    assert [p["id"] for p in client.get("/projects").json()] == [other["id"], project["id"]]
    write(env.project_dir)
    assert [p["id"] for p in client.get("/projects").json()] == [project["id"], other["id"]]
    client.post("/agents/hook", json={"session_id": "s", "hook_event_name": "Notification",
                                      "cwd": str(env.project_dir / "sub"), "message": "permission"})
    assert client.get(f"/projects/{other['id']}").json()["project"]["needs_you"] is True


def test_a_deferred_request_is_hidden_until_its_day(client, env, project, monkeypatch):
    rid = write(env.project_dir)
    other = write(env.project_dir, created_at=time.time() - 60)
    url = f"/projects/{project['id']}/requests/{rid}"
    day = date.today() + timedelta(days=7)
    before = client.get("/projects").json()[0]["last_active"]
    r = client.post(f"{url}/defer", json={"until": day.isoformat()})
    assert r.status_code == 200 and r.json()["status"] == "open"
    until = datetime(day.year, day.month, day.day).timestamp()
    f = env.project_dir / ".party" / "requests" / f"{rid}.json"
    assert r.json()["deferred_until"] == until == json.loads(f.read_text())["deferred_until"]
    p = page(client, project)
    assert [x["id"] for x in p["requests"]] == [other] and [x["id"] for x in p["deferred"]] == [rid]
    client.post(f"/projects/{project['id']}/requests/{other}/dismiss")
    listed = client.get("/projects").json()[0]
    assert (listed["requests_open"], listed["requests_deferred"], listed["needs_you"]) == (0, 1, False)
    client.post(f"{url}/defer", json={"until": (day + timedelta(days=1)).isoformat()})      # and moved
    client.post(f"{url}/defer", json={"until": day.isoformat()})

    # Its day comes: nothing runs, no file changes, and it is back.
    clock = time.time
    monkeypatch.setattr(rf.time, "time", lambda: clock() + 8 * 86400)
    listed = client.get("/projects").json()[0]
    assert (listed["requests_open"], listed["requests_deferred"], listed["needs_you"]) == (1, 0, True)
    assert page(client, project)["deferred"] == []
    monkeypatch.undo()

    assert client.get("/projects").json()[0]["needs_you"] is False
    assert client.post(f"{url}/undefer").json()["deferred_until"] is None
    assert client.post(f"{url}/undefer").status_code == 200
    assert client.get("/projects").json()[0]["needs_you"] is True
    assert before <= client.get("/projects").json()[0]["last_active"]


def test_defer_takes_only_a_day_to_come(client, env, project):
    rid = write(env.project_dir, deferred_until="soon")       # nonsense in the file: not deferred
    url = f"/projects/{project['id']}/requests/{rid}"
    assert [r["id"] for r in page(client, project)["requests"]] == [rid]
    today = date.today()
    for bad in (today.isoformat(), "2020-01-01", (today + timedelta(days=400)).isoformat(), "next week", ""):
        assert client.post(f"{url}/defer", json={"until": bad}).status_code == 422
    assert client.post(f"{url}/defer", json={"until": (today + timedelta(days=1)).isoformat()}).status_code == 200
    # A deferred one can still be answered, and one that is closed cannot be deferred.
    assert client.post(f"{url}/dismiss").json()["deferred_until"] is None
    assert client.post(f"{url}/defer", json={"until": (today + timedelta(days=1)).isoformat()}).status_code == 409
