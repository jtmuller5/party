#!/usr/bin/env python3
"""notes_size_block: the line counts a run is told at the top of its prompt.

Runs `wc` on a real temp folder through the local `_shell`, so the parsing is tested
against what `wc -lc` actually prints.
"""

import os
import sys
import tempfile
import unittest

_TMP_DB = os.path.join(tempfile.mkdtemp(prefix="gus-notes-size-test-"), "gus-test.sqlite3")
os.environ["GUS_DB"] = _TMP_DB
sys.path.insert(0, os.path.dirname(__file__))

from party_server.loops import loops  # noqa: E402

LOCAL = {"target": "local", "name": "chonky"}


def _project(files: dict) -> str:
    d = tempfile.mkdtemp(prefix="gus-notes-size-")
    os.makedirs(os.path.join(d, ".party"))
    for name, text in files.items():
        with open(os.path.join(d, ".party", name), "w") as f:
            f.write(text)
    return d


class NotesSize(unittest.TestCase):
    def test_missing_folder_says_nothing(self):
        self.assertEqual(loops.notes_size_block(LOCAL, "/nonexistent/gus-test"), "")

    def test_empty_project(self):
        out = loops.notes_size_block(LOCAL, _project({}))
        self.assertTrue(out.startswith("Notes files: none yet"))
        self.assertNotIn("Loaded every session", out)

    def test_counts_and_loaded_line(self):
        d = _project({"PLAN.md": "x\n" * 10, "NOTES.md": "y\n" * 20,
                      "GOAL.md": "g\n" * 5, "PROJECT.md": "p\n" * 30})
        out = loops.notes_size_block(LOCAL, d)
        self.assertIn(".party/PLAN.md 10 lines (limit 100)", out)
        self.assertIn(".party/NOTES.md 20 lines (limit 300)", out)
        self.assertIn("Loaded every session: GOAL.md 5/40   PROJECT.md 30/400 lines", out)
        self.assertIn("under 1k tokens", out)
        self.assertNotIn("OVER", out)

    def test_project_over_cap_is_flagged(self):
        d = _project({"PLAN.md": "x\n", "NOTES.md": "y\n",
                      "PROJECT.md": ("long line " * 40 + "\n") * 450})
        out = loops.notes_size_block(LOCAL, d)
        self.assertIn("PROJECT.md 450/400", out)
        self.assertIn(".party/PROJECT.md OVER its cap", out)
        self.assertIn("~45k tokens", out)

    def test_loaded_files_without_notes(self):
        out = loops.notes_size_block(LOCAL, _project({"LOOP.md": "l\n" * 160}))
        self.assertTrue(out.startswith("Notes files: none yet"))
        self.assertIn(".party/LOOP.md OVER its cap", out)


if __name__ == "__main__":
    unittest.main()
