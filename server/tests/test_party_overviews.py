"""What each post of the feed says (party_server/parties/overviews.py)."""
import pytest

from conftest import wait_for
from party_server.parties import overviews
from test_parties import Room, plain, room  # noqa: F401


@pytest.fixture
def asked(monkeypatch):
    seen = []
    monkeypatch.setattr(overviews, "_rest_until", 0.0)
    monkeypatch.setattr(overviews, "ask", lambda gateway, model, source: seen.append((model, source)) or f'"Post {len(seen)}"\n')
    return seen


def start(env, **kw):
    client = env.client(**kw)
    folder = env.tmp / "thing"
    folder.mkdir()
    r = client.post("/projects", json={"path": str(folder)})
    assert r.status_code == 200, r.text
    return Room(env, client, r.json())


def said(room, thread):
    return next(t["overview"] for t in room.get()["threads"] if t["id"] == thread)


def test_a_thread_is_told_in_plain_words_and_again_when_it_moves_on(env, asked):
    room = start(env, gateway="http://gw", new_app_namer="small")
    room.call("forum_post", kind="progress", title="Speed", body="It is slow")   # short, but its title is not shown
    n = room.get()["threads"][0]["id"]
    assert wait_for(lambda: said(room, n) == "Post 1")
    assert asked[0][0] == "small" and "Title: Speed" in asked[0][1] and "You write as: Coordinator" in asked[0][1]
    for _ in range(3):
        room.get()
    assert len(asked) == 1                      # nothing new: not asked again
    room.c.post(f"/parties/{room.id}/threads/{n}/comments", json={"body": "It takes 4 s"})
    assert wait_for(lambda: said(room, n) == "Post 2")
    assert "It takes 4 s" in asked[-1][1]


def test_what_the_user_wrote_is_left_as_it_is(env, asked):
    room = start(env, gateway="http://gw", new_app_namer="small")
    room.c.post(f"/parties/{room.id}/threads", json={"title": "Hi", "body": "x" * 300})
    assert [t["overview"] for t in room.get()["threads"]] == [""] and asked == []


def test_without_a_model_or_an_answer_the_feed_still_reads(env, monkeypatch, asked):
    room = start(env)
    room.call("forum_post", kind="progress", title="Speed", body="It is slow")
    assert room.get()["threads"][0]["overview"] == "" and asked == []


def test_a_model_that_does_not_answer_is_left_alone_for_a_while(env, monkeypatch, asked):
    calls = []

    def down(*a):
        calls.append(a)
        raise OSError("down")

    monkeypatch.setattr(overviews, "ask", down)
    room = start(env, gateway="http://gw", new_app_namer="small")
    room.call("forum_post", kind="progress", title="Speed", body="It is slow")
    room.get()
    assert wait_for(lambda: overviews._rest_until > 0)
    for _ in range(3):
        assert room.get()["threads"][0]["overview"] == ""
    assert len(calls) == 1


def test_a_post_ends_with_a_whole_sentence():
    assert overviews.whole('"It works.\n All of it. "\n') == "It works. All of it."
    long = "I found 2.5 of them. " + "Then more came! " * 20
    got = overviews.whole(long)
    assert len(got) <= overviews.MAX and got.endswith("came!") and got.startswith("I found 2.5 of")
    assert len(overviews.whole("word " * 100)) <= overviews.MAX


def test_a_post_is_from_who_did_the_work_once_they_moved_on(room):
    room.call("create_agent", role="researcher", title="Look into it", task="Find out why")
    room.until("Researcher 1", "working")
    room.say("coordinator")
    room.say("member", "It is the cable.")
    room.until("Researcher 1", "checking")
    room.say("checker", "OK: read the steps")
    room.until("Researcher 1", "done")
    room.call("create_agent", agent="Researcher 1", title="And now", task="The next thing")
    by = {t["title"]: (t["by"], t["by_role"]) for t in room.get()["threads"]}
    assert by == {"Look into it": ("Researcher 1", "researcher"), "And now": ("Researcher 1", "researcher")}
