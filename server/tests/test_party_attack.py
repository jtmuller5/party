"""What a tester who had not seen the watcher found wrong with it. All of it goes through
the real runner and a real pipe; the fake CLI prints what each test scripts."""
import json
import subprocess
import threading
import time
from pathlib import Path

from conftest import wait_for
from party_server import steps
from party_server.parties import monitor, workspace
from test_parties import Room, commit, plain, repo  # noqa: F401
from test_party_stuck import age, cleanup, eng, party_says, room, start  # noqa: F401

LONG_AGO = 2700 + 60


def call(command="cat status", result="still running", name="Bash", inp=None, parent=None, mid=None, error=False):
    call.n = getattr(call, "n", 0) + 1
    tid = f"s{call.n}"
    ev = {"type": "assistant", "parent_tool_use_id": parent, "message": {"id": mid or f"msg{call.n}", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": inp if inp is not None else {"command": command}}]}}
    return [ev, {"type": "user", "parent_tool_use_id": parent, "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": error}]}}]


def said(text="done"):
    return [{"type": "assistant", "message": {"id": f"text-{text}", "content": [{"type": "text", "text": text}]}}]


def script(room, name, *parts):
    events = [e for part in parts for e in (part if isinstance(part, list) else [part])]
    (Path(room.env.tmp) / f"{name}.json").write_text(json.dumps(events))


def gate(room, name):
    (Path(room.env.tmp) / name).write_text("")


def told(room, chat=None):
    """The watcher's interruptions, of one chat or of all."""
    rows = room.db("SELECT chat_id, text FROM messages WHERE role = 'user' AND (text LIKE 'Party stopped you%'"
                   " OR text LIKE '%\n\nParty stopped you%')")
    return [r for r in rows if chat in (None, r["chat_id"])]


def prompts(room, part):
    return [r for r in room.env.runs() if r.get("event") == "start" and part in r["prompt"]]


def post(room, chat, text):
    assert room.c.post(f"/chats/{chat}/messages", json={"text": text}).status_code == 202


def pushes(room, title):
    return [n for n in room.c.get("/notifications").json() if n["title"] == title]


def watched(room, chat, part):
    wait_for(lambda: room.db("SELECT 1 FROM steps WHERE chat_id = ? AND summary LIKE ?", chat, f"%{part}%"))


def silent_for(room, chat, seconds=LONG_AGO):
    """Move a chat's clock back, keeping what it has been told."""
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE party_watch SET last_activity = ? WHERE chat_id = ?", (time.time() - seconds, chat))
        conn.commit()


def finished_agent(room, task="Look into the ducks."):
    start(room, task)
    agent = room.agent("Researcher 1")
    room.say("member", "Found them.")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK")
    room.until("Researcher 1", "done")
    room.say("coordinator")
    return agent


def loop(n=6, **kw):
    return [e for _ in range(n) for e in call(**kw)]


# --- F1: a first strike belongs to one incident --------------------------------------------

def test_another_loop_after_other_work_is_not_stuck(room):
    script(room, "loop", loop())
    script(room, "after", [e for i in range(10) for e in call(f"cat notes{i}", f"notes {i}")],
           loop(command="cat other-job", result="queued"), said())
    start(room, "FAKE:script:loop")
    wait_for(lambda: len(told(room)) == 2)
    assert room.agent("Researcher 1")["status"] == "working"
    cleanup(room)


def test_a_different_loop_right_after_an_interruption_is_not_stuck(room):
    script(room, "loop", loop())
    script(room, "after", loop(command="cat other-job", result="queued"), said())
    start(room, "FAKE:script:loop")
    wait_for(lambda: len(told(room)) == 2)
    assert room.agent("Researcher 1")["status"] == "working"
    cleanup(room)


# --- F2: only a turn Party started, of an agent at work -------------------------------------

def test_the_users_own_turn_is_never_stopped(room):
    agent = finished_agent(room)
    script(room, "loop", loop(8), said("here you are"))
    post(room, agent["chat_id"], "FAKE:script:loop")
    watched_steps = "SELECT 1 FROM steps WHERE chat_id = ? AND summary = ?"
    wait_for(lambda: room.db(watched_steps, agent["chat_id"], "here you are")
             or room.db(watched_steps, agent["chat_id"], "Stopped"))
    assert not told(room) and room.agent("Researcher 1")["status"] == "done"
    assert not room.db("SELECT 1 FROM steps WHERE chat_id = ? AND summary = 'Stopped'", agent["chat_id"])
    cleanup(room)


def test_a_repeat_still_in_the_pipe_does_not_bring_back_a_stopped_agent(room, monkeypatch):
    read, held, go = steps.parse_line, threading.Event(), threading.Event()

    def slow(line):
        if '"hold-here"' in line:
            held.set()
            go.wait(5)
        return read(line)

    monkeypatch.setattr(steps, "parse_line", slow)
    events = loop(6)
    events.insert(8, {"type": "system", "subtype": "hold-here"})   # before the fifth
    script(room, "loop", events, said())
    start(room, "FAKE:script:loop")
    assert held.wait(5)
    room.call("stop_agent", agent="Researcher 1")
    go.set()
    wait_for(lambda: not room.agent("Researcher 1")["busy"])
    assert not told(room) and room.agent("Researcher 1")["status"] == "stopped"
    cleanup(room)


# --- F3: what was written is never lost -----------------------------------------------------

def test_a_queued_message_of_the_user_survives_the_second_strike(room):
    script(room, "loop", loop())
    script(room, "after", {"gate": "go"}, loop(), said())
    start(room, "FAKE:script:loop")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: prompts(room, "Party stopped you"))
    post(room, chat, "Please look at the geese instead.")
    gate(room, "go")
    wait_for(lambda: prompts(room, "geese instead"))
    assert room.agent("Researcher 1")["status"] != "stuck"
    cleanup(room)


def test_a_queued_message_of_the_user_survives_the_coordinators_second_strike(room):
    chat = room.get()["party"]["coordinator_chat"]
    script(room, "loop", loop())
    script(room, "after", {"gate": "go"}, loop(), said())
    start(room, "ordinary work")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    party_says(room, chat, "FAKE:script:loop")
    wait_for(lambda: prompts(room, "Party stopped"))
    post(room, chat, "Please look at the geese instead.")
    gate(room, "go")
    wait_for(lambda: prompts(room, "geese instead"))
    assert room.get()["party"]["status"] == "running"
    cleanup(room)


# --- F4: the same means identical ----------------------------------------------------------

def quiet(room, *events):
    script(room, "work", *events, said("over"))
    start(room, "FAKE:script:work")
    watched(room, room.agent("Researcher 1")["chat_id"], "over")
    assert not told(room)
    cleanup(room)


def test_searches_that_differ_by_a_date_or_an_hour_are_not_the_same(room):
    quiet(room, [e for day in range(20, 27) for e in call(f"grep 2026-12-{day} app.log", "")],
          [e for h in range(10, 17) for e in call(f"journalctl --since {h}:00 --until {h}:59", "-- No entries --")])


def test_progress_where_only_the_timer_changes_is_not_the_same_answer(room):
    quiet(room, [e for i in range(1, 10) for e in call("tail -1 render.log", f"rendering [{i:02}:10<{20 - i:02}:00]")])


def test_subagents_running_the_same_first_call_are_counted_apart(room):
    quiet(room, [e for i in range(6) for e in call("git status", "clean", parent=f"task{i}")])


# --- the smaller ones -----------------------------------------------------------------------

def test_no_silence_notice_while_the_cli_is_starting(room):
    chat = room.get()["party"]["coordinator_chat"]
    start(room, "ordinary work")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    silent_for(room, chat, 3 * LONG_AGO)
    script(room, "slow", {"sleep": 3}, said())
    post(room, chat, "FAKE:script:slow")
    wait_for(lambda: prompts(room, "script:slow"))
    monitor.tick(eng(room), time.time())
    assert not pushes(room, "Coordinator silent")
    cleanup(room)


def test_one_silence_notice_across_a_restart(room):
    start(room, "ordinary work")
    chat = room.agent("Researcher 1")["chat_id"]
    wait_for(lambda: room.db("SELECT 1 FROM steps WHERE chat_id = ? AND name = 'Bash'", chat))
    age(room, chat, LONG_AGO)
    monitor.tick(eng(room), time.time())
    eng(room).recover()
    silent_for(room, chat)
    monitor.tick(eng(room), time.time())
    room.say("coordinator")
    everything = room.db("SELECT text FROM party_events WHERE text LIKE '%Researcher 1%had nothing new%' OR text LIKE '%silent%'"
                         " UNION ALL SELECT text FROM messages WHERE role = 'user' AND (text LIKE '%had nothing new%'"
                         " OR text LIKE '%has been silent%')")
    assert len(everything) == 1
    cleanup(room)


def test_an_ordinary_chat_that_is_too_full_is_told_nothing_of_fresh_sessions(env, client, project):
    chat = client.post("/chats", json={"project_id": project["id"]}).json()["id"]
    assert client.post(f"/chats/{chat}/messages", json={"text": "FAKE:context-error"}).status_code == 202
    error = wait_for(lambda: client.get(f"/chats/{chat}").json()["chat"]["error"])
    assert "Prompt is too long" in error and "session" not in error


def test_only_the_clis_own_words_mean_a_full_context():
    other = {"is_error": True, "result": "Bad flag for the context window option; check the input length"}
    assert monitor.failure(other) == ""


def test_the_watchers_git_takes_no_lock(tmp_path, monkeypatch):
    repo(tmp_path)
    ran = []
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: ran.append(args) or run(args, **kw))
    (tmp_path / "new.txt").write_text("x")
    workspace.activity(str(tmp_path))
    looking = [a for a in ran if {"status", "diff", "ls-files"} & set(a)]
    assert looking and all("--no-optional-locks" in a for a in looking)


def test_a_commit_succeeds_beside_the_watcher(tmp_path):
    repo(tmp_path)
    for i in range(300):
        (tmp_path / f"f{i}").write_text("x")
    stop = threading.Event()

    def look():
        while not stop.is_set():
            workspace.activity(str(tmp_path))

    t = threading.Thread(target=look)
    t.start()
    try:
        for i in range(40):
            (tmp_path / f"f{i}").write_text(str(i))
            commit(str(tmp_path), f"commit {i}")
    finally:
        stop.set()
        t.join()


def test_a_long_single_call_is_named_in_the_notice(room):
    script(room, "long", call("make render", "ok")[:1], {"gate": "never"})
    start(room, "FAKE:script:long")
    chat = room.agent("Researcher 1")["chat_id"]
    watched(room, chat, "make render")
    with room.c.app.state.party.conn() as conn:
        row = conn.execute("SELECT pending FROM party_watch WHERE chat_id = ?", (chat,)).fetchone()
        pending = json.loads(row["pending"])
        for step in pending["steps"].values():
            step["at"] = time.time() - 50 * 60
        conn.execute("UPDATE party_watch SET pending = ? WHERE chat_id = ?", (json.dumps(pending), chat))
        conn.commit()
    silent_for(room, chat, 50 * 60)
    monitor.tick(eng(room), time.time())
    room.say("coordinator")
    words = room.heard("Coordinator", "make render")
    assert "one command has been running for 50 minutes" in words
    cleanup(room)


def full_agent(room, role="researcher", name="Researcher 1"):
    room.call("create_agent", role=role, title="Dig", task="Look into the ducks.")
    room.until(name, "working")
    room.say("coordinator")
    room.say("member", "FAKE: fine")
    room.until(name, "checking")
    room.say("checker", "OK")
    room.until(name, "done")
    room.say("coordinator")
    room.call("message_agent", agent=name, message="FAKE:context-error")
    room.until(name, "failed")


def test_after_a_stop_the_new_session_still_gets_the_branch_and_the_warning(env, client, project):
    repo(env.project_dir)
    room = Room(env, client, project)
    full_agent(room, "engineer", "Engineer 1")
    workdir = room.db("SELECT workdir FROM party_members WHERE name = 'Engineer 1'")[0]["workdir"]
    (Path(workdir) / "half-done.txt").write_text("x\n")
    room.call("stop_agent", agent="Engineer 1")
    room.call("message_agent", agent="Engineer 1", message="Carry on with the ducks.")
    words = wait_for(lambda: prompts(room, "Carry on with the ducks."))[-1]
    assert "without its history" in words["prompt"] and "half-done.txt" in words["prompt"]
    assert "--resume" not in words["argv"]
    cleanup(room)


def test_no_endless_row_of_new_sessions(room):
    full_agent(room)
    for _ in range(2):
        room.call("message_agent", agent="Researcher 1", message="FAKE:context-error")
        room.until("Researcher 1", "working")
        room.until("Researcher 1", "failed")
    assert "in a row filled up without progress" in room.agent("Researcher 1")["failure_reason"]
    assert "new agent" in room.call("message_agent", code=409, agent="Researcher 1", message="Again.")
    assert pushes(room, "Context full again")
    cleanup(room)


def test_the_user_learns_that_the_coordinator_starts_afresh_and_the_message_is_sent_again(room):
    chat = room.get()["party"]["coordinator_chat"]
    room.say("coordinator", "Plan posted.")
    post(room, chat, "FAKE:context-error What about the herons?")
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "new session" in room.get()["party"]["note"]
    post(room, chat, "Are you there?")
    run = wait_for(lambda: prompts(room, "Are you there?"))[-1]
    assert "without its history" in run["prompt"] and "What about the herons?" in run["prompt"]
    assert "--resume" not in run["argv"]
    cleanup(room)


def test_a_checker_that_hangs_is_noticed(room):
    start(room, "ordinary work")
    room.say("member", "Done it.")
    room.until("Researcher 1", "checking")
    checker = wait_for(lambda: room.db("SELECT checker_chat c FROM party_members WHERE checker_chat != ''"))[0]["c"]
    wait_for(lambda: room.db("SELECT 1 FROM steps WHERE chat_id = ? AND name = 'Bash'", checker))
    silent_for(room, checker)
    monitor.tick(eng(room), time.time())
    room.say("coordinator")
    assert "checker has had nothing new" in room.heard("Coordinator", "checker has")
    cleanup(room)
