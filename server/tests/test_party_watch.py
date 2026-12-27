"""The watcher's counting on its own, without a party (parties/monitor.py)."""
import json
from pathlib import Path

import pytest

from party_server.config import Config, load
from party_server.parties import monitor
from replay import replay
from watchsim import Watch

LOG = Path.home() / (".claude/projects/-home-joemuller-projects-mindpanel-pt-3b034c19-pixel/"
                     "3721ba20-0f90-4d91-a698-2e8a8d8e6be8.jsonl")


def loop(w, command="check", n=5, result="same"):
    for _ in range(n):
        w.step(command, result)


def test_five_the_same_interrupt_and_four_do_not():
    w = Watch()
    loop(w, n=4)
    assert w.end() == []
    loop(w)
    assert w.end() == ["interrupt"]


def test_the_same_loop_going_on_after_the_interruption_is_stuck():
    w = Watch()
    loop(w)
    w.step("look", "something else")   # the fifth is counted when the next message begins
    w.step("forum", "the thread")
    loop(w, n=6)
    assert w.said == ["interrupt", "stuck"]


@pytest.mark.parametrize("forgive", ["message", "turn", "work", "hour", "edit", "wait"])
def test_what_forgives_the_first_interruption(forgive):
    w = Watch()
    loop(w, n=6)
    assert w.said == ["interrupt"]
    if forgive == "message":
        monitor.touch(w.db, "c", now=w.now)
    elif forgive == "turn":
        w.end()
    elif forgive == "work":
        for i in range(3):
            w.step(f"read {i}", f"text {i}")
    elif forgive == "hour":
        w.now += 3700
    elif forgive == "edit":
        w.step(name="Edit", result="edited", file_path="a.py")
    else:
        monitor.reset(w.db, "c", now=w.now)
    loop(w, n=6)
    assert w.said == ["interrupt", "interrupt"]


def test_a_retry_that_works_is_not_repetition():
    w = Watch()
    for _ in range(4):
        w.step(result="connection refused", error=True)
    w.step(result="ok")
    w.step(result="ok")
    assert w.end() == []


def test_an_edit_that_fails_over_and_over_is_a_loop():
    w = Watch()
    for _ in range(5):
        w.step(name="Edit", result="String to replace not found", error=True, file_path="a.py")
    assert w.end() == ["interrupt"]


@pytest.mark.parametrize("command,changes", [
    ("git commit -m x", True), ("cd a && git -C b add .", True), ("echo x > a.txt", True), ("ls\nrm a", True),
    ("sed -i s/a/b/ f", True), ("pytest 2>&1 | tail", False), ("ls >/dev/null", False), ("ls 2>/dev/null", False),
    ('grep "a -> b" f', False), ("git status", False), ("awk '$1 > 3' f", False)])
def test_what_counts_as_a_change(command, changes):
    assert monitor._changes("Bash", {"command": command}) is changes


def test_a_slow_loop_is_never_stopped():
    w = Watch()
    for i in range(400):
        w.step(("status", "log")[i % 2], ("idle", "empty")[i % 2], after=60)
        w.tick()
    assert w.said == ["interrupt", "still"] and not w.stopped


def test_a_slow_loop_needs_the_whole_time():
    w = Watch()
    for i in range(20):
        w.step(("status", "log")[i % 2], after=60)
        w.tick()
    assert w.said == []


def test_an_answer_that_changes_by_a_number_is_not_noticed():
    """Said in docs/api.md: this is the price of never stopping work that moves."""
    w = Watch()
    for i in range(200):
        w.step("status", f"{i} rows", after=60)
        w.tick()
    assert w.said == []


def test_the_limits_are_settings(tmp_path, monkeypatch):
    assert (Config(token="t").repeat_at, Config(token="t").silence_after) == (5, 2700)
    monkeypatch.setenv("PARTY_REPEAT_AT", "8")
    monkeypatch.setenv("PARTY_SILENCE_AFTER", "60")
    monkeypatch.setenv("PARTY_DATA", str(tmp_path))
    monkeypatch.setenv("PARTY_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setenv("PARTY_TOKEN", "t")
    cfg = load()
    assert (cfg.repeat_at, cfg.silence_after) == (8, 60)


def test_only_the_last_word_of_the_cli_is_a_failure():
    retry = {"type": "system", "subtype": "api_retry", "attempt": 10, "max_retries": 10}
    assert monitor.retries(retry) == 10 and monitor.failure(retry) == ""
    assert monitor.failure({"is_error": False, "result": "Prompt is too long"}) == ""
    ended = {"is_error": True, "result": "API Error: 502", "terminal_reason": "api_error"}
    assert "after 10 retries" in monitor.failure(ended, 10)
    full = {"is_error": True, "result": "Prompt is too long", "terminal_reason": "prompt_too_long"}
    assert monitor.context_failure(monitor.failure(full))
    assert monitor.failure({"is_error": True, "result": "tool broke"}) == ""


def test_the_real_log_that_started_this():
    """The end of the log: ten retries of a request that could never fit, then nothing."""
    if not LOG.exists():
        pytest.skip("the log is on the user's machine only")
    lines = [json.loads(l) for l in LOG.open(encoding="utf-8") if l.strip()]
    errors = [e for e in lines if e.get("subtype") == "api_error"]
    assert [monitor.retries(e) for e in errors] == list(range(1, 11))
    said = errors[-1]["error"]["message"]
    assert monitor.failure({"is_error": True, "result": said, "terminal_reason": "api_error"}, 10) == monitor.CONTEXT_FULL
    seen = replay(LOG)
    assert seen["steps"] > 600 and seen["silent"] == []
    # The same grep, over and over, before the context ran out.
    assert seen["alarms"] and all(a["summary"].startswith("grep -nE") for a in seen["alarms"])
