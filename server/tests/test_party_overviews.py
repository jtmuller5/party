"""What each post of the feed says (party_server/parties/overviews.py)."""
import pytest

from conftest import wait_for
from party_server.parties import overviews
from test_parties import Room, plain  # noqa: F401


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
    room.c.post(f"/parties/{room.id}/threads", json={"title": "Speed", "body": "x" * 300})
    n = room.get()["threads"][0]["id"]
    assert wait_for(lambda: said(room, n) == "Post 1")
    assert asked[0][0] == "small" and "Title: Speed" in asked[0][1]
    for _ in range(3):
        room.get()
    assert len(asked) == 1                      # nothing new: not asked again
    room.c.post(f"/parties/{room.id}/threads/{n}/comments", json={"body": "It takes 4 s"})
    assert wait_for(lambda: said(room, n) == "Post 2")
    assert "It takes 4 s" in asked[-1][1]


def test_a_short_thread_is_left_as_it_is(env, asked):
    room = start(env, gateway="http://gw", new_app_namer="small")
    room.c.post(f"/parties/{room.id}/threads", json={"title": "Hi", "body": "Short"})
    assert [t["overview"] for t in room.get()["threads"]] == [""] and asked == []


def test_without_a_model_or_an_answer_the_feed_still_reads(env, monkeypatch, asked):
    room = start(env)
    room.c.post(f"/parties/{room.id}/threads", json={"title": "Speed", "body": "x" * 300})
    assert room.get()["threads"][0]["overview"] == "" and asked == []


def test_a_model_that_does_not_answer_is_left_alone_for_a_while(env, monkeypatch, asked):
    calls = []

    def down(*a):
        calls.append(a)
        raise OSError("down")

    monkeypatch.setattr(overviews, "ask", down)
    room = start(env, gateway="http://gw", new_app_namer="small")
    room.c.post(f"/parties/{room.id}/threads", json={"title": "Speed", "body": "x" * 300})
    room.get()
    assert wait_for(lambda: overviews._rest_until > 0)
    for _ in range(3):
        assert room.get()["threads"][0]["overview"] == ""
    assert len(calls) == 1
