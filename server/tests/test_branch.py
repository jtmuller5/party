"""Rewind and fork (branch.py): a new chat and a cut copy of the Claude Code session."""
import json
from datetime import datetime, timezone

from conftest import wait_for


def idle(c, chat_id):
    return wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(c.get(f"/chats/{chat_id}").json()))


def transcript(env, cwd, sid, messages):
    """The session file Claude Code would have written for these messages: one chain."""
    folder = env.tmp / "claude" / "projects" / "".join(ch if ch.isalnum() else "-" for ch in str(cwd))
    folder.mkdir(parents=True, exist_ok=True)
    parent = None
    lines = [{"type": "summary", "summary": "a title"}]
    for i, m in enumerate(messages):
        stamp = datetime.fromtimestamp(m["created_at"] + 0.2, timezone.utc).isoformat().replace("+00:00", "Z")
        u = f"u{i}"
        if m["role"] == "user":
            lines.append({"type": "user", "uuid": u, "parentUuid": parent, "sessionId": sid, "timestamp": stamp,
                          "message": {"role": "user", "content": m["text"]}})
            parent = u
            # A tool call and its answer, in the middle of the turn.
            lines.append({"type": "assistant", "uuid": u + "t", "parentUuid": parent, "sessionId": sid, "timestamp": stamp,
                          "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash", "input": {}}]}})
            lines.append({"type": "user", "uuid": u + "r", "parentUuid": u + "t", "sessionId": sid, "timestamp": stamp,
                          "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}})
            parent = u + "r"
        else:
            lines.append({"type": "assistant", "uuid": u, "parentUuid": parent, "sessionId": sid, "timestamp": stamp,
                          "message": {"content": [{"type": "text", "text": m["text"]}]}})
            parent = u
    (folder / f"{sid}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return folder


def three_turns(client, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "one"}).json()
    idle(client, chat["id"])
    for t in ("two", "three"):
        client.post(f"/chats/{chat['id']}/messages", json={"text": t})
        idle(client, chat["id"])
    return idle(client, chat["id"])


def test_rewind_to_your_message_cuts_before_it(client, env, project):
    got = three_turns(client, project)
    sid = got["chat"]["session_id"]
    folder = transcript(env, env.project_dir, sid, got["messages"])
    two = next(m for m in got["messages"] if m["text"] == "two")
    r = client.post(f"/chats/{got['chat']['id']}/rewind", json={"message_id": two["id"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["draft"] == "two"
    new = out["chat"]
    assert new["id"] != got["chat"]["id"] and new["session_id"] not in (None, sid)
    after = client.get(f"/chats/{new['id']}").json()
    assert [m["text"] for m in after["messages"]] == ["one", "echo: one"]
    assert {s["turn"] for s in after["steps"]} == {1}
    # The old chat is archived, not deleted; its session file is untouched.
    assert client.get(f"/chats/{got['chat']['id']}").json()["chat"]["archived"] is True
    kept = [json.loads(x) for x in (folder / f"{new['session_id']}.jsonl").read_text().splitlines()]
    assert [k.get("uuid") for k in kept] == [None, "u0", "u0t", "u0r", "u1"]
    assert all(k.get("sessionId", new["session_id"]) == new["session_id"] for k in kept)
    assert len((folder / f"{sid}.jsonl").read_text().splitlines()) == 1 + 3 * 4
    # The next message resumes the cut session.
    client.post(f"/chats/{new['id']}/messages", json={"text": "two again"})
    idle(client, new["id"])
    assert env.runs()[-1]["argv"][-2:] == ["--resume", new["session_id"]]


def test_fork_at_a_reply_keeps_it_and_leaves_the_chat(client, env, project):
    got = three_turns(client, project)
    folder = transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    reply = next(m for m in got["messages"] if m["text"] == "echo: two")
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": reply["id"]}).json()
    assert out["draft"] is None and out["chat"]["title"].endswith("(fork)")
    after = client.get(f"/chats/{out['chat']['id']}").json()
    assert [m["text"] for m in after["messages"]] == ["one", "echo: one", "two", "echo: two"]
    assert {s["turn"] for s in after["steps"]} == {1, 2}
    assert client.get(f"/chats/{got['chat']['id']}").json()["chat"]["archived"] is False
    kept = (folder / f"{out['chat']['session_id']}.jsonl").read_text()
    assert "echo: two" in kept and "echo: three" not in kept


def test_fork_at_the_last_reply_copies_everything_and_the_first_message_starts_fresh(client, env, project):
    got = three_turns(client, project)
    transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    last = got["messages"][-1]
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": last["id"]}).json()
    assert len(client.get(f"/chats/{out['chat']['id']}").json()["messages"]) == 6
    first = got["messages"][0]
    out = client.post(f"/chats/{got['chat']['id']}/rewind", json={"message_id": first["id"]}).json()
    assert out["draft"] == "one" and out["chat"]["session_id"] is None
    assert client.get(f"/chats/{out['chat']['id']}").json()["messages"] == []


def test_refusals(client, env, project):
    got = three_turns(client, project)
    cid = got["chat"]["id"]
    m = got["messages"][2]["id"]
    # A session file with nothing to cut at, then none at all.
    r = client.post(f"/chats/{cid}/rewind", json={"message_id": m})
    assert r.status_code == 409 and "no places to cut" in r.json()["detail"]
    for f in (env.tmp / "claude").rglob(got["chat"]["session_id"] + ".jsonl"):
        f.unlink()
    r = client.post(f"/chats/{cid}/rewind", json={"message_id": m})
    assert r.status_code == 409 and "not on this server" in r.json()["detail"]
    assert client.post(f"/chats/{cid}/fork", json={"message_id": 999999}).status_code == 404
    assert client.post("/chats/nope/fork", json={"message_id": m}).status_code == 404
    # A running turn.
    transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    client.post(f"/chats/{cid}/messages", json={"text": "four sleep 0.8"})
    wait_for(lambda: client.get(f"/chats/{cid}").json()["chat"]["busy"])
    r = client.post(f"/chats/{cid}/fork", json={"message_id": m})
    assert r.status_code == 409 and "Stop the running turn" in r.json()["detail"]
    idle(client, cid)


def chat_of(client, project, texts, attachments=None):
    chat = client.post("/chats", json={"project_id": project["id"], "text": texts[0],
                                       "attachments": attachments or []}).json()
    idle(client, chat["id"])
    for t in texts[1:]:
        client.post(f"/chats/{chat['id']}/messages", json={"text": t})
        idle(client, chat["id"])
    return idle(client, chat["id"])


def test_the_same_words_said_twice_cut_at_the_one_picked(client, env, project):
    got = chat_of(client, project, ["yes", "yes", "go on"])
    folder = transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    first = [m for m in got["messages"] if m["text"] == "yes"][0]
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": first["id"]}).json()
    assert out["draft"] == "yes" and out["chat"]["session_id"] is None
    second = [m for m in got["messages"] if m["text"] == "yes"][1]
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": second["id"]}).json()
    kept = [json.loads(x) for x in (folder / f"{out['chat']['session_id']}.jsonl").read_text().splitlines()]
    assert [k.get("uuid") for k in kept] == [None, "u0", "u0t", "u0r", "u1"]
    # The copy's messages are its own: the old ids are not in it.
    assert client.post(f"/chats/{out['chat']['id']}/fork", json={"message_id": first["id"]}).status_code == 404
    assert out["chat"]["title"] == "yes (fork)"
    from party_server.branch import _fork_title
    assert _fork_title("yes (fork)") == "yes (fork)" and _fork_title("") == "Fork"


def test_pictures_come_along_as_the_new_chats_own(client, env, project):
    shot = client.post("/uploads", files={"file": ("shot.png", b"\x89PNG data", "image/png")}).json()
    got = chat_of(client, project, ["look", "next"], attachments=[shot["id"]])
    transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    reply = got["messages"][1]
    out = client.post(f"/chats/{got['chat']['id']}/rewind", json={"message_id": reply["id"]}).json()
    first = client.get(f"/chats/{out['chat']['id']}").json()["messages"][0]
    copied = first["attachments"][0]["id"]
    assert copied != shot["id"]
    # Deleting the old chat leaves the new chat's picture.
    assert client.delete(f"/chats/{got['chat']['id']}").status_code == 204
    assert client.get(f"/uploads/{copied}").status_code == 200


def test_a_message_with_a_note_about_its_attachments_is_found(client, env, project):
    got = three_turns(client, project)
    msgs = [dict(m) for m in got["messages"]]
    for m in msgs:
        if m["text"] == "two":
            m["text"] = "two" + "\n\n[Sent with this message, saved on this machine. /x/shot.png]"
    folder = transcript(env, env.project_dir, got["chat"]["session_id"], msgs)
    two = next(m for m in got["messages"] if m["text"] == "two")
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": two["id"]}).json()
    kept = [json.loads(x) for x in (folder / f"{out['chat']['session_id']}.jsonl").read_text().splitlines()]
    assert [k.get("uuid") for k in kept] == [None, "u0", "u0t", "u0r", "u1"]


def test_a_message_that_never_reached_the_session_does_not_shift_the_cut(client, env, project):
    got = chat_of(client, project, ["yes", "yes", "go on"])
    # The second "yes" failed: the session has only the first, and it was said a minute
    # before the rest.
    msgs = [dict(m) for m in got["messages"]]
    msgs[0]["created_at"] -= 60
    msgs[1]["created_at"] -= 60
    said = msgs[:2] + msgs[4:]
    folder = transcript(env, env.project_dir, got["chat"]["session_id"], said)
    first = [m for m in got["messages"] if m["text"] == "yes"][0]
    go_on = next(m for m in got["messages"] if m["text"] == "go on")
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": go_on["id"]}).json()
    kept = [json.loads(x) for x in (folder / f"{out['chat']['session_id']}.jsonl").read_text().splitlines()]
    assert [k.get("uuid") for k in kept] == [None, "u0", "u0t", "u0r", "u1"]
    # Counting alone would find no first "yes" (two said, one saved): the time does.
    db = __import__("sqlite3").connect(env.db)
    db.execute("UPDATE messages SET created_at = created_at - 60 WHERE id IN (?, ?)",
               (first["id"], got["messages"][1]["id"]))
    db.commit()
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": first["id"]})
    assert out.status_code == 200, out.text
    assert out.json()["draft"] == "yes" and out.json()["chat"]["session_id"] is None
    # The failed "yes" itself is not in the session.
    second = [m for m in got["messages"] if m["text"] == "yes"][1]
    assert client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": second["id"]}).status_code == 409


def test_questions_answered_after_the_cut_are_open_again(client, env, project):
    got = three_turns(client, project)
    transcript(env, env.project_dir, got["chat"]["session_id"], got["messages"])
    asked = next(m for m in got["messages"] if m["text"] == "echo: one")
    import sqlite3
    db = sqlite3.connect(env.db)
    db.execute("UPDATE messages SET questions = ?, answers = ? WHERE id = ?",
               (json.dumps([{"question": "Which?"}]), json.dumps({"Which?": "A"}), asked["id"]))
    db.commit()
    two = next(m for m in got["messages"] if m["text"] == "two")
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": two["id"]}).json()
    copy = client.get(f"/chats/{out['chat']['id']}").json()["messages"]
    assert "answers" not in copy[-1]
    three = next(m for m in got["messages"] if m["text"] == "three")
    out = client.post(f"/chats/{got['chat']['id']}/fork", json={"message_id": three["id"]}).json()
    copy = client.get(f"/chats/{out['chat']['id']}").json()["messages"]
    assert copy[1]["answers"] == {"Which?": "A"}


def test_a_failed_message_is_not_matched_to_a_later_one_with_the_same_words(tmp_path):
    import pytest
    from fastapi import HTTPException
    from party_server.branch import cut_session

    def rec(i, t):
        stamp = datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        return {"type": "user", "uuid": f"u{i}", "parentUuid": f"u{i - 1}" if i else None,
                "timestamp": stamp, "message": {"content": "yes"}}
    src = tmp_path / "s.jsonl"
    # "yes" saved at t=1000, a "yes" at t=2000 that failed, "yes" saved at t=3000.
    src.write_text(json.dumps(rec(0, 1000)) + "\n" + json.dumps(rec(1, 3000)) + "\n")
    with pytest.raises(HTTPException) as e:
        cut_session(src, tmp_path / "d.jsonl", {"text": "yes", "later": 1, "at": 2000, "next_at": 3000})
    assert e.value.status_code == 409
    # The one saved at t=3000 is found by its time, and the copy keeps the first.
    assert cut_session(src, tmp_path / "e.jsonl", {"text": "yes", "later": 0, "at": 3000, "next_at": None})
    assert [json.loads(x)["uuid"] for x in (tmp_path / "e.jsonl").read_text().splitlines()] == ["u0"]
