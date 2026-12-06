"""Each loop's own folder, .party/loops/<slug>/ (loopdir.py)."""
import os
import sqlite3
import subprocess
import tempfile
import unittest

from party_server.loops import loopdir

LOCAL = {"target": "local"}


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE loops (id TEXT, name TEXT, project_id TEXT, "
                 "machine_id TEXT, workdir TEXT, dir_slug TEXT NOT NULL DEFAULT '')")
    return conn


class SlugTests(unittest.TestCase):
    def test_slug_is_stored_and_survives_a_rename(self):
        conn = _conn()
        conn.execute("INSERT INTO loops VALUES ('a1b2c3d4', 'Job Search', 'p', "
                     "'chonky', '', '')")
        row = conn.execute("SELECT * FROM loops").fetchone()
        self.assertEqual(loopdir.slug_for(conn, row), "job-search")
        conn.execute("UPDATE loops SET name = 'Jobs'")
        row = conn.execute("SELECT * FROM loops").fetchone()
        self.assertEqual(loopdir.slug_for(conn, row), "job-search")

    def test_same_name_in_one_project_gets_the_id(self):
        conn = _conn()
        conn.execute("INSERT INTO loops VALUES ('aaaaaa11', 'Jobs', 'p', 'c', '', 'jobs')")
        conn.execute("INSERT INTO loops VALUES ('bbbbbb22', 'Jobs', 'p', 'c', '', '')")
        row = conn.execute("SELECT * FROM loops WHERE id = 'bbbbbb22'").fetchone()
        self.assertEqual(loopdir.slug_for(conn, row), "jobs-bbbbbb")


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gus-loopdir-")
        subprocess.run(["git", "init", "-q", self.dir], check=True)

    def test_seeds_lists_and_reads_back_an_edit(self):
        text, files, notes = loopdir.open_folder(LOCAL, self.dir, "watch", "Do the thing.")
        self.assertEqual((text, files, notes), ("Do the thing.", ["LOOP.md"], 0))
        path = os.path.join(self.dir, ".party/loops/watch")
        with open(os.path.join(path, "LOOP.md"), "w") as f:
            f.write("Do the thing better.\n")
        with open(os.path.join(path, "seen.txt"), "w") as f:
            f.write("x\n")
        with open(os.path.join(path, "NOTES.md"), "w") as f:
            f.write("a\nb\nc\n")
        text, files, notes = loopdir.open_folder(LOCAL, self.dir, "watch", "ignored seed")
        self.assertEqual((text, files, notes),
                         ("Do the thing better.", ["LOOP.md", "NOTES.md", "seen.txt"], 3))

    def test_write_then_read(self):
        self.assertTrue(loopdir.write_loop_md(LOCAL, self.dir, "w", "From the phone."))
        self.assertEqual(loopdir.open_folder(LOCAL, self.dir, "w", "seed")[0],
                         "From the phone.")

    def test_not_a_repo_has_no_folder(self):
        plain = tempfile.mkdtemp(prefix="gus-loopdir-plain-")
        with self.assertRaises(loopdir.Unreachable):
            loopdir.open_folder(LOCAL, plain, "x", "seed")
        self.assertFalse(loopdir.write_loop_md(LOCAL, plain, "x", "text"))
        self.assertFalse(os.path.exists(os.path.join(plain, ".party")))

    def test_prompt_block_names_the_folder_and_its_files(self):
        block = loopdir.prompt_block("watch", ["LOOP.md", "NOTES.md"])
        self.assertIn(".party/loops/watch/LOOP.md", block)
        self.assertIn("  NOTES.md", block)

    def test_notes_over_the_cap_asks_for_a_trim(self):
        self.assertNotIn("trim it", loopdir.prompt_block("w", ["NOTES.md"], 120))
        block = loopdir.prompt_block("w", ["NOTES.md"], 607)
        self.assertIn("NOTES.md is 607 lines, over 300", block)
        self.assertIn(".party/loops/w/journal/", block)

    def test_a_long_loop_md_asks_for_a_trim_by_characters(self):
        self.assertNotIn("over the cap", loopdir.prompt_block("w", [], 0, "short\n" * 20))
        wide = ("x" * 1000 + "\n") * 16          # a job-search loop's shape: few lines, very long
        self.assertIn("LOOP.md is 16,016 characters and 16 lines, over the cap",
                      loopdir.prompt_block("w", [], 0, wide))
        self.assertIn("over the cap", loopdir.prompt_block("w", [], 0, "a\n" * 151))

    def test_a_big_subfolder_folds_and_never_hides_the_top_files(self):
        files = ["LOOP.md", "NOTES.md", "send.py", "__pycache__/send.cpython-312.pyc"]
        files += ["candidates/2026-10-%02d.md" % d for d in range(1, 31)]
        files += ["emails/2026-10-%02d.txt" % d for d in range(1, 31)]
        files += ["lists/a.md", "lists/b.md"]
        block = loopdir.prompt_block("job", sorted(files))
        for f in ("  LOOP.md", "  NOTES.md", "  send.py", "  lists/a.md"):
            self.assertIn(f, block)
        self.assertIn("  emails/ (30 files, last by name: 2026-10-30.txt)", block)
        self.assertNotIn("2026-10-01", block)
        self.assertNotIn("pycache", block)
        self.assertNotIn("and more", block)


if __name__ == "__main__":
    unittest.main()
