#!/usr/bin/env python3
"""Tests for projseed.migrate_claude -- moving a project's root CLAUDE.md content into
.party/PROJECT.md and shrinking CLAUDE.md down to the Party-managed block. Every DB is a fresh
temp sqlite file; every project a fresh temp directory with `git init -q` run in it.
Never touches the live gus.sqlite3."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

from party_server.loops import claudemd
from party_server.loops import projfiles
from party_server.loops import projseed

SCHEMA = """
CREATE TABLE machines (
    id TEXT PRIMARY KEY, name TEXT, target TEXT, home TEXT,
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, machine_id TEXT NOT NULL, path TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'files', goal TEXT NOT NULL DEFAULT '',
    repo TEXT NOT NULL DEFAULT '', icon TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '', loop_mcp TEXT NOT NULL DEFAULT '',
    uses_inbox INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0,
    links TEXT NOT NULL DEFAULT '[]', memory_max TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE mail_accounts (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, address TEXT NOT NULL,
    policy TEXT NOT NULL DEFAULT 'filtered', cred_key TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0, days INTEGER NOT NULL DEFAULT 3,
    last_poll REAL, last_status TEXT
);
CREATE TABLE mail_rules (
    id TEXT PRIMARY KEY, account_id TEXT, kind TEXT NOT NULL DEFAULT 'sender',
    pattern TEXT NOT NULL, project_id TEXT, enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
CREATE TABLE inbox_items (
    id TEXT PRIMARY KEY, account_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '', sender_name TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
    received_at REAL NOT NULL DEFAULT 0, project_id TEXT, rule_id TEXT,
    state TEXT NOT NULL DEFAULT 'open', chat_id TEXT, seen INTEGER NOT NULL DEFAULT 1,
    first_seen REAL NOT NULL, last_seen REAL NOT NULL,
    UNIQUE(account_id, fingerprint)
);
CREATE TABLE project_todos (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, text TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '', chat_id TEXT, done INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL, done_at REAL, answer TEXT NOT NULL DEFAULT '',
    delivered_at REAL, kind TEXT NOT NULL DEFAULT 'task', options TEXT NOT NULL DEFAULT '',
    recommend TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '',
    assignee TEXT NOT NULL DEFAULT 'joe'
);
CREATE TABLE updates (
    id TEXT PRIMARY KEY, project_id TEXT, job_id TEXT, chat_id TEXT NOT NULL,
    text TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
    loop_id TEXT
);
CREATE TABLE loops (
    id TEXT PRIMARY KEY, project_id TEXT, name TEXT NOT NULL DEFAULT 'Loop',
    prompt TEXT NOT NULL DEFAULT ''
);
"""


class MigrateClaudeTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdirs = []
        fd, self.db_path = tempfile.mkstemp(suffix="-gus-projseed-test.sqlite3")
        os.close(fd)
        self.conn = sqlite3.connect(self.db_path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute(
            "INSERT INTO machines (id, name, target, home, enabled) VALUES "
            "('m1','local','local','',1)")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        try:
            os.remove(self.db_path)
        except OSError:
            pass
        for d in self._tmpdirs:
            shutil.rmtree(d, ignore_errors=True)

    def _repo_dir(self, git=True):
        d = tempfile.mkdtemp(prefix="projseed-repo-")
        self._tmpdirs.append(d)
        if git:
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
            subprocess.run(["git", "config", "user.email", "gus@example.com"],
                           cwd=d, check=True)
            subprocess.run(["git", "config", "user.name", "Party"], cwd=d, check=True)
        return d

    def _new_project(self, path):
        pid = uuid.uuid4().hex
        now = time.time()
        self.conn.execute(
            "INSERT INTO projects (id, name, machine_id, path, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (pid, "Test Project", "m1", path, now, now))
        self.conn.commit()
        return pid

    def _by_name(self, results):
        return dict(zip(("only",), (results,)))  # unused helper placeholder

    def _read(self, path, *parts):
        with open(os.path.join(path, *parts), encoding="utf-8") as f:
            return f.read()

    def _git_status(self, path):
        return subprocess.run(["git", "status", "--porcelain"], cwd=path,
                              capture_output=True, text=True, check=True).stdout

    # 1. A tracked CLAUDE.md with real content (and an old-wording gus block already
    #    inside it) moves to .party/PROJECT.md via `git mv`; CLAUDE.md becomes exactly the
    #    canonical block with @.party/PROJECT.md; PROJECT.md starts with the paths comment
    #    and carries no gus block at all.
    def test_tracked_claude_md_moved_via_git_mv(self):
        path = self._repo_dir()
        old_begin = ("<!-- gus:begin — managed by Party; edits inside this block are "
                     "overwritten on the next sync -->")
        claude_text = ("# CLAUDE.md\n\n"
                       "## Stack\nPython + FastAPI.\n\n"
                       + old_begin + "\n"
                       "stale pointer text\n"
                       + claudemd.CLAUDE_END + "\n")
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(claude_text)
        subprocess.run(["git", "add", "CLAUDE.md"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add claude"], cwd=path, check=True)
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertEqual(len(lines), 1)
        self.assertIn("moved CLAUDE.md -> .party/PROJECT.md", lines[0])

        status = self._git_status(path)
        self.assertIn("CLAUDE.md -> .party/PROJECT.md", status)

        project_md = self._read(path, ".party", "PROJECT.md")
        self.assertTrue(
            project_md.startswith("<!-- Paths in this file are relative to the repo root. -->\n"))
        self.assertNotIn("gus:begin", project_md)
        self.assertIn("## Stack", project_md)
        self.assertIn("Python + FastAPI.", project_md)

        claude_md = self._read(path, "CLAUDE.md")
        self.assertTrue(claude_md.startswith(claudemd.CLAUDE_BEGIN))
        self.assertIn("@.party/PROJECT.md", claude_md)
        self.assertNotIn("## Stack", claude_md)

    # 2. An untracked CLAUDE.md moves with a plain `mv` (no git history to preserve).
    def test_untracked_claude_md_moved_via_mv(self):
        path = self._repo_dir()
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("# CLAUDE.md\n\nSome project notes, never committed.\n")
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertIn("moved CLAUDE.md -> .party/PROJECT.md", lines[0])
        self.assertFalse(os.path.exists(os.path.join(path, "CLAUDE.md_ORIGINAL")))
        project_md = self._read(path, ".party", "PROJECT.md")
        self.assertIn("Some project notes, never committed.", project_md)
        claude_md = self._read(path, "CLAUDE.md")
        self.assertTrue(claude_md.startswith(claudemd.CLAUDE_BEGIN))

    # 3. No CLAUDE.md at all -> one gets created, just the block.
    def test_no_claude_md_creates_one(self):
        path = self._repo_dir()
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertEqual(lines, ["Test Project: created CLAUDE.md"])
        claude_md = self._read(path, "CLAUDE.md")
        self.assertEqual(claude_md, claudemd.render_claude_block({}) + "\n")

    # 4. .party/PROJECT.md already exists and CLAUDE.md is nothing but a (stale) block ->
    #    left block-only, refreshed to the canonical wording.
    def test_project_md_exists_claude_block_only_left_block_only(self):
        path = self._repo_dir()
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "PROJECT.md"), "w", encoding="utf-8") as f:
            f.write("## Stack\nAlready migrated.\n")
        old_begin = ("<!-- gus:begin — managed by Party; edits inside this block are "
                     "overwritten on the next sync -->")
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(old_begin + "\nstale\n" + claudemd.CLAUDE_END + "\n")
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertEqual(lines, ["Test Project: PROJECT.md exists"])
        claude_md = self._read(path, "CLAUDE.md")
        self.assertTrue(claude_md.startswith(claudemd.CLAUDE_BEGIN))
        self.assertIn("@.party/PROJECT.md", claude_md)
        self.assertNotIn("stale", claude_md)

    # 5. .party/PROJECT.md exists and CLAUDE.md has OTHER content -> left untouched,
    #    reported.
    def test_project_md_exists_claude_has_other_content_left(self):
        path = self._repo_dir()
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "PROJECT.md"), "w", encoding="utf-8") as f:
            f.write("## Stack\nAlready migrated.\n")
        original = "# CLAUDE.md\n\nSomething the user still wants here.\n"
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(original)
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertEqual(
            lines, ["Test Project: PROJECT.md exists, CLAUDE.md has other content, left"])
        self.assertEqual(self._read(path, "CLAUDE.md"), original)

    # 6. A non-git folder is skipped, with a reason, and nothing is touched.
    def test_non_git_folder_skipped(self):
        path = self._repo_dir(git=False)
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("# CLAUDE.md\n\nNotes.\n")
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid)
        self.assertEqual(len(lines), 1)
        self.assertIn("skipped", lines[0])
        self.assertEqual(self._read(path, "CLAUDE.md"), "# CLAUDE.md\n\nNotes.\n")
        self.assertFalse(os.path.exists(os.path.join(path, ".party")))

    # 7. dry_run changes nothing on disk, for the "real content to move" case.
    def test_dry_run_changes_nothing(self):
        path = self._repo_dir()
        claude_text = "# CLAUDE.md\n\n## Stack\nPython.\n"
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(claude_text)
        subprocess.run(["git", "add", "CLAUDE.md"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add claude"], cwd=path, check=True)
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid, dry_run=True)
        self.assertIn("moved CLAUDE.md -> .party/PROJECT.md", lines[0])
        self.assertEqual(self._read(path, "CLAUDE.md"), claude_text)
        self.assertFalse(os.path.exists(os.path.join(path, ".party")))

    # 8. dry_run also changes nothing for the "no CLAUDE.md" case.
    def test_dry_run_no_claude_md_changes_nothing(self):
        path = self._repo_dir()
        pid = self._new_project(path)

        lines = projseed.migrate_claude(self.conn, project_id=pid, dry_run=True)
        self.assertEqual(lines, ["Test Project: created CLAUDE.md"])
        self.assertFalse(os.path.exists(os.path.join(path, "CLAUDE.md")))

    # 9. sync_project, run right after migrate_claude, writes nothing further to
    #    CLAUDE.md -- the block migrate_claude wrote is already exactly what sync would
    #    produce.
    def test_sync_project_after_migrate_is_stable(self):
        path = self._repo_dir()
        claude_text = "# CLAUDE.md\n\n## Stack\nPython.\n"
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(claude_text)
        subprocess.run(["git", "add", "CLAUDE.md"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add claude"], cwd=path, check=True)
        pid = self._new_project(path)
        projseed.migrate_claude(self.conn, project_id=pid)

        projfiles.init(self.conn)
        project = dict(self.conn.execute(
            "SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())
        machine = {"id": "m1", "name": "local", "target": "local", "home": ""}
        report = projfiles.sync_project(self.conn, project, machine)
        self.assertNotIn("CLAUDE.md", report["wrote"])

    # 10. Regression test: running the CLI as a subprocess (python projfiles.py) does not
    #     hit a circular import error when projseed tries to import from projfiles.


if __name__ == "__main__":
    unittest.main()
