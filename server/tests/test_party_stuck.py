"""Watching for agents that repeat work or go quiet (parties/monitor.py)."""
import json
import time
from pathlib import Path

import pytest

from conftest import wait_for
from party_server.parties import monitor
from test_parties import Room, commit, plain, repo  # noqa: F401


@pytest.fixture
def room(env, client, project):
    r = Room(env, client, project)
    yield r
    r.c.post(f"/parties/{r.id}/stop")
    r.c.app.state.party.parties.shutdown()
    r.c.app.state.party.runner.shutdown()
    try:
        wait_for(lambda: not r.c.app.state.party.runner.busy_chats(), timeout=3)
    except AssertionError:
        pass


def start(room, task):
    room.call("create_agent", role="researcher", title="Watch", task=task)
    agent = room.until("Researcher 1", "working")
    room.say("coordinator")
    return agent


def cleanup(room):
    room.c.post(f"/parties/{room.id}/stop")
    room.c.app.state.party.parties.shutdown()
    room.c.app.state.party.runner.shutdown()
    wait_for(lambda: not room.c.app.state.party.runner.busy_chats())


def eng(room):
    return room.c.app.state.party.parties


def age(room, chat_id, seconds):
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE party_watch SET last_activity = ?, silence_told = 0 WHERE chat_id = ?",
                     (time.time() - seconds, chat_id))
        conn.commit()


def silent_notices(room):
    return room.db("SELECT text FROM messages WHERE text LIKE '%silent for 45 minutes%'")


def test_five_identical_results_interrupt_then_mark_stuck(room):
    start(room, "FAKE:repeat")
    said = room.heard("Researcher 1", "repeated 5 times")
    assert "printf same" in said and "another way" in said
    room.until("Researcher 1", "working")
    room.say("coordinator")
    assert "repeated 5 times" in room.heard("Coordinator", "repeated 5 times")
    room.until("Researcher 1", "stuck")
    assert "repeated" in room.agent("Researcher 1")["failure_reason"]
    assert "still at work" in room.call("finish", code=409, summary="x")
    cleanup(room)


def test_changing_poll_results_are_not_repetition(room):
    start(room, "FAKE:changing-poll")
    wait_for(lambda: room.db("SELECT 1 FROM party_watch LIMIT 1"))
    assert not room.db("SELECT 1 FROM messages WHERE text LIKE '%repeated 5 times%'")
    room.say("member", "Polling is done.")
    room.until("Researcher 1", "checking")
    cleanup(room)


def test_an_edit_between_identical_commands_is_not_repetition(room):
    start(room, "FAKE:edit-between")
    wait_for(lambda: room.db("SELECT 1 FROM party_watch LIMIT 1"))
    assert not room.db("SELECT 1 FROM messages WHERE text LIKE '%repeated 5 times%'")
    room.say("member", "The edit is done.")
    room.until("Researcher 1", "checking")
    cleanup(room)


def test_silence_wakes_the_coordinator_once_without_interrupting(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER + 1)
    monitor.tick(eng(room), time.time())
    room.say("coordinator")
    said = room.heard("Coordinator", "silent for 45 minutes")
    assert "Researcher 1" in said and "ls -la" in said
    assert room.agent("Researcher 1")["status"] == "working"
    assert not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND text LIKE '%silent for 45 minutes%'", chat)
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    monitor.tick(eng(room), time.time())
    assert len(silent_notices(room)) == 1
    cleanup(room)


def test_wait_for_a_job_or_time_is_exempt(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    room.call("wait_for", who="Researcher 1", what="a long render", minutes=30)
    room.say("member", "Later.")
    room.until("Researcher 1", "waiting")
    age(room, chat, monitor.SILENCE_AFTER + 1)
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_an_agent_queued_for_a_place_is_exempt(env, client, project):
    room = Room(env, client, project, max_agents=1)
    room.call("create_agent", role="researcher", title="First", task="ordinary work")
    room.until("Researcher 1", "working")
    room.say("coordinator")
    room.call("create_agent", role="researcher", title="Second", task="next")
    assert room.agent("Researcher 2")["status"] == "queued"
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_a_long_command_with_output_is_not_silent(room):
    start(room, "FAKE:long-output")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER - 1)
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    with room.c.app.state.party.conn() as conn:
        monitor.observe(conn, chat, {"type": "assistant", "message": {"content": [{"type": "text", "text": "still running"}]}}, 1)
        conn.commit()
    age(room, chat, monitor.SILENCE_AFTER + 1)
    with room.c.app.state.party.conn() as conn:
        monitor.observe(conn, chat, {"type": "assistant", "message": {"content": [{"type": "text", "text": "output again"}]}}, 1)
        conn.commit()
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


@pytest.mark.parametrize("role,name", [("researcher", "Researcher 1"), ("verifier", "Verifier 1")])
def test_reading_and_thinking_progress_is_not_silence(room, role, name):
    room.call("create_agent", role=role, title="Read", task="ordinary work")
    room.until(name, "working")
    room.say("coordinator")
    chat = room.agent(name)["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER - 1)
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_restart_recovers_without_a_silence_notice(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER + 1)
    eng(room).recover()
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    assert room.agent("Researcher 1")["status"] == "working"
    cleanup(room)


def test_user_stop_is_not_overridden(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER + 1)
    room.call("stop_agent", agent="Researcher 1")
    monitor.tick(eng(room), time.time())
    assert room.agent("Researcher 1")["status"] == "stopped"
    assert not silent_notices(room)
    cleanup(room)


def test_coordinator_silence_stalls_the_party(room):
    chat = room.get()["party"]["coordinator_chat"]
    wait_for(lambda: room.get()["party"]["coordinator_busy"])
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    age(room, chat, monitor.SILENCE_AFTER + 1)
    monitor.tick(eng(room), time.time())
    assert room.get()["party"]["status"] == "stalled"
    assert "silent for 45 minutes" in room.get()["party"]["note"]
    assert room.c.get("/notifications").json()
    cleanup(room)


def test_context_failure_has_a_plain_reason(room):
    start(room, "FAKE:context-error")
    room.until("Researcher 1", "failed")
    assert "context is too full" in room.agent("Researcher 1")["failure_reason"]
    assert room.agent("Researcher 1")["status"] == "failed"
    cleanup(room)


def test_retry_exhaustion_has_a_plain_reason(room):
    start(room, "FAKE:retry-error")
    room.until("Researcher 1", "failed")
    assert "after 10 retries" in room.agent("Researcher 1")["failure_reason"]
    cleanup(room)


def test_a_short_outage_can_recover(room):
    start(room, "FAKE:api-recover")
    room.say("member", "Recovered.")
    room.until("Researcher 1", "checking")
    assert room.agent("Researcher 1")["failure_reason"] == ""
    cleanup(room)


def test_real_log_ending_is_a_context_failure():
    path = Path.home() / ".claude/projects/-home-joemuller-projects-mindpanel-pt-3b034c19-pixel/3721ba20-0f90-4d91-a698-2e8a8d8e6be8.jsonl"
    events = []
    if path.exists():
        events = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
        events = [e for e in events if e.get("type") == "system" and e.get("subtype") == "api_error"][-10:]
    if not events:
        events = [{"type": "system", "subtype": "api_error", "retryAttempt": 1, "maxRetries": 10,
                   "error": {"formatted": "input length and max_tokens exceed context limit"}}]
    reasons = [monitor.terminal_error(e) for e in events]
    assert all("context is too full" in reason for reason in reasons)


def test_coordinator_context_failure_stalls_the_party(room):
    chat = room.get()["party"]["coordinator_chat"]
    room.say("coordinator", "Plan posted.")
    assert room.c.post(f"/chats/{chat}/messages", json={"text": "FAKE:context-error"}).status_code == 202
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "context is too full" in room.get()["party"]["note"]
    cleanup(room)


def test_file_edit_and_commit_reset_silence(env, client, project):
    repo(env.project_dir)
    room = Room(env, client, project)
    room.call("create_agent", role="engineer", title="Edit", task="ordinary work")
    room.until("Engineer 1", "working")
    room.say("coordinator")
    chat = room.agent("Engineer 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ?", chat))
    workdir = room.db("SELECT workdir FROM party_members WHERE party_id = ? AND name = 'Engineer 1'", room.id)[0]["workdir"]
    age(room, chat, monitor.SILENCE_AFTER + 1)
    (Path(workdir) / "a.txt").write_text("changed without a commit\n")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    age(room, chat, monitor.SILENCE_AFTER + 1)
    commit(workdir, "a new commit")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_a_forum_post_resets_silence(room):
    start(room, "ordinary work")
    agent = room.agent("Researcher 1")
    age(room, agent["chat_id"], monitor.SILENCE_AFTER + 1)
    room.call("forum_comment", who="Researcher 1", thread=agent["thread_id"], body="A new finding")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_coordinator_repetition_stalls_the_party(room):
    chat = room.get()["party"]["coordinator_chat"]
    room.say("coordinator", "Plan posted.")
    assert room.c.post(f"/chats/{chat}/messages", json={"text": "FAKE:repeat"}).status_code == 202
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "repeated the same tool" in room.get()["party"]["note"]
    cleanup(room)
