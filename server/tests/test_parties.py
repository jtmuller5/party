"""Parties (party_server/parties/): a coordinator, its agents, their checkers and the forum."""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from conftest import wait_for
from party_server.parties import engine, prompts, store, workspace


@pytest.fixture(autouse=True)
def plain(monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_PLAIN", "1")   # prompts say "fail" and "error" in passing
    (tmp_path / "turns").mkdir()
    monkeypatch.setenv("FAKE_CLAUDE_PARTY", str(tmp_path / "turns"))


class Room:
    """A party under test: `say` ends one turn of a role with a reply, `call` uses a tool."""

    def __init__(self, env, client, project, **kw):
        self.env, self.c = env, client
        r = client.post("/parties", json={"goal": "Make the thing work", "project_id": project["id"], **kw})
        assert r.status_code == 200, r.text
        self.id = r.json()["id"]

    def db(self, sql, *args):
        with self.c.app.state.party.conn() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def say(self, role, text="done"):
        self.said = getattr(self, "said", 0) + 1
        draft = self.env.tmp / "draft"
        draft.write_text(text)
        draft.rename(self.env.tmp / "turns" / f"{role}-{self.said:03}")

    def call(self, tool, who=None, code=200, **args):
        key = (self.db("SELECT agent_key k FROM party_members WHERE party_id = ? AND name = ?", self.id, who) if who
               else self.db("SELECT agent_key k FROM parties WHERE id = ?", self.id))[0]["k"]
        r = self.c.post(f"/party-agent/{tool}", json=args, headers={"X-Party-Agent": key, "Authorization": ""})
        assert r.status_code == code, r.text
        return r.json()["text" if code == 200 else "detail"]

    def get(self):
        return self.c.get(f"/parties/{self.id}").json()

    def agent(self, name):
        return next((a for a in self.get()["agents"] if a["name"] == name), {})

    def until(self, name, status):
        return wait_for(lambda: self.agent(name).get("status") == status and self.agent(name))

    def thread(self, n):
        return self.c.get(f"/parties/{self.id}/threads/{n}").json()

    def heard(self, who, text):
        """Wait until a chat was given a message with [text] in it."""
        chat = self.get()["party"]["coordinator_chat"] if who == "Coordinator" else self.agent(who)["chat_id"]
        return wait_for(lambda: next((m["text"] for m in self.db(
            "SELECT text FROM messages WHERE chat_id = ? AND role = 'user' ORDER BY id DESC", chat) if text in m["text"]), None))

    def runs(self, part):
        return [r for r in self.env.runs() if r["event"] == "start" and any(part in a for a in r["argv"])]


@pytest.fixture
def room(env, client, project):
    return Room(env, client, project)


def repo(path):
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(path), *args], check=True)
    (path / "a.txt").write_text("one\n")
    commit(path)


def commit(path, message="work"):
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", message], check=True)


def arg(run, flag):
    return run["argv"][run["argv"].index(flag) + 1]


def test_an_agent_works_is_checked_and_the_coordinator_hears(room):
    said = room.call("create_agent", role="researcher", title="Look into it", task="Find out why")
    assert "Researcher 1" in said and "thread 1" in said
    room.until("Researcher 1", "working")
    room.say("coordinator")           # its first turn ends; it sleeps
    room.say("member", "It is the cable.")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK: read the steps")
    told = room.heard("Coordinator", "Researcher 1 finished")
    assert "Its checker: OK. read the steps" in told and "It is the cable." in told and "branch" not in told
    a = room.until("Researcher 1", "done")
    assert (a["check_state"], a["check_note"]) == ("ok", "read the steps")
    t = room.thread(1)
    assert t["thread"]["kind"] == "task" and t["thread"]["author"] == "Coordinator" and t["thread"]["body"] == "Find out why"
    assert [(c["kind"], c["author"]) for c in t["comments"]] == [("result", "Researcher 1"), ("check", "Researcher 1's checker")]


def test_what_each_of_them_runs_with(env, client, project):
    room = Room(env, client, project, models={"coordinator": "opus", "researcher": "sonnet", "checker": "haiku"})
    room.call("create_agent", role="researcher", title="T", task="Find out why")
    room.until("Researcher 1", "working")
    room.say("member", "r")
    room.until("Researcher 1", "checking")
    lead, res, chk = (wait_for(lambda p=p: room.runs(p))[0] for p in ("You are the Coordinator", "You are Researcher 1", "You check the work"))
    assert [arg(r, "--model") for r in (lead, res, chk)] == ["opus", "sonnet", "haiku"]
    for r in (lead, res):   # the party's tools and no other way to start agents or ask; only engineers edit
        assert "Make the thing work" in arg(r, "--append-system-prompt")
        assert json.loads(arg(r, "--mcp-config"))["mcpServers"]["party"]["args"][0].endswith("forum_mcp.py")
        assert {"Agent", "Workflow", "AskUserQuestion", "Edit"} <= set(arg(r, "--disallowedTools").split(","))
        assert "ask_mcp" not in str(r["argv"]) and "--strict-mcp-config" in r["argv"]
    assert lead["party"]["PARTY_AGENT_ROLE"] == "coordinator" and res["party"]["PARTY_AGENT_ID"] != lead["party"]["PARTY_AGENT_ID"]
    assert arg(chk, "--tools") == "Read,Grep,Glob" and "--mcp-config" not in chk["argv"] and "PARTY_AGENT_ID" not in chk["party"]
    assert "Find out why" in chk["prompt"] and "<report>\nr\n</report>" in chk["prompt"] and "[tool Bash]" in chk["prompt"]
    # The choice is remembered for the next party.
    assert client.get("/parties/defaults").json()["models"]["researcher"] == "sonnet"


def test_a_flag_goes_back_twice_then_to_the_coordinator(room):
    room.call("create_agent", role="verifier", title="Test it", task="Run the tests")
    room.say("coordinator")
    for n in range(engine.ROUNDS):
        room.say("member", f"All pass {n}")
        room.say("checker", "**FLAG: no test was run**\n\nThe steps show only ls.")
        wait_for(lambda n=n: sum(c["kind"] == "flag" for c in room.thread(1)["comments"]) == n + 1)
    assert "Your checker flagged your work" in room.heard("Verifier 1", "no test was run")
    assert room.get()["party"]["flags"] == 1
    room.say("member", "I did run them")
    room.say("checker", "FLAG: still no test")
    assert "STILL FLAGGED after 2 tries: still no test" in room.heard("Coordinator", "Verifier 1 finished")
    # Each check is a new session, with what was said before in it.
    checks = room.runs("You check the work")
    assert len(checks) == 3 and not any("--resume" in r["argv"] for r in checks)
    assert "The steps show only ls." in checks[2]["prompt"] and "The steps show only ls." not in checks[0]["prompt"]


@pytest.mark.parametrize("reply", ["I think it is probably fine", "FAKE"])
def test_a_check_without_an_answer_is_not_an_ok(room, reply):
    room.call("create_agent", role="verifier", title="Test it", task="t")
    room.say("coordinator")
    room.say("member", "fine")
    room.say("checker", reply)
    assert "Its checker: NOT CHECKED" in room.heard("Coordinator", "Verifier 1 finished")
    assert room.agent("Verifier 1")["check_state"] == "unclear"


def test_verdicts():
    assert prompts.verdict("OK: read it") == ("ok", "read it", "")
    assert prompts.verdict("Let me see.\n\n**FLAG:** no test was run\nWhy: x") == ("flag", "no test was run", "Why: x")
    assert prompts.verdict("OK") == ("ok", "", "")
    assert prompts.verdict("OKAY then")[0] == prompts.verdict("")[0] == prompts.verdict("ok, it is a flag")[0] == "unclear"


def test_a_question_waits_for_its_answer(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    n = int(room.call("forum_post", "Researcher 1", kind="question", title="Which one?", body="Red or blue?").split("thread ")[1].split(".")[0])
    room.say("member", "waiting for an answer")
    room.until("Researcher 1", "waiting")
    assert "Red or blue?" in room.heard("Coordinator", "Researcher 1 asks")
    assert "unanswered" in room.call("forum_list")
    room.call("forum_comment", thread=n, body="Blue")
    assert "Coordinator answered your question" in room.heard("Researcher 1", "Blue")
    room.until("Researcher 1", "working")
    room.say("member", "blue it is")
    room.until("Researcher 1", "checking")       # answered: its report counts now
    assert "Red or blue?" in room.call("forum_read", "Researcher 1", thread=n)


def test_a_question_for_the_user(room, project):
    n = int(room.call("forum_post", kind="question", title="Which account?", body="A or B?", to="the user").split("thread ")[1].split(".")[0])
    assert room.get()["party"]["questions"] == 1
    assert room.c.get(f"/projects/{project['id']}").json()["project"]["needs_you"]
    note = room.c.get("/notifications").json()[0]
    assert note["title"] == "Coordinator asks" and note["project_id"] == project["id"] and note["loop_id"].endswith(room.id)
    room.say("coordinator")
    room.heard("Coordinator", "does not depend on the answers")      # asked once what can go on meanwhile
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    assert room.get()["party"]["status"] == "running"      # then it waits on the user: not stuck
    room.c.post(f"/parties/{room.id}/threads/{n}/comments", json={"body": "B"})
    assert "The user answered your question" in room.heard("Coordinator", "B")
    assert room.get()["party"]["questions"] == 0


def test_only_the_agent_whose_thread_it_is_answers_the_user(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    room.c.post(f"/parties/{room.id}/threads/1/comments", json={"body": "Look in the attic"})
    assert "The user commented" in room.heard("Researcher 1", "attic")
    room.c.post(f"/parties/{room.id}/threads", json={"body": "Hello @researcher 1, faster"})
    room.heard("Researcher 1", "faster")
    # The coordinator is not woken for either, and has both with whatever wakes it next.
    chat = room.get()["party"]["coordinator_chat"]
    n = len(room.db("SELECT id FROM messages WHERE chat_id = ? AND role = 'user'", chat))
    time.sleep(0.5)
    assert len(room.db("SELECT id FROM messages WHERE chat_id = ? AND role = 'user'", chat)) == n
    room.c.post(f"/parties/{room.id}/threads", json={"body": "And you?"})
    told = room.heard("Coordinator", "And you?")
    assert "attic" in told and "faster" in told and "Researcher 1 answers this, not you" in told
    # Naming the coordinator in an agent's thread asks the coordinator alone.
    room.say("coordinator")
    room.c.post(f"/parties/{room.id}/threads/1/comments", json={"body": "@Coordinator is this needed"})
    room.heard("Coordinator", "is this needed")
    assert not room.db("SELECT id FROM messages WHERE chat_id = ? AND text LIKE '%is this needed%'", room.agent("Researcher 1")["chat_id"])


def test_a_comment_on_a_finished_party_is_answered_by_the_agent(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.until("Researcher 1", "working")
    room.call("stop_agent", agent="Researcher 1")
    assert "You stopped Researcher 1" in room.call("finish", summary="It works.")   # what it teaches, first
    room.call("finish", summary="It works.")
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    room.c.post(f"/parties/{room.id}/threads/1/comments", json={"body": "why the attic"})
    room.heard("Researcher 1", "why the attic")
    p = room.get()["party"]
    assert p["status"] == "running" and not p["coordinator_busy"]


def test_talking_to_the_coordinator_in_its_chat(room):
    chat = room.get()["party"]["coordinator_chat"]
    room.call("finish", summary="It works.")
    room.say("coordinator")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    assert "over" in room.call("forum_list", code=409)
    assert room.c.post(f"/chats/{chat}/messages", json={"text": "How sure are you?"}).status_code == 202
    wait_for(lambda: [r for r in room.env.runs() if r["event"] == "start" and "writes to you directly" in r.get("prompt", "")])
    # Talking alone leaves a finished party finished; handing out work starts it again.
    assert room.get()["party"]["status"] == "done"
    room.call("forum_list")
    room.call("create_agent", role="researcher", title="A", task="a")
    assert room.get()["party"]["status"] == "running"
    room.say("coordinator", "Quite sure.")
    room.until("Researcher 1", "working")
    msgs = wait_for(lambda: (ms := room.c.get(f"/chats/{chat}").json()["messages"])[-1]["text"] == "Quite sure." and ms)
    assert [m["kind"] for m in msgs if m["role"] == "user"] == ["party", ""]
    assert [m["text"] for m in msgs][-2:] == ["How sure are you?", "Quite sure."]


def test_comments_are_one_layer_deep(room):
    room.call("forum_post", kind="discussion", title="T", body="b")
    room.call("forum_comment", thread=1, body="c")
    assert "comments go on threads" in room.call("forum_comment", code=409, thread=2, body="on a comment")
    assert room.c.post(f"/parties/{room.id}/threads/2/comments", json={"body": "x"}).status_code == 404
    assert room.c.get(f"/parties/{room.id}/threads/2").status_code == 404


def test_only_so_many_at_once(env, client, project):
    room = Room(env, client, project, max_agents=1)
    for x in "ab":
        room.call("create_agent", role="researcher", title=x, task=x)
    room.until("Researcher 1", "working")
    assert room.agent("Researcher 2")["status"] == "queued"
    room.call("message_agent", agent="researcher-2", message="also c")
    room.call("stop_agent", agent="Researcher 1")
    room.until("Researcher 2", "working")
    assert "also c" in room.heard("Researcher 2", "Your task: b")


def test_an_engineer_has_a_branch_that_is_merged(env, room):
    repo(env.project_dir)
    room.call("create_agent", role="engineer", title="Two", task="t")
    room.call("create_agent", role="engineer", title="Three", task="t")
    room.say("coordinator")
    room.until("Engineer 1", "working")
    room.until("Engineer 2", "working")
    dirs = [Path(r["workdir"]) for r in room.db("SELECT workdir FROM party_members ORDER BY rowid")]
    assert dirs[0].parent == env.project_dir.parent and dirs[0] != dirs[1] and env.project_dir not in dirs
    assert "still working" in room.call("merge_agent", code=409, agent="Engineer 1")
    (dirs[0] / "a.txt").write_text("two\n")
    room.say("member", "changed a.txt")
    room.say("checker", "OK: fine")
    done = wait_for(lambda: next((a for a in room.get()["agents"] if a["status"] == "done"), None))
    wait_for(lambda: room.runs("You check the work"))
    both = {a["name"]: d for a, d in zip(room.get()["agents"], dirs)}
    # Either engineer may have taken the one reply; the checker read that one's own changes.
    first, second = done["name"], next(n for n in both if n != done["name"])
    room.say("member", "x")
    room.say("checker", "OK: fine")
    room.until(second, "done")
    assert any("+two" in r["prompt"] for r in room.runs("You check the work"))
    assert "did not commit" in room.call("merge_agent", code=409, agent="Engineer 1")
    commit(dirs[0])
    assert "not merged into the project: Engineer 1" in room.call("finish", code=409, summary="s")
    assert "Merged" in room.call("merge_agent", agent="Engineer 1")
    assert (env.project_dir / "a.txt").read_text() == "two\n" and room.agent("Engineer 1")["merged"]
    # The other changed the same line: nothing is left half merged.
    (dirs[1] / "a.txt").write_text("three\n")
    commit(dirs[1])
    assert "conflicts in: a.txt" in room.call("merge_agent", code=409, agent="Engineer 2")
    assert workspace.dirty(str(env.project_dir)) == ""
    assert "did not merge" in room.call("finish", summary="Two is in, three is not", leave_unmerged=True)
    room.call("finish", summary="Two is in, three is not", leave_unmerged=True)
    wait_for(lambda: not dirs[0].exists())
    assert dirs[1].exists()          # it holds work nobody merged
    assert room.c.delete(f"/parties/{room.id}").json() == {"kept": [str(dirs[1])]}
    assert room.c.get("/parties").json() == [] and dirs[1].exists()
    assert room.db("SELECT 1 FROM chats WHERE source = 'party'") == []


def test_another_merge_is_left_alone(env):
    repo(env.project_dir)
    subprocess.run(["git", "-C", str(env.project_dir), "branch", "x"], check=True)
    (env.project_dir / ".git" / "MERGE_HEAD").write_text(workspace.head(str(env.project_dir)) + "\n")
    ok, said = workspace.merge(str(env.project_dir), "x", "m")
    assert not ok and "another merge" in said and (env.project_dir / ".git" / "MERGE_HEAD").exists()


def test_without_a_commit_engineers_take_turns_in_the_folder(env, room):
    for _ in range(2):
        room.call("create_agent", role="engineer", title="E", task="t")
    room.call("create_agent", role="researcher", title="R", task="t")
    room.until("Engineer 1", "working")
    room.until("Researcher 1", "working")
    assert room.agent("Engineer 2")["status"] == "queued" and room.agent("Engineer 1")["branch"] == ""
    assert "has no branch" in room.call("merge_agent", code=409, agent="Engineer 1")


def test_finish(room, project):
    room.call("create_agent", role="researcher", title="A", task="a")
    assert "still at work: Researcher 1" in room.call("finish", code=409, summary="s")
    room.call("stop_agent", agent="Researcher 1")
    assert "You stopped Researcher 1" in room.call("finish", summary="It works.")   # what it teaches, first
    room.call("finish", summary="It works.")
    room.say("coordinator")
    p = room.get()["party"]
    assert (p["status"], p["summary"]) == ("done", "It works.")
    assert room.c.get("/notifications").json()[0]["title"] == "Party finished"
    assert "over" in room.call("forum_list", code=409)
    # Writing to it opens it again, with the words.
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    n = room.get()["threads"][0]["id"]
    room.c.post(f"/parties/{room.id}/threads/{n}/comments", json={"body": "One more thing"})
    assert "reopened" in room.heard("Coordinator", "One more thing") and room.get()["party"]["status"] == "running"


def test_a_coordinator_that_stops_is_nudged_then_stuck(room, project):
    for _ in range(1 + engine.NUDGES):
        room.say("coordinator", "I will now start.")
    wait_for(lambda: room.get()["party"]["status"] == "stalled")
    assert "without finishing" in room.get()["party"]["note"]
    assert room.c.get(f"/projects/{project['id']}").json()["project"]["needs_you"]
    assert room.c.post(f"/parties/{room.id}/resume", json={"text": "Try again"}).json()["status"] == "running"
    room.heard("Coordinator", "They say: Try again")
    assert room.c.post(f"/parties/{room.id}/resume").status_code == 409


def test_an_agents_failure_is_told(room):
    room.call("create_agent", role="researcher", title="A", task="FAKE:error")
    room.say("coordinator")
    room.say("member", "x")
    assert "message_agent has it try again" in room.heard("Coordinator", "Researcher 1 (A) failed")
    room.until("Researcher 1", "failed")


def test_stop_and_start_again(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.until("Researcher 1", "working")
    p = room.c.post(f"/parties/{room.id}/stop").json()
    assert p["status"] == "stopped" and room.agent("Researcher 1")["status"] == "stopped"
    wait_for(lambda: not room.get()["party"]["coordinator_busy"] and not room.agent("Researcher 1")["busy"])
    n = len(room.env.runs())
    room.c.post(f"/parties/{room.id}/threads/1/comments", json={"body": "are you there"})
    assert room.get()["party"]["status"] == "stopped" and len(room.env.runs()) == n
    room.c.post(f"/parties/{room.id}/resume")
    told = room.heard("Coordinator", "Stopped agents: Researcher 1")
    assert "are you there" in told
    room.call("message_agent", agent="Researcher 1", message="go on")
    room.until("Researcher 1", "working")


def test_the_turn_limit_stops_it(room):
    room.db("SELECT 1")
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE parties SET turn_limit = 1")
        conn.commit()
    room.say("coordinator")
    wait_for(lambda: room.get()["party"]["status"] == "stopped")
    assert "the limit" in room.get()["party"]["note"]
    assert "300 more" in room.get()["party"]["note"]
    # Its agents hear why, and not that the user did it.
    refused = room.call("list_agents", code=409)
    assert "turn limit" in refused and "the user stopped" not in refused
    room.c.post(f"/parties/{room.id}/resume")
    assert "reached its turn limit" in room.heard("Coordinator", "started it again")
    assert room.db("SELECT turn_limit n FROM parties")[0]["n"] == 301
    room.c.post(f"/parties/{room.id}/stop")
    assert "the user stopped" in room.call("list_agents", code=409)


def test_the_user_hears_before_the_limit(room):
    near = "SELECT body FROM loop_notifications WHERE title = 'Party near its limit'"
    assert room.db("SELECT turn_limit n FROM parties")[0]["n"] == 1000
    room.call("create_agent", role="researcher", title="A", task="a")
    with room.c.app.state.party.conn() as conn:
        conn.execute("UPDATE parties SET turn_limit = turns + 52")
        conn.commit()
    room.say("coordinator")
    wait_for(lambda: room.db("SELECT turn_limit - turns n FROM parties")[0]["n"] == 51)
    assert not room.db(near)
    room.say("member", "done")
    wait_for(lambda: room.db(near))
    assert "50 turns are left" in room.db(near)[0]["body"]
    room.say("checker", "OK: fine")
    room.say("coordinator")
    wait_for(lambda: room.db("SELECT turn_limit - turns n FROM parties")[0]["n"] < 50)
    assert len(room.db(near)) == 1 and room.get()["party"]["status"] == "running"


def test_an_older_party_gets_todays_limit(room):
    from party_server.parties import store
    with room.c.app.state.party.conn() as conn:
        for had, has in ((300, 1000), (1300, 1300)):
            conn.execute("UPDATE parties SET turn_limit = ?", (had,))
            store.migrate(conn)
            assert conn.execute("SELECT turn_limit FROM parties").fetchone()[0] == has
        conn.commit()


def test_an_interrupt_stops_the_turn_and_is_read_next(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    wait_for(lambda: room.runs("You are Researcher 1"))
    room.call("message_agent", agent="Researcher 1", message="wrong way", interrupt=True)
    wait_for(lambda: any("wrong way" in r["prompt"] for r in room.runs("You are Researcher 1")))
    assert room.agent("Researcher 1")["status"] == "working"


def test_a_long_turn_is_looked_at_while_it_goes(room, monkeypatch):
    monkeypatch.setattr(engine, "CHECK_EVERY", 0)
    monkeypatch.setattr(engine, "CHECK_STEPS", 1)
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    wait_for(lambda: room.db("SELECT 1 FROM steps s JOIN party_members m ON m.chat_id = s.chat_id"))
    room.c.app.state.party.parties.look_in()
    room.say("checker", "FLAG: it is reading the wrong file")
    assert "while it is still going" in room.heard("Coordinator", "wrong file")
    assert room.agent("Researcher 1")["status"] == "working"
    assert [c["kind"] for c in room.thread(1)["comments"]] == ["flag"]


def test_a_restart_carries_on(env, client, project):
    room = Room(env, client, project)
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator")
    room.until("Researcher 1", "working")
    wait_for(lambda: room.runs("You are Researcher 1"))
    # Its turn is over: cut off too, it would start again and wait here for words that never come.
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])
    client.__exit__(None, None, None)
    env.clients.remove(client)
    room.c = env.client()
    assert room.agent("Researcher 1")["status"] == "working"      # not "failed"
    room.say("member", "back again")
    room.say("member", "back again")   # the turn cut off by the restart may still take one
    room.say("checker", "OK: fine")
    assert "back again" in room.heard("Coordinator", "Researcher 1 finished")


def test_changing_models(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.until("Researcher 1", "working")
    r = room.c.patch(f"/parties/{room.id}", json={"models": {"researcher": "sonnet", "coordinator": "codex:x"}, "max_agents": 2})
    assert r.json()["models"]["researcher"] == "sonnet" and r.json()["max_agents"] == 2
    of = lambda chat: room.db("SELECT model FROM chats WHERE id = ?", chat)[0]["model"]   # noqa: E731
    assert of(room.agent("Researcher 1")["chat_id"]) == "sonnet"
    assert of(r.json()["coordinator_chat"]) == ""         # another CLI could not carry its session on
    for bad in ({"checker": "codex:x"}, {"boss": ""}, {"engineer": "m_gone"}):
        assert room.c.patch(f"/parties/{room.id}", json={"models": bad}).status_code == 400


def test_a_new_project_for_it(env):
    c = env.client(new_app_dir=str(env.tmp))
    assert c.post("/parties", json={"goal": " "}).status_code == 400
    assert c.post("/parties", json={"goal": "x", "project_id": "p_no"}).status_code == 404
    assert c.post("/parties", json={"goal": "A site called Tide Log", "models": {"engineer": "m_gone"}}).status_code == 400
    assert not (env.tmp / "tide-log").exists()
    p = c.post("/parties", json={"goal": "A site called Tide Log"}).json()
    assert p["project_name"] == "Tide Log" and (env.tmp / "tide-log" / ".git").is_dir()
    assert [x["id"] for x in c.get("/parties", params={"project_id": p["project_id"]}).json()] == [p["id"]]
    assert c.get("/parties", params={"project_id": "other"}).json() == []
    assert c.get("/chats", params={"project_id": p["project_id"]}).json() == []    # its chats show on the party


def test_a_key_opens_only_its_own_tools(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    assert "no such tool" in room.call("create_agent", "Researcher 1", code=409, role="engineer", title="x", task="x")
    assert "no such tool" in room.call("merge_agent", "Researcher 1", code=409, agent="Researcher 1")
    r = room.c.post("/party-agent/forum_list", json={}, headers={"X-Party-Agent": "wrong", "Authorization": ""})
    assert r.status_code == 401
    r = room.c.get("/parties", headers={"X-Party-Agent": room.db("SELECT agent_key k FROM parties")[0]["k"], "Authorization": ""})
    assert r.status_code == 401


def test_the_tools_beside_an_agent():
    """forum_mcp.py, as an MCP server and as a command, against a small server."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, self.headers["X-Party-Agent"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            bad = "merge" in self.path
            body = json.dumps({"detail": "conflict"} if bad else {"text": "héllo"}).encode()
            self.send_response(409 if bad else 200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def run(args, stdin="", role="coordinator"):
        return subprocess.run([sys.executable, str(prompts.TOOL), *args], input=stdin, capture_output=True, text=True, env={
            "PARTY_AGENT_URL": f"http://127.0.0.1:{srv.server_port}", "PARTY_AGENT_ID": "k", "PARTY_AGENT_ROLE": role})
    try:
        ask = lambda i, method, **p: json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": p}) + "\n"   # noqa: E731
        out = [json.loads(x) for x in run([], ask(1, "initialize") + ask(2, "tools/list") + ask(
            3, "tools/call", name="forum_read", arguments={"thread": 1}) + ask(4, "tools/call", name="merge_agent", arguments={})).stdout.splitlines()]
        assert {"create_agent", "finish", "forum_post"} <= {t["name"] for t in out[1]["result"]["tools"]}
        assert out[2]["result"] == {"content": [{"type": "text", "text": "héllo"}], "isError": False}
        assert out[3]["result"]["isError"] and out[3]["result"]["content"][0]["text"] == "conflict"
        assert seen[0] == ("/party-agent/forum_read", "k", {"thread": 1})
        assert "create_agent" not in run(["help"], role="engineer").stdout and "forum_post" in run(["help"]).stdout
        assert run(["forum_comment", "-"], '{"thread": 2}').stdout == "héllo\n" and seen[-1][2] == {"thread": 2}
        assert run(["forum_comment", "{oops"]).returncode == 2 and run(["merge_agent"]).returncode == 1
    finally:
        srv.shutdown()


def test_the_user_is_kept_posted(env, client, project):
    room = Room(env, client, project)
    room.call("update_user", headline="The plan is ready", party_title="Fixing the thing")
    room.call("update_user", headline="Half of it works", body="**Try it.** More follows.", finished=True, party_title="Again")
    d = room.get()
    assert d["party"]["title"] == "Fixing the thing" and d["party"]["headline"] == "Half of it works"
    assert [(u["headline"], u["finished"]) for u in d["updates"]] == [("Half of it works", True), ("The plan is ready", False)]
    told = client.get("/notifications").json()
    assert [(n["title"], n["body"]) for n in told] == [("Half of it works", "Fixing the thing: Try it.")]
    assert client.patch(f"/parties/{room.id}", json={"notify": "end"}).json()["notify"] == "end"
    room.call("update_user", headline="More of it works", finished=True)
    assert len(client.get("/notifications").json()) == 1
    assert client.patch(f"/parties/{room.id}", json={"notify": "no"}).status_code == 422
    room.call("create_agent", role="researcher", title="A", task="a")
    assert "no such tool" in room.call("update_user", who="Researcher 1", code=409, headline="x")


def test_what_the_coordinator_only_said_in_its_chat_is_the_update(room):
    room.call("create_agent", role="researcher", title="A", task="a")
    room.say("coordinator", "**Started.** One agent looks into it.")
    wait_for(lambda: room.get()["updates"])
    assert room.get()["updates"][0]["headline"] == "Started."   # none yet: its last words
    assert room.db("SELECT COUNT(*) n FROM party_updates")[0]["n"] == 0
    room.say("member", "It is the cable.")
    room.say("checker", "OK: read")
    room.heard("Coordinator", "Researcher 1 finished")
    room.say("coordinator", "## Found it\n\nThe cable is broken. A new one is next.")
    wait_for(lambda: room.db("SELECT headline h FROM party_updates") == [{"h": "Found it"}])


def test_plain_line():
    line = store.plain_line
    assert line("\n## The **bridge** works. It is on.") == "The bridge works."
    assert line("- see [the page](http://x.y/z) now") == "see the page now"
    assert line("Version 1.2 is out") == "Version 1.2 is out" and line("") == "" and line("---\nHi") == "Hi"
