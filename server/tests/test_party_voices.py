"""An agent's voice, between the forum and the app (party_server/parties/voices.py)."""
import pytest

from conftest import wait_for
from party_server.parties import overviews, voices
from test_parties import Room, plain  # noqa: F401

PIRATE = "A cheerful pirate"


def test_what_is_held_comes_back_as_it_was():
    body = "@Engineer 1 `a1b2` in src/app/main.py takes 4.5 s, see https://x.dev/a?b=1.\n\n```\nx = 7\n```\n| a | 9 |\n|---|---|\nTwo left."
    asked, kept = voices.hold(body)
    assert "a1b2" not in asked and "x.dev" not in asked and "7" not in voices.MARK.sub("", asked) and "main.py" not in asked and "4.5 s" in asked
    assert voices.restore(asked + " Arr!", asked, kept) == body + " Arr!"
    assert voices.restore(asked.replace("Two left", "Arr, 2 left"), asked, kept).endswith("Arr, 2 left.")   # in digits is the same number
    assert voices.restore("# Status\n\nArr! " + asked, asked, kept) == "Arr! " + body   # a title of its own goes
    for wrong in (asked.replace("4.5", "5"), asked.replace("[[1]]", ""), asked + " [[1]]", asked + " And 3 more.", "Arr.", asked):
        with pytest.raises(ValueError):
            voices.restore(wrong, asked, kept)


@pytest.fixture
def said(monkeypatch):
    seen = []
    monkeypatch.setattr(voices, "_rest_until", 0.0)
    monkeypatch.setattr(overviews, "ask", lambda gateway, model, source: seen.append(("feed", source)) or "A post")
    monkeypatch.setattr(voices, "ask", lambda gateway, model, voice, text, brief=False: seen.append((voice, text)) or f"Arr! {text}")
    return seen


@pytest.fixture
def pirate_room(env, said):
    c = env.client(gateway="http://gw", new_app_namer="small")
    folder = env.tmp / "thing"
    folder.mkdir()
    project = c.post("/projects", json={"path": str(folder)}).json()
    ada = c.post("/roster", json={"name": "Ada", "role": "researcher", "prompt": "Quote your sources.", "voice": f"  {PIRATE} "}).json()
    assert ada["voice"] == PIRATE
    room = Room(env, c, project, crew=[ada["id"]])
    room.ada = ada
    room.call("create_agent", agent="Ada", title="A", task="Look around the house")
    room.say("coordinator")
    room.say("member", "It is the cable, 4 m of it.")
    room.say("checker", "OK: fine")
    room.until("Ada", "done")
    return room


def thread(room):
    n = room.agent("Ada")["thread_id"]
    return room.c.get(f"/parties/{room.id}/threads/{n}").json()


def report(room):
    return next(c for c in thread(room)["comments"] if c["author"] == "Ada" and c["kind"] == "result")


def test_the_app_shows_the_voice_and_the_agents_keep_their_own_words(pirate_room, said):
    room = pirate_room
    assert wait_for(lambda: report(room)["voiced"] == "Arr! It is the cable, 4 m of it.")
    assert report(room)["body"] == "It is the cable, 4 m of it."
    got = thread(room)
    assert got["thread"]["voiced"] == "" and all(c["voiced"] == "" for c in got["comments"] if c["author"] != "Ada")
    assert "Arr!" not in room.call("forum_read", thread=got["thread"]["id"])
    assert not any("pirate" in a.lower() for r in room.runs("") for a in map(str, r["argv"]))   # nobody at work knows
    assert wait_for(lambda: any(t["overview"] == "Arr! A post" for t in room.get()["threads"] if t["by"] == "Ada"))
    assert all(t["overview"] in ("", "A post") for t in room.get()["threads"] if t["by"] != "Ada")
    n = sum(k == PIRATE for k, _ in said)
    thread(room)
    assert sum(k == PIRATE for k, _ in said) == n   # written once


def test_a_new_voice_says_it_again_and_none_is_its_own_words(pirate_room, said):
    room = pirate_room
    assert wait_for(lambda: report(room)["voiced"])
    room.c.patch(f"/roster/{room.ada['id']}", json={"voice": "A butler"})
    assert wait_for(lambda: report(room)["voiced"] and any(k == "A butler" for k, _ in said))
    room.c.patch(f"/roster/{room.ada['id']}", json={"voice": ""})
    assert report(room)["voiced"] == ""


def test_one_that_changes_the_facts_is_not_shown(pirate_room, monkeypatch):
    room, calls = pirate_room, []
    monkeypatch.setattr(voices, "ask", lambda g, m, v, text, brief=False: calls.append(1) or "Arr, it be 5 m of cable, matey.")
    room.c.patch(f"/roster/{room.ada['id']}", json={"voice": "Another pirate"})
    assert wait_for(lambda: thread(room) and len(calls) >= voices.TRIES)
    assert wait_for(lambda: report(room)["voiced"] == "")
    assert room.c.post("/roster/voice-sample", json={"voice": PIRATE}).status_code == 502


def test_hear_it_and_the_limits(pirate_room):
    c = pirate_room.c
    assert c.post("/roster/voice-sample", json={"voice": PIRATE}).json()["text"].startswith("Arr! The new start screen")
    assert c.post("/roster/voice-sample", json={"voice": " "}).status_code == 400
    assert c.patch(f"/roster/{pirate_room.ada['id']}", json={"voice": "x" * 501}).status_code == 400
    assert c.post(f"/roster/{pirate_room.ada['id']}/duplicate", json={}).json()["voice"] == PIRATE
