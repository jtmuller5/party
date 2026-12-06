"""Todos as files (loops/todos.py, 2026-12-06): one `.party/todos/<id>.json` per open todo,
read back from the project folders; the shape is checked; closing deletes the file; an
answered decision waits for a run; the run's prompt shows them."""
import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing

from fastapi import HTTPException

from party_server.loops import todos


class TodosTestCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db_path = os.path.join(self.d, "t.sqlite3")
        with closing(self._db()) as conn:
            conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, path TEXT,"
                         " archived INTEGER NOT NULL DEFAULT 0, archived_at REAL)")
            for pid in ("p1", "p2", "old"):
                os.makedirs(os.path.join(self.d, pid))
                conn.execute("INSERT INTO projects (id, name, path, archived) VALUES (?,?,?,?)",
                             (pid, pid.upper(), os.path.join(self.d, pid), 1 if pid == "old" else 0))
            conn.commit()
        todos.configure(self._db)

    def _db(self):
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def _files(self, pid):
        f = os.path.join(self.d, pid, ".party", "todos")
        return sorted(x for x in os.listdir(f) if not x.startswith(".")) if os.path.isdir(f) else []

    def test_add_writes_a_file_and_lists_it(self):
        t = todos.add_todo("p1", todos.TodoIn(text="Rotate the key", why="it leaked"))
        self.assertEqual(self._files("p1"), [t["id"] + ".json"])
        self.assertEqual(t["added_by"], "agent")
        [row] = todos.list_todos("p1")
        self.assertEqual((row["text"], row["why"], row["assignee"]), ("Rotate the key", "it leaked", "joe"))

    def test_the_shape_is_checked(self):
        for body in (todos.TodoIn(text="x" * 121),
                     todos.TodoIn(text="Pick", kind="decision", options=["A"]),
                     todos.TodoIn(text="Do it", options=["A", "B"]),
                     todos.TodoIn(text="Pick", kind="decision", options=["A", "B"], recommend="C"),
                     todos.TodoIn(text="Pick", kind="decision", options=["A", "B"], assignee="agent")):
            with self.assertRaises(HTTPException):
                todos.add_todo("p1", body)
        self.assertEqual(self._files("p1"), [])

    def test_added_by_follows_assignee_unless_given(self):
        self.assertEqual(todos.add_todo("p1", todos.TodoIn(text="a", assignee="agent"))["added_by"], "joe")
        self.assertEqual(todos.add_todo("p1", todos.TodoIn(text="b", added_by="joe"))["added_by"], "joe")

    def test_a_hand_written_file_needs_only_text(self):
        f = os.path.join(self.d, "p1", ".party", "todos")
        os.makedirs(f)
        with open(os.path.join(f, "buy-battery.json"), "w") as fh:
            json.dump({"text": "Buy a UPS battery"}, fh)
        with open(os.path.join(f, "junk.json"), "w") as fh:
            fh.write("not json")
        [row] = todos.open_todos()
        self.assertEqual((row["id"], row["project_name"], row["kind"]), ("buy-battery", "P1", "task"))

    def test_open_todos_spans_projects_newest_first(self):
        a = todos.add_todo("p1", todos.TodoIn(text="first"))
        time.sleep(0.01)
        b = todos.add_todo("p2", todos.TodoIn(text="second"))
        todos.add_todo("p2", todos.TodoIn(text="for the agent", assignee="agent"))
        self.assertEqual([t["id"] for t in todos.open_todos()], [b["id"], a["id"]])
        self.assertEqual([t["text"] for t in todos.open_todos(assignee="agent")], ["for the agent"])

    def test_closing_a_task_deletes_it_and_amend_rewrites_it(self):
        t = todos.add_todo("p1", todos.TodoIn(text="Rotate the key"))
        self.assertEqual(todos.update_todo(t["id"], todos.TodoPatch(detail="new info"))["detail"], "new info")
        todos.update_todo(t["id"], todos.TodoPatch(done=True, answer="done in abc123"))
        self.assertEqual(self._files("p1"), [])
        with self.assertRaises(HTTPException):
            todos.update_todo(t["id"], todos.TodoPatch(done=True))

    def test_an_answered_decision_waits_for_a_run(self):
        d = todos.add_todo("p1", todos.TodoIn(text="Ship?", kind="decision", options=["Yes", "No"]))
        todos.update_todo(d["id"], todos.TodoPatch(answer="Yes", done=True))
        with closing(self._db()) as conn:
            self.assertEqual([a["answer"] for a in todos.answered_undelivered(conn, "p1")], ["Yes"])
            todos.mark_delivered(conn, "p1")
            self.assertEqual(todos.answered_undelivered(conn, "p1"), [])
        self.assertEqual(self._files("p1"), [])

    def test_open_for_agent_oldest_first(self):
        a = todos.add_todo("p1", todos.TodoIn(text="one", assignee="agent"))
        time.sleep(0.01)
        b = todos.add_todo("p1", todos.TodoIn(text="two", assignee="agent"))
        todos.add_todo("p1", todos.TodoIn(text="for the user"))
        with closing(self._db()) as conn:
            self.assertEqual([t["id"] for t in todos.open_for_agent(conn, "p1")], [a["id"], b["id"]])

    def test_note_once_files_one_while_it_stays_open(self):
        with closing(self._db()) as conn:
            self.assertTrue(todos.note_once(conn, "p1", "The loop keeps failing", "The loop keeps failing: 3 runs"))
            self.assertFalse(todos.note_once(conn, "p1", "The loop keeps failing", "The loop keeps failing: 4 runs"))
        [t] = todos.list_todos("p1")
        todos.update_todo(t["id"], todos.TodoPatch(done=True))
        with closing(self._db()) as conn:
            self.assertTrue(todos.note_once(conn, "p1", "The loop keeps failing", "again"))

    def test_broadcast_skips_archived_projects(self):
        got = todos.broadcast_todo(todos.BroadcastIn(text="Update the README"))
        self.assertEqual(got["created"], 2)
        self.assertEqual(len(self._files("p1")) + len(self._files("p2")), 2)
        self.assertEqual(self._files("old"), [])
        with self.assertRaises(HTTPException):
            todos.broadcast_todo(todos.BroadcastIn(text="x", project_ids=["old"]))

    def test_add_by_folder(self):
        t = todos.add_todo_by_path(todos.TodoPathIn(text="Renew", project_path=os.path.join(self.d, "p2")))
        self.assertEqual(t["project_id"], "p2")
        with self.assertRaises(HTTPException):
            todos.add_todo_by_path(todos.TodoPathIn(text="x", project_path="/nowhere"))


if __name__ == "__main__":
    unittest.main()
