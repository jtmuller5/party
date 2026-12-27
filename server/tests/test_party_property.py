"""Many random histories: healthy work is never interrupted or stopped, and a real loop
always gets something done about it within the limit."""
import random

import pytest

from party_server.config import REPEAT_AT, SILENCE_AFTER
from party_server.parties import monitor
from replay import watch_db
from watchsim import Watch

HISTORIES = 1000


class Healthy:
    """Things a working agent does. Every one of them looks a little like a loop."""

    def __init__(self, w, rng):
        self.w, self.rng, self.n = w, rng, 0

    def new(self):
        self.n += 1
        return self.n

    def gap(self):
        return self.rng.choice((1, 5, 30, 120, 600))

    def something_else(self):
        k = self.new()
        self.w.step(f"cat file{k}", f"contents {k}", after=self.gap())

    def edit_and_test(self):
        for _ in range(self.rng.randint(2, 8)):
            k = self.new()
            self.w.step(name="Edit", result="edited", after=self.gap(), file_path="a.py", old_string=str(k))
            self.w.step("pytest", "1 failed", after=self.gap())

    def poll_that_moves(self):
        for _ in range(self.rng.randint(2, 20)):
            self.w.step("tail -1 log", f"{self.new()}% done", after=self.gap())

    def poll_a_few_times(self):
        k = self.new()
        for _ in range(self.rng.randint(2, REPEAT_AT - 1)):
            self.w.step(f"status {k}", "running", after=self.gap())
        self.something_else()

    def timer_only(self):
        for _ in range(self.rng.randint(5, 20)):
            k = self.new()
            self.w.step("tail -1 render.log", f"rendering [{k // 60:02}:{k % 60:02}<09:00]", after=self.rng.choice((5, 30)))
        self.something_else()

    def research(self):
        for _ in range(self.rng.randint(3, 25)):
            k = self.new()
            self.w.step(name="WebFetch", result=f"page {k}", after=self.gap(), url=f"https://example.org/{k}")

    def searches_by_date(self):
        month = self.new()
        for day in range(1, self.rng.randint(6, 25)):
            self.w.step(f"journalctl --since 2026-{month}-{day}", "-- No entries --", after=self.gap())

    def many_at_once(self):
        k, ids = self.new(), []
        self.w.now += self.gap()
        for _ in range(self.rng.randint(5, 10)):
            ids.append(self.w.call(f"git status {k}", mid=f"parallel{k}"))
        for tid in ids:
            self.w.result(tid, "clean")

    def subagents(self):
        k = self.new()
        names = [f"task{k}-{i}" for i in range(self.rng.randint(2, 6))]
        for name in names:
            self.w.step("git status", "clean", parent=name, after=1)
        for _ in range(self.rng.randint(0, 3)):
            for name in names:
                self.w.step("ls", "src", parent=name, after=1)
                self.w.step(f"cat {name}{self.new()}", "text", parent=name, after=self.gap())

    def pause(self):
        self.something_else()
        self.w.now += self.rng.choice((900, 3600, 3 * 3600))
        self.something_else()

    def message(self):
        monitor.touch(self.w.db, "c", now=self.w.now)

    def next_turn(self):   # its own, or the user's, which is not watched at all
        self.w.end()

    def restart(self):
        monitor.begin(self.w.db, "c", self.w.turn, now=self.w.now)

    def run(self, ops):
        kinds = (self.something_else, self.edit_and_test, self.poll_that_moves, self.poll_a_few_times, self.timer_only,
                 self.research, self.searches_by_date, self.many_at_once, self.subagents, self.pause, self.message,
                 self.next_turn, self.restart)
        done = []
        for _ in range(ops):
            op = self.rng.choice(kinds)
            done.append(op.__name__)
            op()
            self.w.tick()
        return done


def test_healthy_work_is_never_interrupted_or_stopped():
    db = watch_db()
    for seed in range(HISTORIES):
        rng = random.Random(seed)
        w = Watch(db)
        done = Healthy(w, rng).run(rng.randint(3, 8))
        w.end()
        assert w.said == [], f"seed {seed}: {w.said} after {done}"


@pytest.mark.parametrize("half", (0, 1))
def test_a_real_loop_is_always_acted_on_within_the_limit(half):
    db = watch_db()
    for seed in range(half * HISTORIES // 2, (half + 1) * HISTORIES // 2):
        rng = random.Random(seed)
        w = Watch(db)
        Healthy(w, rng).run(rng.randint(0, 2))
        w.end()
        assert w.said == []
        size, clocked = rng.randint(1, 4), rng.random() < 0.3
        exact = size == 1 and not clocked
        every = 5 if seed % 25 == 0 else rng.choice((45, 120, 300))   # the fast ones are slow to run

        def once(i):
            answer = f"nothing new at 10:{i % 60:02}:{seed % 60:02}" if clocked else "nothing new"
            w.step(f"loop {seed} {i % size}", answer, after=every)
            w.tick()

        def until(count, limit):
            start, i = w.now, 0
            while len(w.said) < count and w.now - start <= limit:
                once(i)
                i += 1

        # The same call five times over (one more step shows the fifth has ended), or, for a
        # loop that is not exact, forty-five minutes and eight steps of it.
        limit = (REPEAT_AT + 1) * every if exact else max(SILENCE_AFTER + 2 * every, 9 * every + 4 * every)
        until(1, limit)
        assert w.said == ["interrupt"], f"seed {seed}: {w.said} size {size} every {every} clocked {clocked}"
        until(2, limit)
        # The same loop again: an exact one is stuck, a slow one is only told about.
        assert w.said == ["interrupt", "stuck" if exact else "still"], f"seed {seed}: {w.said} {size} {every} {clocked}"
        assert w.stopped == exact
