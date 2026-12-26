"""Watching for agents that repeat work or go quiet (parties/monitor.py)."""
from conftest import wait_for
from test_parties import Room, plain, room  # noqa: F401


def start(room, task):
    room.call("create_agent", role="researcher", title="Watch", task=task)
    agent = room.until("Researcher 1", "working")
    room.say("coordinator")
    return agent


def cleanup(room):
    room.c.post(f"/parties/{room.id}/stop")
    wait_for(lambda: not room.get()["party"]["coordinator_busy"])


def test_five_identical_results_interrupt_then_mark_stuck(room):
    start(room, "FAKE:repeat")
    said = room.heard("Researcher 1", "repeated 5 times")
    assert "printf same" in said and "another way" in said
    room.until("Researcher 1", "working")
    assert "repeated 5 times" in room.heard("Coordinator", "repeated 5 times")
    room.until("Researcher 1", "stuck")
    assert "repeated" in room.db("SELECT report FROM party_members WHERE party_id = ? AND name = 'Researcher 1'",
                                 room.id)[0]["report"]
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
