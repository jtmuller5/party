"""The check of finished work (parties/checks.py): one, short, and never in anybody's way."""
import time
from pathlib import Path

from conftest import wait_for
from party_server.parties import checks, prompts
from test_parties import Room, commit, plain, repo, room  # noqa: F401 -- fixtures


def eng(room):
    return room.c.app.state.party.parties


def begin(room, role="researcher", name="Researcher 1"):
    room.call("create_agent", role=role, title="Dig", task="Look into the ducks")
    room.say("coordinator")
    room.until(name, "working")


def messages(room):
    return room.db("SELECT c.kind, c.pending, c.turn, c.chat_id FROM messages c JOIN party_members m ON m.checker_chat = c.chat_id"
                   " WHERE c.role = 'user' ORDER BY c.id")


def told(room, text):
    """What the coordinator is told, ending its turns until it hears [text]."""
    for _ in range(6):
        room.say("coordinator")
    return room.heard("Coordinator", text)


def checking(room, n=1):
    """Wait until the nth check runs."""
    wait_for(lambda: len(room.runs("You check the work")) >= n)
    return wait_for(lambda: next((r for r in messages(room) if r["pending"]
                                  and eng(room).app.runner.running_turn(r["chat_id"]) == r["turn"]
                                  and r["chat_id"] in eng(room).checks_since), None))


def test_nobody_waits_for_a_check(env, client, project):
    room = Room(env, client, project, max_agents=1)
    begin(room)
    room.call("create_agent", role="researcher", title="Next", task="n")
    assert room.agent("Researcher 2")["status"] == "queued"
    room.say("member", "It is the cable.")
    told = room.heard("Coordinator", "Researcher 1 finished")
    assert "It is the cable." in told and "is reading the work now" in told
    room.until("Researcher 2", "working")                      # the place is free
    assert room.agent("Researcher 1")["status"] == "checking"
    assert "still at work: Researcher 1" in room.call("finish", code=409, summary="s")


def test_going_back_to_work_ends_the_check(room):
    begin(room)
    room.say("member", "first report")
    checking(room)
    room.call("message_agent", agent="Researcher 1", message="also the geese")
    wait_for(lambda: [r["kind"] for r in messages(room)] == ["dropped"] and not room.db("SELECT 1 FROM chats WHERE title LIKE 'Checker%' AND busy = 1"))
    assert room.agent("Researcher 1")["status"] == "working" and room.agent("Researcher 1")["check_state"] == ""
    room.say("member", "second report")
    checking(room, 2)
    room.say("checker", "OK: both")
    assert room.until("Researcher 1", "done")["check_state"] == "ok"
    assert [r["kind"] for r in messages(room)] == ["dropped", "check"]
    assert [c["kind"] for c in room.thread(1)["comments"]] == ["result", "result", "check"]
    assert "<report>\nsecond report\n</report>" in room.runs("You check the work")[-1]["prompt"]


def test_a_new_check_replaces_the_one_that_runs(room):
    begin(room)
    room.say("member", "report")
    checking(room)
    member = room.db("SELECT id FROM party_members")[0]["id"]
    checks.start(eng(room), member)
    checking(room, 2)
    assert [(r["kind"], r["pending"]) for r in messages(room)] == [("dropped", 0), ("check", 1)]
    assert room.agent("Researcher 1")["status"] == "checking"
    room.say("checker", "OK: fine")
    room.until("Researcher 1", "done")


def test_a_check_that_takes_too_long_is_asked_for_its_verdict(room, monkeypatch):
    begin(room)
    room.say("member", "report")
    checking(room)
    checks.tick(eng(room), time.time())
    assert [r["kind"] for r in messages(room)] == ["check"]     # there is time left
    checks.tick(eng(room), time.time() + checks.SECONDS + 1)
    wait_for(lambda: len(room.runs("You check the work")) == 2)
    first, last = room.runs("You check the work")
    assert "--resume" in last["argv"] and "--resume" not in first["argv"] and "Your time is up" in last["prompt"]
    room.say("checker", "FLAG: the cable was never looked at")
    assert "cable was never looked at" in room.heard("Researcher 1", "Your checker flagged")
    assert "went back to Researcher 1" in told(room, "flagged \"Dig\"")
    assert [r["kind"] for r in messages(room)] == ["cut", "last"]


def test_a_check_that_never_answers_is_no_check(room):
    begin(room)
    room.say("member", "report")
    checking(room)
    checks.tick(eng(room), time.time() + checks.SECONDS + 1)
    wait_for(lambda: len(room.runs("You check the work")) == 2)
    checking(room, 2)
    checks.tick(eng(room), time.time() + checks.LAST_SECONDS + 1)
    a = room.until("Researcher 1", "done")
    assert (a["check_state"], a["check_note"]) == ("unclear", "It ran out of time")
    assert "NOT CHECKED" in told(room, "NOT CHECKED")


def test_too_many_steps_only_count_before_another_tool(room, monkeypatch):
    begin(room)
    room.say("member", "report")
    r = checking(room)
    wait_for(lambda: room.db("SELECT 1 FROM steps WHERE chat_id = ?", r["chat_id"]))
    monkeypatch.setattr(checks, "STEPS", 1)
    tool = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read"}]}}
    words = {"type": "assistant", "message": {"content": [{"type": "text", "text": "OK: fine"}]}}
    with eng(room).app.conn() as conn:
        assert checks.too_many(conn, r["chat_id"], r["turn"], tool) and not checks.too_many(conn, r["chat_id"], r["turn"], words)
    eng(room).observe_event(r["chat_id"], tool, r["turn"], "check")
    wait_for(lambda: [x["kind"] for x in messages(room)] == ["cut", "last"])


def test_only_checked_work_is_merged(env, client, project):
    repo(env.project_dir)
    room = Room(env, client, project)
    begin(room, "engineer", "Engineer 1")
    folder = Path(room.db("SELECT workdir FROM party_members")[0]["workdir"])
    (folder / "a.txt").write_text("two\n")
    commit(folder)
    room.say("member", "changed it")
    checking(room)
    assert "still reading" in room.call("merge_agent", code=409, agent="Engineer 1")
    for n in range(checks.ROUNDS):
        room.say("checker", "FLAG: one is missing")
        room.until("Engineer 1", "working")
        room.say("member", f"it is not {n}")
        checking(room, n + 2)
    room.say("checker", "FLAG: one is missing")
    assert "STILL FLAGS" in told(room, "STILL FLAGS")
    assert "one is missing" in room.call("merge_agent", code=409, agent="Engineer 1")
    assert "Merged" in room.call("merge_agent", agent="Engineer 1", overrule=True)


def test_a_passed_check_wakes_the_coordinator_only_when_it_has_to(room):
    begin(room)
    room.call("create_agent", role="researcher", title="Other", task="o")
    room.until("Researcher 2", "working")
    room.say("member", "report")
    room.heard("Coordinator", "finished")
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    room.say("checker", "OK: fine")
    wait_for(lambda: any(a["status"] == "done" for a in room.get()["agents"]))
    time.sleep(0.3)
    assert not room.get()["party"]["coordinator_busy"]          # the other one still works, and wakes it
    room.say("member", "report")
    room.heard("Coordinator", "passed")
    room.say("coordinator")
    room.say("checker", "OK: fine too")
    room.heard("Coordinator", "fine too")                       # nothing else would


def test_a_long_history_is_a_file(room, monkeypatch):
    monkeypatch.setattr(checks, "STEPS_SHOWN", 2)
    begin(room)
    chat = room.agent("Researcher 1")["chat_id"]
    with eng(room).app.conn() as conn:
        for n in range(9):
            conn.execute("INSERT INTO steps (chat_id, turn, kind, name, summary, tool_id, created_at) VALUES (?, 1, 'tool', 'Bash', ?, '', 0)", (chat, f"cmd-{n}"))
        conn.commit()
    room.say("member", "report")
    checking(room)
    run = room.runs("You check the work")[0]
    kept = Path(run["argv"][run["argv"].index("--add-dir") + 1])
    assert "cmd-4" in (kept / "steps.txt").read_text() and "cmd-4" not in run["prompt"] and str(kept / "steps.txt") in run["prompt"]
    assert room.c.delete(f"/parties/{room.id}").status_code == 200 and not kept.exists()


def test_a_restart_begins_one_check_anew(env, client, project):
    room = Room(env, client, project)
    begin(room)
    room.say("member", "report")
    checking(room)
    client.__exit__(None, None, None)
    env.clients.remove(client)
    room.c = env.client()
    wait_for(lambda: len(messages(room)) == 2 and [r["kind"] for r in messages(room) if r["pending"]] == ["check"])
    room.say("checker", "OK: fine")
    room.say("checker", "OK: fine")
    room.until("Researcher 1", "done")


def test_the_checker_is_told_to_be_quick():
    words = prompts.checker({"name": "Ada", "role": "engineer"}, checks.SECONDS, checks.STEPS)
    assert "BE QUICK. You have 10 minutes and about 40 steps" in words
