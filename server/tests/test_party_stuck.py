"""Watching for agents that repeat work or go quiet (parties/monitor.py)."""
import json
import time
from pathlib import Path

import pytest

from conftest import wait_for
from party_server.config import SILENCE_AFTER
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


def settled(room, chat_id):
    """The fake has said all it will before it holds: nothing more moves its clock."""
    wait_for(lambda: room.db("SELECT 1 FROM party_watch WHERE chat_id = ? AND pending LIKE '%README.md%'", chat_id)
             and room.db("SELECT 1 FROM steps WHERE chat_id = ? AND name = 'Bash'", chat_id))


def age(room, chat_id, seconds):
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE party_watch SET last_activity = ?, silence_told = 0 WHERE chat_id = ?",
                     (time.time() - seconds, chat_id))
        conn.commit()


def silent_notices(room):
    return room.db("SELECT text FROM messages WHERE text LIKE '%nothing new for 45 minutes%'")


def party_says(room, chat, text):
    """A turn Party starts, as when an agent's result wakes the coordinator."""
    with room.c.app.state.party.conn() as conn:
        kicks = []
        eng(room)._say(type("Tx", (), {"conn": conn, "kicks": kicks}), chat, text)
        conn.commit()
    room.c.app.state.party.runner.kick(chat)


def interruptions(room):
    return room.db("SELECT text FROM messages WHERE text LIKE 'The Coordinator writes%Party stopped%'"
                   " OR text LIKE '%Party stopped you because%'")


def test_five_identical_results_interrupt_then_mark_stuck(room):
    start(room, "FAKE:repeat")   # twelve in the pipe: what follows the fifth does not count
    said = room.heard("Researcher 1", "Party stopped you")
    assert "gave the same answer 5 times" in said and "printf same" in said
    assert "another way" in said and "wait_for" in said
    assert room.agent("Researcher 1")["status"] == "working"
    room.until("Researcher 1", "stuck")
    room.say("coordinator")
    assert "printf same" in room.agent("Researcher 1")["failure_reason"]
    assert "is stuck" in room.heard("Coordinator", "is stuck")
    assert len(interruptions(room)) == 1
    assert "still at work" in room.call("finish", code=409, summary="x")
    room.call("stop_agent", agent="Researcher 1")
    cleanup(room)


def test_parallel_calls_are_one_step(room):
    start(room, "FAKE:parallel:4")   # eight calls, four steps
    room.say("member", "Read them.")
    room.until("Researcher 1", "checking")
    assert not interruptions(room)
    cleanup(room)


def test_the_fifth_parallel_step_interrupts(room):
    start(room, "FAKE:parallel:6")
    assert "2 tools" in room.heard("Researcher 1", "Party stopped you")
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
    settled(room, chat)
    age(room, chat, SILENCE_AFTER + 1)
    monitor.tick(eng(room), time.time())
    room.say("coordinator")
    said = room.heard("Coordinator", "nothing new for 45 minutes")
    assert "Researcher 1" in said and "ls -la" in said
    assert room.agent("Researcher 1")["status"] == "working"
    assert not room.db("SELECT 1 FROM messages WHERE chat_id = ? AND text LIKE '%nothing new for 45 minutes%'", chat)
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
    age(room, chat, SILENCE_AFTER + 1)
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
    wait_for(lambda: room.db("SELECT 1 FROM steps WHERE chat_id = ? AND summary = 'output 19'", chat))
    age(room, chat, SILENCE_AFTER - 1)
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    with room.c.app.state.party.conn() as conn:
        monitor.observe(conn, chat, {"type": "assistant", "message": {"content": [{"type": "text", "text": "still running"}]}}, 1)
        conn.commit()
    age(room, chat, SILENCE_AFTER + 1)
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
    settled(room, chat)
    age(room, chat, SILENCE_AFTER - 1)
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_restart_recovers_without_a_silence_notice(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    settled(room, chat)
    eng(room).recover()
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    assert room.agent("Researcher 1")["status"] == "working"
    cleanup(room)


def test_user_stop_is_not_overridden(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    settled(room, chat)
    age(room, chat, SILENCE_AFTER + 1)
    room.call("stop_agent", agent="Researcher 1")
    monitor.tick(eng(room), time.time())
    assert room.agent("Researcher 1")["status"] == "stopped"
    assert not silent_notices(room)
    cleanup(room)


def test_coordinator_silence_only_tells_the_user_once(room):
    chat = room.get()["party"]["coordinator_chat"]
    wait_for(lambda: room.get()["party"]["coordinator_busy"])
    settled(room, chat)
    age(room, chat, SILENCE_AFTER + 1)
    monitor.tick(eng(room), time.time())
    monitor.tick(eng(room), time.time())
    party = room.get()["party"]
    assert party["status"] == "running" and party["coordinator_busy"]
    assert len([n for n in room.c.get("/notifications").json() if n["title"] == "Coordinator silent"]) == 1
    cleanup(room)


def test_a_coordinator_between_turns_is_not_silent(room):
    chat = room.get()["party"]["coordinator_chat"]
    start(room, "ordinary work")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    age(room, chat, SILENCE_AFTER * 3)
    monitor.tick(eng(room), time.time())
    assert not [n for n in room.c.get("/notifications").json() if n["title"] == "Coordinator silent"]
    assert room.get()["party"]["status"] == "running"
    cleanup(room)


def test_context_failure_has_a_plain_reason_and_a_retry_starts_afresh(room):
    start(room, "Look into the ducks.")
    first = room.agent("Researcher 1")
    room.say("member", "FAKE: nothing yet")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK")
    room.until("Researcher 1", "done")
    room.say("coordinator")
    room.call("message_agent", agent="Researcher 1", message="FAKE:context-error")
    room.until("Researcher 1", "failed")
    assert "context is too full" in room.agent("Researcher 1")["failure_reason"]
    assert not room.db("SELECT 1 FROM chats WHERE id = ? AND session_id IS NOT NULL", first["chat_id"])
    room.call("message_agent", agent="Researcher 1", message="Try again, in smaller steps.")
    last = wait_for(lambda: [r for r in room.env.runs()
                             if r.get("event") == "start" and "smaller steps" in r["prompt"]])[-1]
    said = last["prompt"]
    assert "too full" in said and "Look into the ducks." in said and f"forum thread {first['thread_id']}" in said
    assert "--resume" not in last["argv"]
    cleanup(room)


def test_retry_exhaustion_has_a_plain_reason_and_keeps_the_session(room):
    start(room, "FAKE:retry-error")
    room.until("Researcher 1", "failed")
    assert "after 10 retries" in room.agent("Researcher 1")["failure_reason"]
    chat = room.agent("Researcher 1")["chat_id"]
    assert room.db("SELECT 1 FROM chats WHERE id = ? AND session_id IS NOT NULL", chat)
    cleanup(room)


def test_an_outage_that_recovers_on_the_last_retry_never_ends_the_turn(room):
    start(room, "FAKE:api-recover")
    room.say("member", "Recovered.")
    room.until("Researcher 1", "checking")
    assert room.agent("Researcher 1")["failure_reason"] == ""
    cleanup(room)


def test_a_fault_in_watching_never_ends_a_healthy_turn(room, monkeypatch):
    def broken(*a, **kw):
        raise AttributeError("a bad event")

    monkeypatch.setattr(monitor, "observe", broken)
    monkeypatch.setattr(monitor, "begin", broken)
    start(room, "FAKE:parallel:1")
    room.say("member", "Fine.")
    room.until("Researcher 1", "checking")
    assert room.agent("Researcher 1")["failure_reason"] == ""
    cleanup(room)


def test_coordinator_context_failure_stalls_the_party(room):
    chat = room.get()["party"]["coordinator_chat"]
    room.say("coordinator", "Plan posted.")
    assert room.c.post(f"/chats/{chat}/messages", json={"text": "FAKE:context-error"}).status_code == 202
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "context is too full" in room.get()["party"]["note"]
    assert not room.db("SELECT 1 FROM chats WHERE id = ? AND session_id IS NOT NULL", chat)
    cleanup(room)


def test_file_edit_and_commit_reset_silence(env, client, project):
    repo(env.project_dir)
    room = Room(env, client, project)
    room.call("create_agent", role="engineer", title="Edit", task="ordinary work")
    room.until("Engineer 1", "working")
    room.say("coordinator")
    chat = room.agent("Engineer 1")["chat_id"]
    settled(room, chat)
    workdir = room.db("SELECT workdir FROM party_members WHERE party_id = ? AND name = 'Engineer 1'", room.id)[0]["workdir"]
    monitor.tick(eng(room), time.time())   # what the folder looks like to begin with
    age(room, chat, SILENCE_AFTER + 1)
    (Path(workdir) / "a.txt").write_text("changed without a commit\n")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    age(room, chat, SILENCE_AFTER + 1)
    commit(workdir, "a new commit")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_a_forum_post_resets_silence(room):
    start(room, "ordinary work")
    agent = room.agent("Researcher 1")
    settled(room, agent["chat_id"])
    age(room, agent["chat_id"], SILENCE_AFTER + 1)
    room.call("forum_comment", who="Researcher 1", thread=agent["thread_id"], body="A new finding")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    cleanup(room)


def test_coordinator_repetition_interrupts_once_and_then_stalls(room):
    chat = room.get()["party"]["coordinator_chat"]
    start(room, "ordinary work")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    party_says(room, chat, "FAKE:repeat")
    wait_for(lambda: room.db("SELECT 1 FROM messages WHERE chat_id = ? AND text LIKE 'Party stopped you%'", chat))
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "same loop after I interrupted" in room.get()["party"]["note"]
    assert len(interruptions(room)) == 1
    cleanup(room)


def test_the_tick_interrupts_a_slow_loop_once(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    settled(room, chat)
    now = time.time()
    then = [now - SILENCE_AFTER - 100 + i * 100 for i in range(29)]
    history = [[f"c{i % 2}", at, at, 1, "git status"] for i, at in enumerate(then)]
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE party_watch SET window = ? WHERE chat_id = ?", (json.dumps(history), chat))
        conn.commit()
    monitor.tick(eng(room), now)
    monitor.tick(eng(room), now)
    said = room.heard("Researcher 1", "Party stopped you")
    assert "for 45 minutes it made only the same few calls" in said and "git status" in said
    assert len(interruptions(room)) == 1
    cleanup(room)


def test_a_stopped_party_and_a_crash_review_are_left_alone(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    settled(room, chat)
    age(room, chat, SILENCE_AFTER + 1)
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE parties SET crash = 'review' WHERE id = ?", (room.id,))
        conn.commit()
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE parties SET crash = '' WHERE id = ?", (room.id,))
        conn.commit()
    room.c.post(f"/parties/{room.id}/stop")
    monitor.tick(eng(room), time.time())
    assert not silent_notices(room)
    assert room.agent("Researcher 1")["status"] == "stopped"
    cleanup(room)


def test_a_stuck_agent_does_not_leave_the_party_waiting_for_nothing(room):
    start(room, "FAKE:repeat")
    room.until("Researcher 1", "stuck")
    room.say("coordinator", "Noted.")
    room.say("coordinator", "Noted.")
    assert "Researcher 1 is stuck" in room.heard("Coordinator", "Nobody is working")
    cleanup(room)


def test_the_user_writing_to_a_too_full_agent_reaches_a_briefed_new_session(room):
    start(room, "Look into the geese.")
    chat = room.agent("Researcher 1")["chat_id"]
    room.say("member", "FAKE: fine")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK")
    room.until("Researcher 1", "done")
    room.say("coordinator")
    room.call("message_agent", agent="Researcher 1", message="FAKE:context-error")
    room.until("Researcher 1", "failed")
    assert room.c.post(f"/chats/{chat}/messages", json={"text": "What happened?"}).status_code == 202
    run = wait_for(lambda: [r for r in room.env.runs() if r.get("event") == "start" and "What happened?" in r["prompt"]])[-1]
    assert "too full" in run["prompt"] and "Look into the geese." in run["prompt"] and "--resume" not in run["argv"]
    cleanup(room)
