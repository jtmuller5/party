"""One chat fed to the watcher as the engine feeds it, on a clock of its own."""
from party_server.config import SILENCE_AFTER
from party_server.parties import monitor
from replay import watch_db


class Watch:
    def __init__(self, db=None):
        self.db, self.turn, self.now, self.n, self.said, self.stopped = db or watch_db(), 1, 1_000_000.0, 0, [], False
        self.db.execute("DELETE FROM party_watch")
        monitor.begin(self.db, "c", self.turn, now=self.now)

    def act(self, action):
        """What Engine.watch_action does to the watcher's record."""
        if not action:
            return
        self.said.append(action["kind"])
        if action["kind"] == "still":
            monitor.told_still(self.db, "c")
        elif action["kind"] == "stuck":
            self.stopped = True
        else:   # interrupted: Party's message starts the next turn
            monitor.touch(self.db, "c", now=self.now)
            monitor.struck(self.db, "c", action, now=self.now)
            self.turn += 1
            monitor.begin(self.db, "c", self.turn, now=self.now)

    def see(self, event):
        self.act(monitor.observe(self.db, "c", event, self.turn, now=self.now))

    def tick(self):
        self.act(monitor.slow_loop(self.db, "c", self.now, SILENCE_AFTER))
        return self.said

    def call(self, command="check", name="Bash", parent=None, mid=None, **inp):
        self.n += 1
        tid = f"t{self.n}"
        self.see({"type": "assistant", "parent_tool_use_id": parent, "message": {"id": mid or f"m{self.n}", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp or {"command": command}}]}})
        return tid

    def result(self, tid, result="same", error=False, parent=None):
        self.see({"type": "user", "parent_tool_use_id": parent, "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": error}]}})

    def step(self, command="check", result="same", name="Bash", error=False, after=10, parent=None, **inp):
        self.now += after
        turn = self.turn
        tid = self.call(command, name, parent, **inp)
        if turn == self.turn:   # an interruption came first: this turn is over
            self.result(tid, result, error, parent)

    def end(self):
        """The turn ends by itself; the next one begins."""
        self.see({"type": "result"})
        monitor.finish(self.db, "c")
        self.turn += 1
        monitor.begin(self.db, "c", self.turn, now=self.now)
        return self.said
