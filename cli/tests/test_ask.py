import json
import os
import subprocess
import threading
import time

import pytest

from party_cli import ask, client
from party_cli import requests as rq


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(ask, "POLL", 0.05)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repo; the session works in a subfolder of it."""
    r = tmp_path / "repo"
    (r / "src" / "deep").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    monkeypatch.chdir(r / "src" / "deep")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    return r


def only_request(repo):
    files = list((repo / ".party" / "requests").glob("r_*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text())


def answer_later(repo, rid, status="answered", answers=None, note="", delay=0.2):
    def go():
        time.sleep(delay)
        p = repo / ".party" / "requests" / f"{rid}.json"
        r = json.loads(p.read_text())
        r.update(status=status, answers=answers or {}, note=note, answered_at=time.time())
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(r))
        os.replace(tmp, p)
    threading.Thread(target=go, daemon=True).start()


def test_ask_writes_a_request_file_without_a_server(repo, monkeypatch, capsys):
    monkeypatch.setenv("PARTY_URL", "http://127.0.0.1:9")   # nothing listening
    assert ask.run(["ask", "--question", "Which env?", "--choice", "prod", "--choice", "dev",
                    "--help-text", "pick one", "--link", "https://x.test"]) == 0
    r = only_request(repo)
    assert rq.ID.match(r["id"]) and r["version"] == 1 and r["status"] == "open"
    assert r["session_id"] == "s1" and r["title"] == "Which env?" and r["answers"] == {}
    assert r["questions"] == [{"id": "answer", "label": "Which env?", "type": "choice",
                               "options": ["prod", "dev"], "link": "https://x.test", "help": "pick one"}]
    assert r["answered_at"] is None and r["created_at"] == r["updated_at"]
    assert (repo / ".party" / "requests" / ".gitignore").read_text() == "*\n"
    out = capsys.readouterr().out
    assert f"request {r['id']}" in out and str(repo / ".party" / "requests") in out
    assert not list((repo / ".party" / "requests").glob(".*tmp"))  # atomic: no temp left


def test_ask_from_file_wait_answered(repo, tmp_path, capsys):
    f = tmp_path / "q.json"
    f.write_text(json.dumps({"title": "OAuth", "intro": "Two things", "questions": ["Client ID?", "Secretless?"]}))
    assert ask.run(["ask", str(f)]) == 0
    r = only_request(repo)
    assert r["title"] == "OAuth" and r["intro"] == "Two things"
    assert [q["id"] for q in r["questions"]] == ["q1", "q2"]
    capsys.readouterr()
    answer_later(repo, r["id"], answers={"q1": "abc", "q2": "yes"}, note="done")
    assert ask.run(["wait", r["id"], "--timeout", "10"]) == 0
    assert json.loads(capsys.readouterr().out) == {"answers": {"q1": "abc", "q2": "yes"}, "note": "done"}


def test_wait_exit_codes(repo, capsys):
    ask.run(["ask", "--question", "Ship?", "--type", "yes_no"])
    rid = only_request(repo)["id"]
    assert ask.run(["wait", rid, "--timeout", "0"]) == 2
    answer_later(repo, rid, status="dismissed", delay=0)
    time.sleep(0.1)
    assert ask.run(["wait", rid]) == 3
    with pytest.raises(rq.RequestError):
        ask.run(["wait", "r_1_abcdef"])
    with pytest.raises(rq.RequestError):
        ask.run(["wait", "../../etc/passwd"])


def test_ask_with_wait_flag(repo, capsys):
    t = threading.Thread(target=lambda: (time.sleep(0.3), answer_later(
        repo, only_request(repo)["id"], answers={"answer": True}, delay=0)))
    t.start()
    assert ask.run(["ask", "--question", "Ship?", "--type", "yes_no", "--wait", "10"]) == 0


def test_revise_reopens_and_clears(repo, tmp_path, capsys):
    ask.run(["ask", "--question", "First?"])
    rid = only_request(repo)["id"]
    answer_later(repo, rid, answers={"answer": "x"}, delay=0)
    time.sleep(0.1)
    f = tmp_path / "q.json"
    f.write_text(json.dumps([{"id": "a", "label": "Again?"}]))
    assert ask.run(["revise", rid, str(f), "--title", "New"]) == 0
    r = only_request(repo)
    assert (r["status"], r["answers"], r["answered_at"], r["title"]) == ("open", {}, None, "New")
    assert r["questions"] == [{"id": "a", "label": "Again?", "type": "text"}]


def test_list_and_show(repo, capsys):
    ask.run(["ask", "--question", "One?"])
    ask.run(["ask", "--question", "Two?"])
    capsys.readouterr()
    assert ask.run(["list"]) == 0
    out = capsys.readouterr().out
    assert "One?" in out and "Two?" in out
    rid = sorted((repo / ".party" / "requests").glob("r_*.json"))[0].stem
    assert ask.run(["show", rid]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == rid


def test_project_flag_and_cwd_fallback(tmp_path, monkeypatch, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    ask.run(["ask", "--question", "Here?"])
    assert len(list((plain / ".party" / "requests").glob("r_*.json"))) == 1
    other = tmp_path / "other"
    other.mkdir()
    ask.run(["ask", "--question", "There?", "--project", str(other)])
    rid = list((other / ".party" / "requests").glob("r_*.json"))[0].stem
    assert ask.run(["wait", rid, "--project", str(other), "--timeout", "0"]) == 2


@pytest.mark.parametrize("questions", [[], [{"id": "a"}], [{"label": "x", "type": "date"}],
                                       [{"label": "x", "type": "choice"}],
                                       [{"id": "a", "label": "x"}, {"id": "a", "label": "y"}],
                                       [{"label": "x", "link": "javascript:1"}]])
def test_bad_questions_are_refused(repo, tmp_path, questions):
    f = tmp_path / "q.json"
    f.write_text(json.dumps({"questions": questions}))
    with pytest.raises(rq.RequestError):
        ask.run(["ask", str(f)])
    assert not (repo / ".party" / "requests").exists() or not list((repo / ".party" / "requests").glob("r_*"))


def card(kind="secret", **kw):
    return {"id": 7, "session_id": "s1", "kind": kind, "title": "t", "body": kw.get("body", {}),
            "status": "open", "reply": {}, "created_at": 0}


def test_secret_goes_to_the_server(stub, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    f = tmp_path / "key.txt"
    f.write_text("s3cr3t-value\n")
    stub.routes[("POST", "/cards")] = (200, card(body={"names": ["Value"]}))
    assert ask.run(["secret", "Admin key", str(f), "--ttl", "600", "--note", "save it"]) == 0
    b = stub.requests[0]["body"]
    assert b["kind"] == "secret" and b["ttl"] == 600 and b["cwd"] == str(tmp_path)
    assert b["body"] == {"values": {"Value": "s3cr3t-value"}, "note": "save it"}
    assert "s3cr3t" not in capsys.readouterr().out
    f.write_text(json.dumps({"User": "u", "Password": "p"}))
    stub.routes[("POST", "/cards")] = (200, card(body={"names": ["User", "Password"]}))
    ask.run(["secret", "Login", str(f)])
    assert stub.requests[1]["body"]["body"]["values"] == {"User": "u", "Password": "p"}


def test_title_links(stub, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    agent = {"session_id": "s1", "machine": "box", "status": "idle", "title": "Named",
             "links": [{"url": "https://e.com"}], "cards": []}
    stub.routes[("PATCH", "/agents/s1")] = (200, agent)
    assert ask.run(["title", "Named"]) == 0
    assert stub.requests[0]["body"]["title"] == "Named"
    assert ask.run(["links", "https://e.com", "--label", "E"]) == 0
    assert stub.requests[1]["body"]["links"] == [{"url": "https://e.com", "label": "E"}]


def test_title_needs_a_session(stub, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(client, "_ancestors", lambda: [])
    with pytest.raises(SystemExit):
        ask.run(["title", "x"])


def test_session_from_claude_sessions_of_an_ancestor(stub, tmp_path, monkeypatch):
    d = tmp_path / "claude" / "sessions"
    d.mkdir(parents=True)
    (d / f"{os.getppid()}.json").write_text(json.dumps({"sessionId": "from-pid"}))
    assert client.current_session() == "from-pid"


def test_server_errors_are_reported(stub, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "v").write_text("x")
    stub.routes[("POST", "/cards")] = (400, {"detail": "no project contains /x"})
    monkeypatch.setattr("sys.argv", ["party-ask", "secret", "K", str(tmp_path / "v")])
    with pytest.raises(SystemExit) as e:
        ask.main()
    assert e.value.code == 1 and "no project contains" in capsys.readouterr().err


def drop(status="waiting", **kw):
    return {"id": "d_1", "project_id": "p_1", "label": "K", "kind": "text",
            "dest": "/home/me/k", "status": status, "size": None, **kw}


def test_drop_asks_the_server(stub, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    stub.routes[("POST", "/drops")] = (200, drop())
    assert ask.run(["drop", "OpenAI key", "--dest", "sub/key", "--hint", "starts with sk-",
                    "--note", "Platform > Keys", "--ttl", "600"]) == 0
    b = stub.requests[0]["body"]
    assert b == {"label": "OpenAI key", "kind": "text", "dest": str(tmp_path / "sub" / "key"),
                 "hint": "starts with sk-", "note": "Platform > Keys", "overwrite": False,
                 "ttl": 600, "session_id": "s1", "cwd": str(tmp_path)}
    assert "drop d_1: a todo on its project" in capsys.readouterr().out
    ask.run(["drop", "P8", "--dest", "/x/a.p8", "--file", "--overwrite"])
    assert stub.requests[1]["body"]["kind"] == "file" and stub.requests[1]["body"]["overwrite"]


@pytest.mark.parametrize("route,code,text", [
    ((200, drop("delivered", size=42)), 0, "delivered: /home/me/k (42 bytes)"),
    ((200, drop("dismissed")), 3, "dismissed"),
    ((200, drop("expired")), 4, "expired"),
    ((404, {"detail": "no such drop"}), 4, "gone"),
    ((200, drop()), 2, "still waiting"),
])
def test_wait_drop_exit_codes(stub, monkeypatch, capsys, route, code, text):
    monkeypatch.setattr(ask, "POLL", 0.01)
    stub.routes[("GET", "/drops/d_1")] = route
    assert ask.run(["wait-drop", "d_1", "--timeout", "0"]) == code
    assert text in capsys.readouterr().out


def test_drop_with_wait(stub, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    stub.routes[("POST", "/drops")] = (200, drop())
    stub.routes[("GET", "/drops/d_1")] = (200, drop("delivered", size=3))
    assert ask.run(["drop", "K", "--dest", "/home/me/k", "--wait"]) == 0
    assert capsys.readouterr().out.strip().endswith("(3 bytes)")


def test_close_marks_it_answered_and_ends_a_wait(repo, capsys):
    ask.run(["ask", "--question", "Which bucket?", "--choice", "prod", "--choice", "staging"])
    rid = only_request(repo)["id"]
    assert ask.run(["close", rid, "--answers", '{"answer": "prod"}']) == 0
    r = only_request(repo)
    assert (r["status"], r["answers"], r["note"]) == ("answered", {"answer": "prod"}, "Answered in the chat")
    assert r["answered_at"]
    capsys.readouterr()
    assert ask.run(["wait", rid, "--timeout", "0"]) == 0
    assert json.loads(capsys.readouterr().out) == {"answers": {"answer": "prod"}, "note": "Answered in the chat"}
    # With nothing to record, it is still closed.
    ask.run(["ask", "--question", "Second?"])
    rid2 = next(x["id"] for x in ask.rq.list_requests(repo))
    assert ask.run(["close", rid2]) == 0 and ask.rq.list_requests(repo) == []
    with pytest.raises(SystemExit):
        ask.run(["close", rid2, "--answers", "not json"])
