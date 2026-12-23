import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from party_server import new_app


@pytest.fixture
def on(env, tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text("build it")
    apps = tmp_path / "apps"
    apps.mkdir()
    return dict(new_app_skill=str(skill), new_app_dir=str(apps)), apps, str(skill)


def test_one_sentence_makes_a_project_and_starts_its_chat(env, on):
    cfg, apps, skill = on
    c = env.client(**cfg)
    r = c.post("/new-app", json={"text": "Make me a stopwatch called Lap Dog"})
    assert r.status_code == 200, r.text
    p, chat = r.json()["project"], r.json()["chat"]
    assert (p["name"], p["path"], p["kind"]) == ("Lap Dog", str(apps / "lap-dog"), "app")
    assert (apps / p["path"].rsplit("/", 1)[1] / ".git").is_dir()
    assert chat["project_id"] == p["id"] and chat["title"].startswith("Make me a stopwatch")
    said = c.get(f"/chats/{chat['id']}").json()["messages"][0]["text"]
    assert said.startswith("Make me a stopwatch called Lap Dog") and skill in said
    assert p["id"] in [x["id"] for x in c.get("/projects").json()]
    # The same name again does not land in the first one's folder.
    again = c.post("/new-app", json={"text": "Make me a stopwatch called Lap Dog"}).json()["project"]
    assert again["path"] == p["path"] + "-2" and again["name"] == p["name"] + " 2"


def test_off_without_instructions_and_nothing_is_made(env, on):
    cfg, apps, _ = on
    assert env.client().post("/new-app", json={"text": "x"}).status_code == 501
    c = env.client(**cfg)
    assert c.post("/new-app", json={"text": "  "}).status_code == 400
    assert c.post("/new-app", json={"text": "x" * 20_001}).status_code == 400
    c = env.client(**{**cfg, "new_app_skill": "/nowhere/SKILL.md"})
    assert c.post("/new-app", json={"text": "x"}).status_code == 500
    assert list(apps.iterdir()) == []


def test_it_is_built_on_the_model_asked_for(env, on):
    cfg, apps, _ = on
    c = env.client(**cfg)
    assert c.post("/new-app", json={"text": "a timer", "model": "m_gone"}).status_code == 400
    assert list(apps.iterdir()) == []
    assert c.post("/new-app", json={"text": "a timer", "model": "claude:sonnet"}).json()["chat"]["model"] == "claude:sonnet"
    assert c.post("/new-app", json={"text": "a timer"}).json()["chat"]["model"] == ""


def test_names():
    assert new_app.clean_name('"Tip Split"\n') == "Tip Split"
    assert new_app.clean_name("Here is a long sentence instead of a name") == ""
    assert new_app.clean_name("../../etc") == "etc"
    assert new_app.clean_name("水") == ""
    assert new_app.from_words("an app that tracks watering plants") == "Watering Plants"
    assert new_app.from_words("a timer called Lap Dog please") == "Lap Dog"
    assert new_app.from_words("???") == "New App"


def test_a_project_that_is_not_a_phone_app(env, on):
    cfg, apps, skill = on
    c = env.client(**{**cfg, "new_app_skill": ""})      # it needs no app instructions
    r = c.post("/new-project", json={"text": "A website called Tide Log", "model": "claude:sonnet"})
    assert r.status_code == 200, r.text
    p, chat = r.json()["project"], r.json()["chat"]
    assert (p["name"], p["path"], p["kind"]) == ("Tide Log", str(apps / "tide-log"), "other")
    assert (apps / "tide-log" / ".git").is_dir() and chat["model"] == "claude:sonnet"
    said = c.get(f"/chats/{chat['id']}").json()["messages"][0]["text"]
    assert said.startswith("A website called Tide Log") and "not a phone app" in said and skill not in said
    # With the app instructions set, it still does not point at them.
    c = env.client(**cfg)
    other = c.post("/new-project", json={"text": "???"}).json()
    assert other["project"]["name"] == "New Project"
    assert skill not in c.get(f"/chats/{other['chat']['id']}").json()["messages"][0]["text"]
    made = len(list(apps.iterdir()))
    assert c.post("/new-project", json={"text": " "}).status_code == 400
    assert c.post("/new-project", json={"text": "a site", "model": "m_gone"}).status_code == 400
    assert len(list(apps.iterdir())) == made


def test_a_small_model_names_it(env, on):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            b = json.dumps({"choices": [{"message": {"content": "Planta"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{s.server_port}"
        assert new_app.ask_name(url, "small", "track my plants") == "Planta"
    finally:
        s.shutdown()
        s.server_close()
    assert new_app.ask_name(url, "small", "track my plants") == ""      # down
    assert new_app.ask_name("", "small", "x") == ""
