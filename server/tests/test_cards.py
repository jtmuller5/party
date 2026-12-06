"""Secret cards. (Questions are request files now: test_requests.py.)"""
import json
import sqlite3
import time

import pytest


def secret(client, env, values=None, **kw):
    body = {"session_id": "s1", "kind": "secret", "title": "Admin key", "cwd": str(env.project_dir / "sub"),
            "body": {"values": values or {"Key": "v1"}}, **kw}
    return client.post("/cards", json=body)


def test_ask_cards_are_gone(client, env, project):
    r = client.post("/cards", json={"session_id": "s1", "kind": "ask", "title": "Q",
                                    "body": {"questions": ["Why?"]}, "cwd": str(env.project_dir)})
    assert r.status_code == 400 and "party-ask ask" in r.json()["detail"]
    assert client.post("/cards", json={"kind": "steps", "title": "x", "cwd": str(env.project_dir)}).status_code == 400


def test_secret_belongs_to_a_project(client, env, project):
    c = secret(client, env).json()
    assert c["project_id"] == project["id"]
    page = client.get(f"/projects/{project['id']}").json()
    assert [s["id"] for s in page["secrets"]] == [c["id"]]
    assert secret(client, env, cwd="/elsewhere").status_code == 400
    r = secret(client, env, cwd="/elsewhere", project_id=project["id"])
    assert r.status_code == 200 and r.json()["project_id"] == project["id"]
    assert secret(client, env, project_id="p_nope").status_code == 404
    client.post(f"/cards/{c['id']}/done")
    assert c["id"] not in [s["id"] for s in client.get(f"/projects/{project['id']}").json()["secrets"]]


def test_secret_never_in_db_nor_card(client, env, project):
    value = "hunter2-SUPER-SECRET-VALUE"
    r = secret(client, env, {"Key": value, "User": "admin-xyz"}, ttl=600)
    assert r.status_code == 200, r.text
    c = r.json()
    assert value not in json.dumps(c)
    assert c["body"]["names"] == ["Key", "User"]
    got = client.get(f"/cards/{c['id']}").json()
    assert value not in json.dumps(got) and "admin-xyz" not in json.dumps(got)
    assert value not in json.dumps(client.get("/agents").json())
    assert value not in json.dumps(client.get(f"/projects/{project['id']}").json())
    r = client.get(f"/cards/{c['id']}/secret")
    assert r.status_code == 200 and r.json() == {"values": {"Key": value, "User": "admin-xyz"}}
    assert r.headers["cache-control"] == "no-store"
    for path in env.tmp.glob("party.db*"):
        assert value.encode() not in path.read_bytes(), path
    dump = "\n".join(sqlite3.connect(env.db).iterdump())
    assert value not in dump and "admin-xyz" not in dump
    assert client.put(f"/cards/{c['id']}", json={"body": {"questions": ["x"]}}).status_code == 409
    assert client.post(f"/cards/{c['id']}/answer", json={"answers": {}}).status_code == 409
    assert client.post(f"/cards/{c['id']}/done").json()["status"] == "done"
    assert client.get(f"/cards/{c['id']}/secret").status_code == 410
    assert client.post(f"/cards/{c['id']}/done").status_code == 409


def test_secret_dismiss_expiry_and_restart(client, env, project):
    c = secret(client, env).json()
    assert c["body"]["expires_at"] - time.time() > 3500  # default an hour
    assert client.post(f"/cards/{c['id']}/dismiss").json()["status"] == "dismissed"
    assert client.get(f"/cards/{c['id']}/secret").status_code == 410
    assert client.post(f"/cards/{c['id']}/dismiss").status_code == 409
    c = secret(client, env, body={"values": {"V": "x2"}, "ttl": 60}).json()
    client.app.state.party.secrets.put(c["id"], {"V": "x2"}, time.time() - 1)
    assert client.get(f"/cards/{c['id']}/secret").status_code == 410
    assert client.get(f"/cards/{c['id']}").json()["status"] == "done"
    c = secret(client, env).json()
    c2 = env.client()
    assert c2.get(f"/cards/{c['id']}").json()["status"] == "done"
    assert c2.get(f"/cards/{c['id']}/secret").status_code == 410
    assert client.get("/cards/9999").status_code == 404


@pytest.mark.parametrize("body", [{}, {"values": {}}, {"values": {"a": ""}}, {"values": {"a": 1}},
                                  {"values": {f"k{i}": "v" for i in range(11)}}])
def test_secret_validation(client, env, project, body):
    assert secret(client, env, body=body).status_code == 400
    assert client.post("/cards", json={"kind": "secret", "title": " ", "cwd": str(env.project_dir),
                                       "body": {"values": {"a": "b"}}}).status_code == 400


def test_old_open_ask_cards_are_dismissed_once(env):
    from party_server import db
    db.init(env.db)
    conn = sqlite3.connect(env.db)
    conn.execute("DELETE FROM meta WHERE key = 'asks_to_requests'")
    conn.execute("INSERT INTO cards (session_id, kind, title, created_at, updated_at) VALUES ('s','ask','q',0,0)")
    conn.commit()
    c = env.client()
    assert c.get("/cards/1").json()["status"] == "dismissed"
