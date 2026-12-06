import io
import json
import os
import subprocess
import sys
import time

from party_cli import client, hook


def transcript(tmp_path):
    lines = [
        {"type": "user", "message": {"content": "old prompt https://github.com/o/r/pull/1"}},
        {"type": "user", "message": {"content": [{"type": "text", "text": "open a PR"}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                                                       "input": {"command": "gh pr create"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result",
                                                  "content": "https://github.com/acme/app/pull/42"}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Opened **PR 42**."}]}},
        {"type": "ai-title", "aiTitle": "Open the PR"},
    ]
    p = tmp_path / "t.jsonl"
    p.write_text("skipped partial first line\n" + "\n".join(json.dumps(l) for l in lines) + "\n")
    return str(p)


def test_stop_event_posts_everything(stub, tmp_path):
    stub.routes[("POST", "/agents/hook")] = (200, {"ok": True})
    (tmp_path / "claude" / "sessions").mkdir(parents=True)
    (tmp_path / "claude" / "sessions" / "123.json").write_text(json.dumps(
        {"pid": 123, "sessionId": "s1", "name": "Fix login", "nameSource": "user",
         "bridgeSessionId": "session_01X"}))
    event = {"session_id": "s1", "hook_event_name": "Stop", "cwd": str(tmp_path),
             "transcript_path": transcript(tmp_path)}
    hook.run(io.StringIO(json.dumps(event)))
    req = stub.requests[0]
    assert req["method"] == "POST" and req["path"] == "/agents/hook" and req["auth"] == "Bearer tok"
    b = req["body"]
    assert b["session_id"] == "s1" and b["hook_event_name"] == "Stop" and b["machine"]
    assert b["last_text"] == "Opened PR 42."
    assert b["links"] == [{"url": "https://github.com/acme/app/pull/42", "label": "PR #42 app"}]
    assert (b["name"], b["name_source"], b["bridge"], b["attended"]) == ("Fix login", "user", "session_01X", True)
    # It remembered the session for party-ask in this folder.
    os.chdir(tmp_path)
    assert client.current_session() == "s1"


def test_ai_title_when_no_user_name(stub, tmp_path):
    stub.routes[("POST", "/agents/hook")] = (200, {})
    hook.run(io.StringIO(json.dumps({"session_id": "s2", "hook_event_name": "SessionEnd",
                                     "cwd": str(tmp_path), "transcript_path": transcript(tmp_path)})))
    b = stub.requests[0]["body"]
    assert (b["name"], b["name_source"]) == ("Open the PR", "ai") and "last_text" not in b


def run_hook(stdin: str, env_extra=None, timeout=10):
    env = {**os.environ, **(env_extra or {})}
    t = time.time()
    p = subprocess.run([sys.executable, "-m", "party_cli.hook"], input=stdin, capture_output=True,
                       text=True, env=env, timeout=timeout)
    return p, time.time() - t


def test_never_blocks_never_prints_always_zero(stub, tmp_path):
    stub.delay = 5  # a server that hangs
    p, took = run_hook(json.dumps({"session_id": "s", "hook_event_name": "Stop", "cwd": str(tmp_path)}))
    assert p.returncode == 0 and p.stdout == "" and p.stderr == ""
    assert took < 4.5
    for bad in ("", "not json", "[]", '{"no": "session"}'):
        p, _ = run_hook(bad)
        assert p.returncode == 0 and p.stdout == "" and p.stderr == ""
    # No server at all.
    p, took = run_hook(json.dumps({"session_id": "s", "hook_event_name": "Stop"}),
                       {"PARTY_URL": "http://127.0.0.1:9"})
    assert p.returncode == 0 and p.stdout == "" and p.stderr == "" and took < 4


def test_an_unnamed_session_is_named_after_its_first_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "session_file", lambda sid: {"name": "joemuller-8c", "nameSource": "derived"})
    p = tmp_path / "t.jsonl"
    long = "I want to work on the party app.   It seems like we lost the ability to set up a custom model"
    p.write_text("\n".join(json.dumps(l) for l in [
        {"type": "queue-operation", "content": "not this"},
        {"type": "user", "isMeta": True, "message": {"content": "<system-reminder>no</system-reminder>"}},
        {"type": "user", "message": {"content": "<command-name>/clear</command-name>"}},
        {"type": "user", "message": {"content": long}},
        {"type": "user", "message": {"content": "a later prompt"}},
    ]) + "\n")
    got = hook.identity("s1", str(p))
    assert got["name_source"] == "derived"
    assert got["name"].startswith("I want to work on the party app. It seems like we lost")
    assert got["name"].endswith("…")
    assert len(got["name"]) <= 60
    # A title Claude wrote still wins, and so does a name the person gave.
    with open(p, "a") as f:
        f.write(json.dumps({"type": "ai-title", "aiTitle": "Custom models"}) + "\n")
    assert hook.identity("s1", str(p))["name"] == "Custom models"
    monkeypatch.setattr(client, "session_file", lambda sid: {"name": "Party", "nameSource": "user"})
    assert hook.identity("s1", str(p))["name"] == "Party"
