"""The setup conversation for a new competition (competition_draft.py)."""
from party_server import competition_draft as cd


def test_parse_reply_takes_the_last_draft_and_cuts_it_from_the_reply():
    text = 'Drafted it.\n<draft>{"title": "Old", "build": "x"}</draft>\nMore.\n<draft>{"title": " Fastest  Nano ", "build": "Make it fast.", "judge_by": "tok/s", "ready": true}</draft>'
    reply, d = cd.parse_reply(text, None)
    assert reply == "Drafted it.\n\nMore."
    assert (d.title, d.build, d.judge_by, d.ready) == ("Fastest Nano", "Make it fast.", "tok/s", True)


def test_parse_reply_keeps_the_previous_draft_on_bad_json_or_an_open_block():
    prev = cd.Draft(title="T", build="B", judge_by="J", ready=True)
    reply, d = cd.parse_reply("What should it optimise?\n<draft>{not json}</draft>", prev)
    assert reply == "What should it optimise?" and d.title == "T" and d.build == "B"
    reply, d = cd.parse_reply("Sure.\n<draft>{\"title\": \"cut off", prev)
    assert reply == "Sure." and d.build == "B"


def test_not_ready_without_a_build_and_judge_by_capped():
    _, d = cd.parse_reply('<draft>{"title": "X", "build": "", "judge_by": "%s", "ready": true}</draft>' % ("j" * 900), None)
    assert d.ready is False and len(d.judge_by) == cd.JUDGE_MAX


def test_draft_route_sends_settings_and_context_and_falls_back(env, monkeypatch):
    client = env.client(gateway="http://gw")
    project = client.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()
    (env.project_dir / "README.md").write_text("# Proj\nA thing that renders bodies.\n")
    seen = []

    def fake(gateway, model, messages):
        seen.append((model, messages))
        if model == "claude:sonnet":
            raise OSError("down")
        return 'One question: what matters most?\n<draft>{"title": "Body model", "build": "Draw the body.", "judge_by": "", "ready": false}</draft>'

    monkeypatch.setattr(cd, "ask", fake)
    r = client.post(f"/projects/{project['id']}/competitions/draft", json={
        "messages": [{"role": "user", "text": "a competition for the body renderer"}],
        "settings": {"competitors": ["Claude Opus", "Local Qwen"], "judge": "Fable", "rounds": 3},
    })
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["reply"] == "One question: what matters most?"
    assert j["draft"]["title"] == "Body model" and j["model"] == "role:smart"
    system = seen[-1][1][0]["content"]
    assert "Claude Opus, Local Qwen" in system and "renders bodies" in system
    assert seen[-1][1][1] == {"role": "user", "content": "a competition for the body renderer"}


def test_draft_route_without_a_gateway_says_so(client, project):
    r = client.post(f"/projects/{project['id']}/competitions/draft", json={"messages": [{"role": "user", "text": "hi"}]})
    assert r.status_code == 503


def test_draft_route_needs_words(client, project):
    r = client.post(f"/projects/{project['id']}/competitions/draft", json={"messages": []})
    assert r.status_code == 400


def test_a_restarting_gateway_is_waited_for(monkeypatch):
    import io
    import urllib.error

    import pytest
    from fastapi import HTTPException
    tries = []

    def answers(after):
        def urlopen(req, timeout):
            tries.append(1)
            if len(tries) <= after:
                raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))
            return io.BytesIO(b'{"choices": [{"message": {"content": "hello"}}]}')
        return urlopen

    monkeypatch.setattr(cd.time, "sleep", lambda s: None)
    monkeypatch.setattr(cd.urllib.request, "urlopen", answers(after=3))
    assert cd.ask("http://gw", "m", []) == "hello" and len(tries) == 4
    monkeypatch.setattr(cd, "RESTART_WAIT", 0)
    tries.clear()
    monkeypatch.setattr(cd.urllib.request, "urlopen", answers(after=99))
    with pytest.raises(HTTPException) as e:
        cd.ask("http://gw", "m", [])
    assert e.value.status_code == 503 and "gateway is not running" in e.value.detail and len(tries) == 1
