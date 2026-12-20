import time


def test_create_and_list(client, env, project):
    assert project["id"].startswith("p_")
    assert project["path"] == str(env.project_dir)
    assert project["machine"] == "testbox"
    assert project["kind"] == "app" and project["color"].startswith("#")
    assert project["chats"] == 0 and project["busy"] is False and project["look"] is None
    assert project["last_active"] == 0
    assert [p["id"] for p in client.get("/projects").json()] == [project["id"]]


def test_create_rejects_bad_input(client, env, tmp_path):
    assert client.post("/projects", json={"name": "x", "path": str(tmp_path / "nope")}).status_code == 400
    assert client.post("/projects", json={"name": "x", "path": str(tmp_path), "kind": "boat"}).status_code == 400
    assert client.post("/projects", json={"name": "x", "path": str(tmp_path), "color": "red"}).status_code == 400


def test_duplicate_path_is_409(client, env, project):
    r = client.post("/projects", json={"name": "Again", "path": str(env.project_dir)})
    assert r.status_code == 409


def test_sort_pinned_then_last_active(client, env, project):
    other = client.post("/projects", json={"name": "Other", "path": str(env.project_dir / "sub")}).json()
    client.post("/agents/hook", json={"session_id": "s1", "hook_event_name": "SessionStart",
                                      "cwd": str(env.project_dir / "sub" / "deeper")})
    ids = [p["id"] for p in client.get("/projects").json()]
    assert ids == [other["id"], project["id"]]
    client.patch(f"/projects/{project['id']}", json={"pinned": True})
    ids = [p["id"] for p in client.get("/projects").json()]
    assert ids == [project["id"], other["id"]]


def test_page_patch_look_archive_delete(client, env, project):
    pid = project["id"]
    page = client.get(f"/projects/{pid}").json()
    assert page["project"]["id"] == pid and page["chats"] == [] and page["agents"] == []
    r = client.patch(f"/projects/{pid}", json={"name": "Renamed", "kind": "site", "color": "#AABBCC",
                                               "look": {"job": "mage", "hair": "#112233", "cape": True}})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["name"], p["kind"], p["color"]) == ("Renamed", "site", "#aabbcc")
    assert p["look"] == {"job": "mage", "hair": "#112233", "cape": True}
    # Leaving look out keeps it; null resets it.
    assert client.patch(f"/projects/{pid}", json={"pinned": True}).json()["look"]["job"] == "mage"
    assert client.patch(f"/projects/{pid}", json={"look": None}).json()["look"] is None
    for bad in ({"job": "pirate"}, {"skin": "pink"}, {"cape": "yes"}, {"hat": "#000000"}):
        assert client.patch(f"/projects/{pid}", json={"look": bad}).status_code == 400
    assert client.patch(f"/projects/{pid}", json={"archived": True}).json()["archived"] is True
    assert client.get("/projects").json() == []
    assert [p["id"] for p in client.get("/projects?archived=1").json()] == [pid]
    assert client.get("/projects/p_nope").status_code == 404
    assert client.delete(f"/projects/{pid}").status_code == 204
    assert client.get(f"/projects/{pid}").status_code == 404


def test_path_frozen_and_delete_refused_once_it_has_chats(client, env, project):
    pid = project["id"]
    r = client.patch(f"/projects/{pid}", json={"path": str(env.project_dir / "sub")})
    assert r.status_code == 200 and r.json()["path"] == str(env.project_dir / "sub")
    client.post("/chats", json={"project_id": pid})
    assert client.patch(f"/projects/{pid}", json={"path": str(env.project_dir)}).status_code == 409
    assert client.delete(f"/projects/{pid}").status_code == 409
    assert client.get("/projects").json()[0]["chats"] == 1


def test_settings(client, project):
    assert client.get("/settings").json() == {"default_project": "", "chat_model": "", "dictation_url": ""}
    r = client.patch("/settings", json={"chat_model": "sonnet", "default_project": project["id"]})
    assert r.json() == {"default_project": project["id"], "chat_model": "sonnet"}
    assert client.patch("/settings", json={"default_project": "p_nope"}).status_code == 400
    assert client.patch("/settings", json={"chat_model": ""}).json()["chat_model"] == ""
    assert client.get("/settings").json()["chat_model"] == ""


def test_null_fields_on_create_mean_not_given(client, tmp_path):
    d = tmp_path / "nulls"
    d.mkdir()
    r = client.post("/projects", json={"path": str(d), "name": None, "kind": None,
                                       "color": None, "machine": None})
    assert r.status_code in (200, 201), r.text
    p = r.json()
    assert p["name"] == "nulls"
    assert p["color"].startswith("#")


def test_a_new_project_makes_its_folder(client, env):
    where = env.tmp / "work"
    where.mkdir()
    r = client.post("/projects", json={"path": str(where / "my app"), "name": "My App", "create": True})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["name"] == "My App" and p["path"] == str(where / "my app")
    assert (where / "my app" / ".git").is_dir()
    plain = client.post("/projects", json={"path": str(where / "notes"), "create": True, "git": False}).json()
    assert (where / "notes").is_dir() and not (where / "notes" / ".git").exists() and plain["name"] == "notes"
    # An empty folder already there is fine; one with things in it is Add, not New.
    (where / "empty").mkdir()
    assert client.post("/projects", json={"path": str(where / "empty"), "create": True}).status_code == 200
    (where / "full").mkdir()
    (where / "full" / "x.txt").write_text("x")
    r = client.post("/projects", json={"path": str(where / "full"), "create": True})
    assert r.status_code == 409 and "already there" in r.json()["detail"]
    for bad, code in ((str(where / "nope" / "deep"), 400), (str(where / ".hidden"), 400), ("/etc/party-test", 403)):
        assert client.post("/projects", json={"path": bad, "create": True}).status_code == code, bad
