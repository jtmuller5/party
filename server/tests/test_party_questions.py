"""What the agents want from the user: one list, answers to tap, and reminders."""
import time

from party_server.parties import questions
from test_parties import Room, plain, room  # noqa: F401


def told(room):
    return [n["title"] for n in room.db("SELECT title FROM loop_notifications ORDER BY id")]


def ask(room, title="Send a text to the number", **kw):
    room.call("forum_post", kind="question", title=title, body="It proves the way in works.", to="user", **kw)
    return room.db("SELECT MAX(id) AS n FROM party_posts WHERE parent_id IS NULL")[0]["n"]


def test_every_open_question_is_in_one_list(room):
    n = ask(room, options=["I sent it", "I sent it", " ", "Not now"])
    q, = room.c.get("/party-questions").json()
    assert (q["id"], q["party_id"], q["author"], q["options"]) == (n, room.id, "Coordinator", ["I sent it", "Not now"])
    assert q["body"] == "It proves the way in works." and room.get()["questions"] == [q]
    assert told(room) == ["Coordinator asks"]
    room.c.post(f"/parties/{room.id}/threads/{n}/comments", json={"body": "I sent it"})
    assert room.c.get("/party-questions").json() == [] and room.get()["questions"] == []


def test_one_that_no_longer_matters_is_closed(room):
    room.call("create_agent", role="engineer", title="T", task="t")
    n = ask(room)
    assert "not yours to close" in room.call("forum_close", who="Engineer 1", code=409, thread=n, why="no")
    assert "not a question" in room.call("forum_close", code=409, thread=1, why="no")
    room.call("forum_close", thread=n, why="Answered in the chat.")
    assert room.c.get("/party-questions").json() == [] and room.get()["party"]["questions"] == 0
    assert room.thread(n)["comments"][0]["body"] == "Answered in the chat."


def test_the_phone_is_told_again_by_day(room):
    eng, now = room.c.app.state.party.parties, time.time()
    ask(room, "One?")
    ask(room, "Two?")
    questions.remind(eng, now + 60, 12)
    questions.remind(eng, now + 3 * 3600, 3)       # at night: later
    assert len(told(room)) == 2
    questions.remind(eng, now + 11 * 3600, 12)     # two of the times have passed: one line
    questions.remind(eng, now + 11 * 3600, 12)
    assert told(room)[2:] == ["2 questions still wait for you"]
    questions.remind(eng, now + 40 * 3600, 12)
    questions.remind(eng, now + 400 * 3600, 12)
    assert len(told(room)) == 4


def test_the_choice_is_kept_for_the_next_party(env, client, project):
    room = Room(env, client, project)
    assert room.get()["party"]["ask"] == "remind"
    client.patch(f"/parties/{room.id}", json={"ask": "off"})
    ask(room)
    questions.remind(client.app.state.party.parties, time.time() + 3 * 3600, 12)
    assert told(room) == [] and len(client.get("/party-questions").json()) == 1
    assert Room(env, client, project).get()["party"]["ask"] == "off"
    assert client.patch(f"/parties/{room.id}", json={"ask": "never"}).status_code == 422
