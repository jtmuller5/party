"""The watcher's counting on its own, without a party (parties/monitor.py)."""
import json
from pathlib import Path

import pytest

from party_server.config import Config, load
from party_server.parties import monitor
from replay import replay, watch_db

LOG = Path.home() / (".claude/projects/-home-joemuller-projects-mindpanel-pt-3b034c19-pixel/"
                     "3721ba20-0f90-4d91-a698-2e8a8d8e6be8.jsonl")


class Watch:
    """One chat: each step is a message with one call, then its result."""

    def __init__(self, turn=1):
        self.db, self.turn, self.now, self.n, self.said = watch_db(), turn, 1_000_000.0, 0, []
        monitor.reset(self.db, "c", now=self.now)

    def see(self, event):
        action = monitor.observe(self.db, "c", event, self.turn, now=self.now)
        if action:
            self.said.append(action["kind"])

    def step(self, command="check", result="same", name="Bash", error=False, after=10, **inp):
        self.n += 1
        self.now += after
        self.see({"type": "assistant", "message": {"id": f"m{self.n}", "content": [
            {"type": "tool_use", "id": f"t{self.n}", "name": name, "input": inp or {"command": command}}]}})
        self.see({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{self.n}", "content": result, "is_error": error}]}})

    def end(self):
        self.see({"type": "result"})
        return self.said

    def next_turn(self):
        self.end()   # the CLI's result closes the last step
        self.turn += 1

    def tick(self):
        action = monitor._window_action(self.db, "c", self.now, 5, monitor.SILENCE_AFTER)
        if action:
            self.said.append(action["kind"])
        return self.said


def test_five_the_same_interrupt_and_four_do_not():
    w = Watch()
    for _ in range(4):
        w.step()
    assert w.end() == []
    w.step()
    assert w.end() == ["interrupt"]


def test_a_second_loop_of_another_kind_is_stuck_too():
    w = Watch()
    for _ in range(5):
        w.step("one")
    w.next_turn()
    w.step("look", result="something else")
    for _ in range(5):
        w.step("two")
    assert w.end() == ["interrupt", "stuck"]


def test_after_many_new_things_a_later_loop_interrupts_again():
    w = Watch()
    for _ in range(5):
        w.step("one")
    w.next_turn()
    for i in range(20):
        w.step(f"read {i}", result=str(i))
    for _ in range(5):
        w.step("two")
    assert w.end() == ["interrupt", "interrupt"]


def test_wait_for_starts_the_count_again():
    w = Watch()
    for _ in range(5):
        w.step()
    w.next_turn()
    monitor.reset(w.db, "c", now=w.now)
    for _ in range(5):
        w.step()
    assert w.end() == ["interrupt", "interrupt"]


@pytest.mark.parametrize("results", [lambda i: f"{i}/9 done", lambda i: f"row {i}"])
def test_changing_results_are_not_repetition(results):
    w = Watch()
    for i in range(12):
        w.step(result=results(i))
    assert w.end() == []


def test_results_that_differ_only_by_the_time_are_the_same():
    w = Watch()
    for i in range(5):
        w.step(result=f"still running at 12:0{i}:00")
    assert w.end() == ["interrupt"]


def test_a_retry_that_works_is_not_repetition():
    w = Watch()
    for _ in range(4):
        w.step(result="connection refused", error=True)
    w.step(result="ok")
    w.step(result="ok")
    assert w.end() == []


def test_an_edit_between_identical_commands_is_progress():
    w = Watch()
    for i in range(8):
        w.step("pytest", result="1 failed")
        w.step(name="Edit", result="edited", file_path="a.py", old_string=str(i), new_string=str(i + 1))
    w.now += monitor.SILENCE_AFTER
    assert w.tick() == [] and w.end() == []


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


def alternate(w, steps, every):
    for i in range(steps):
        w.step(("status", "log")[i % 2], result=f"{('idle', 'empty')[i % 2]} at 10:{i % 60:02d}", after=every)
        w.tick()


def test_two_commands_in_turn_for_the_whole_window_are_caught():
    w = Watch()
    alternate(w, 30, 100)   # 50 minutes
    assert w.said == ["interrupt"]
    w.next_turn()
    alternate(w, 30, 100)
    assert w.said == ["interrupt", "stuck"]


def test_a_short_run_of_two_commands_is_not_yet_a_loop():
    w = Watch()
    alternate(w, 20, 60)   # 20 minutes
    assert w.said == []


def test_a_few_quick_repeats_after_a_long_job_are_not_the_window_loop():
    w = Watch()
    w.step("start the render", result="started")
    w.now += monitor.SILENCE_AFTER + 600
    alternate(w, 6, 5)
    assert w.said == []


def test_a_researcher_opening_new_sources_for_hours_stays_quiet():
    w = Watch()
    for i in range(200):
        w.step(name="WebFetch", result=f"page {i}", after=60, url=f"https://example.org/{i}")
        if i % 7 == 0:   # and looking at its own notes again and again
            w.step("cat notes", result="notes", after=10)
        w.tick()
    assert w.end() == []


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
    assert monitor.failure({"is_error": False, "result": "context limit"}) == ""
    ended = {"is_error": True, "result": "API Error: 502", "terminal_reason": "api_error"}
    assert "after 10 retries" in monitor.failure(ended, 10)
    full = {"is_error": True, "result": "Prompt is too long", "terminal_reason": "prompt_too_long"}
    assert "fresh session" in monitor.failure(full)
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
    # The same grep, over and over, in the two stretches before the context ran out.
    assert [a["summary"][:8] for a in seen["alarms"]] == ["grep -nE", "grep -nE"]
