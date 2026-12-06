#!/usr/bin/env python3
"""Tests for projfiles.py. Every DB is a fresh temp sqlite file; every project a fresh
temp directory with `git init -q` run in it. Never touches the live gus.sqlite3."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from party_server.loops import claudemd
from party_server.loops import goals
from party_server.loops import projfiles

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


class ProjfilesTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdirs = []
        self.db_path = self._mktemp_path("gus-test.sqlite3")
        self.conn = sqlite3.connect(self.db_path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        projfiles.init(self.conn)
        def _connect():
            c = sqlite3.connect(self.db_path)
            c.row_factory = sqlite3.Row
            return c
        projfiles.configure(db=_connect, machine=None)

        self.conn.execute(
            "INSERT INTO machines (id, name, target, home, enabled) VALUES "
            "('m1','local','local','',1)")
        self.conn.execute(
            "INSERT INTO mail_accounts (id, name, address, policy, cred_key, enabled, days) "
            "VALUES ('gus','Party','gus@example.com','open','GUS_CRED',1,3)")
        self.conn.execute(
            "INSERT INTO mail_accounts (id, name, address, policy, cred_key, enabled, days) "
            "VALUES ('personal','Personal','me@example.com','filtered','PERSONAL_CRED',1,3)")
        self.conn.commit()
        self.machine = {"id": "m1", "name": "local", "target": "local", "home": ""}
        app = FastAPI()
        app.include_router(projfiles.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.conn.close()
        for d in self._tmpdirs:
            shutil.rmtree(d, ignore_errors=True)

    def _mktemp_path(self, name):
        d = tempfile.mkdtemp(prefix="projfiles-test-")
        self._tmpdirs.append(d)
        return os.path.join(d, name)

    def _repo_dir(self, git=True):
        d = tempfile.mkdtemp(prefix="projfiles-repo-")
        self._tmpdirs.append(d)
        if git:
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
        return d

    def _new_project(self, path, links=None, branch="main", kind="app", repo=""):
        pid = uuid.uuid4().hex
        now = time.time()
        self.conn.execute(
            "INSERT INTO projects (id, name, machine_id, path, kind, repo, branch, "
            "  links, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (pid, "Client", "m1", path, kind, repo, branch,
             json.dumps(links or []), now, now))
        self.conn.commit()
        return self._project(pid)

    def _project(self, pid):
        row = self.conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(row)

    def _read(self, path, name):
        with open(os.path.join(path, ".party", name), encoding="utf-8") as f:
            return f.read()

    def _sync(self, project, dry_run=False, path=None):
        return projfiles.sync_project(self.conn, project, self.machine,
                                      dry_run=dry_run, path=path)

    # 1. First sync writes all 7 files, seeds errors.
    def test_first_sync_writes_everything(self):
        path = self._repo_dir()
        links = [{"label": "Sentry", "url": "https://sentry.io/x"},
                 {"label": "Docs", "url": "https://example.com"}]
        project = self._new_project(path, links=links)
        report = self._sync(project)
        self.assertIsNone(report["skipped"])
        self.assertEqual(set(report["wrote"]), set(projfiles.ALL_NAMES) | {"CLAUDE.md"})
        self.assertEqual(self._read(path, ".gitignore"), projfiles.GITIGNORE_TEXT)
        data = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertEqual(data["links"], links)
        self.assertEqual(data["errors"], [links[0]])
        self.assertEqual(data["branch"], "main")

    # 2. Second sync with nothing changed writes nothing.
    def test_second_sync_is_a_noop(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        report = self._sync(project)
        self.assertEqual(report["wrote"], [])
        self.assertEqual(report["errors"], [])

    # 3. DB change with the file untouched -> file rewritten.
    def test_db_change_rewrites_file(self):
        path = self._repo_dir()
        project = self._new_project(path, branch="main")
        self._sync(project)
        self.conn.execute("UPDATE projects SET branch = 'mobile-stage' WHERE id = ?",
                          (project["id"],))
        self.conn.commit()
        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("project.yaml", report["wrote"])
        data = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertEqual(data["branch"], "mobile-stage")

    # 4. File edit -> DB updated; an arbitrary unknown extra survives later DB-only
    #    changes (this is the same three-way rule `deploy` used to exercise before it
    #    moved out to .party/DEPLOY.md).
    def test_file_edit_applies_and_preserves_extras(self):
        path = self._repo_dir()
        project = self._new_project(path, branch="main",
                                     links=[{"label": "Home", "url": "https://x.example"}])
        self._sync(project)
        # Edit the existing file textually (as a human would in an editor), rather than
        # round-tripping it through yaml.dump -- that would strip the header comment and
        # make this an edit no real hand-edit would ever produce.
        original = self._read(path, "project.yaml")
        edited = original.replace("branch: main", "branch: feature/x") + "custom: fastlane\n"
        self.assertNotEqual(original, edited)
        with open(os.path.join(path, ".party", "project.yaml"), "w", encoding="utf-8") as f:
            f.write(edited)
        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("project.yaml", report["applied"])
        project = self._project(project["id"])
        self.assertEqual(project["branch"], "feature/x")

        report2 = self._sync(project)
        self.assertNotIn("project.yaml", report2["wrote"])
        data2 = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertEqual(data2["custom"], "fastlane")

        self.conn.execute("UPDATE projects SET links = ? WHERE id = ?",
                          (json.dumps([{"label": "New", "url": "https://y.example"}]),
                           project["id"]))
        self.conn.commit()
        project = self._project(project["id"])
        report3 = self._sync(project)
        self.assertIn("project.yaml", report3["wrote"])
        data3 = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertEqual(data3["custom"], "fastlane")
        self.assertEqual(data3["links"], [{"label": "New", "url": "https://y.example"}])

    # 5. mail.yaml edit inserts a rule and backfills; removing it deletes the row.
    def test_mail_yaml_insert_backfills_and_delete_removes(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)

        iid = uuid.uuid4().hex
        now = time.time()
        self.conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (iid, "personal", "fp1", "karen@aftereverything.net", "Karen",
             "Hello", "body text", now, None, "open", 1, now, now))
        self.conn.commit()

        mail_yaml = ("rules:\n"
                    "- match: sender\n"
                    "  pattern: karen@aftereverything.net\n"
                    "  account: personal\n")
        with open(os.path.join(path, ".party", "mail.yaml"), "w", encoding="utf-8") as f:
            f.write(mail_yaml)
        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("mail.yaml", report["applied"])
        self.assertEqual(report["errors"], [])

        rules = self.conn.execute(
            "SELECT * FROM mail_rules WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["pattern"], "karen@aftereverything.net")

        item = self.conn.execute(
            "SELECT project_id FROM inbox_items WHERE id = ?", (iid,)).fetchone()
        self.assertEqual(item["project_id"], project["id"])

        with open(os.path.join(path, ".party", "mail.yaml"), "w", encoding="utf-8") as f:
            f.write("rules: []\n")
        project = self._project(project["id"])
        report2 = self._sync(project)
        self.assertIn("mail.yaml", report2["applied"])
        rules2 = self.conn.execute(
            "SELECT * FROM mail_rules WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rules2), 0)

    # 6. Invalid mail.yaml leaves the DB and file alone and records the error.
    def test_invalid_mail_yaml_is_rejected(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        bad = "rules:\n- match: regex\n  pattern: foo\n"
        with open(os.path.join(path, ".party", "mail.yaml"), "w", encoding="utf-8") as f:
            f.write(bad)
        project = self._project(project["id"])
        report = self._sync(project)
        self.assertEqual(self._read(path, "mail.yaml"), bad)
        self.assertNotIn("mail.yaml", report["wrote"])
        self.assertTrue(any("mail.yaml" in e for e in report["errors"]))
        rows = self.conn.execute(
            "SELECT * FROM mail_rules WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rows), 0)
        row = self.conn.execute(
            "SELECT error FROM project_files WHERE project_id = ? AND name = 'mail.yaml'",
            (project["id"],)).fetchone()
        self.assertTrue(row["error"])

    # 7. A folder need not be a git repo (every Party project has its .party/); a
    #    missing folder is skipped.
    def test_syncs_non_git_and_skips_missing_folders(self):
        not_git = self._repo_dir(git=False)
        project = self._new_project(not_git)
        report = self._sync(project)
        self.assertIsNone(report["skipped"])
        self.assertTrue(os.path.isfile(os.path.join(not_git, ".party", "project.yaml")))

        missing = os.path.join(tempfile.mkdtemp(prefix="projfiles-missing-"), "nope")
        self._tmpdirs.append(os.path.dirname(missing))
        project2 = self._new_project(missing)
        report2 = self._sync(project2)
        self.assertEqual(report2["skipped"], "no folder")

    # 8. Snapshots render open items and are stable on the next sync.
    def test_snapshots_render_and_are_stable(self):
        path = self._repo_dir()
        project = self._new_project(path)
        now = time.time()
        self.conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, ".party", "fp2", "alerts@x.com", "Alerts",
             "Build failed", "the build failed", now, project["id"], "open", 1, now, now))
        self.conn.commit()

        report = self._sync(project)
        self.assertIn("inbox.md", report["wrote"])
        self.assertNotIn("todos.md", report["wrote"])   # todos are files of their own now
        self.assertIn("Build failed", self._read(path, "inbox.md"))

        report2 = self._sync(project)
        self.assertNotIn("inbox.md", report2["wrote"])

    def test_dry_run_writes_nothing(self):
        path = self._repo_dir()
        project = self._new_project(path)
        report = self._sync(project, dry_run=True)
        self.assertIsNone(report["skipped"])
        self.assertFalse(os.path.isdir(os.path.join(path, ".party")))
        rows = self.conn.execute(
            "SELECT * FROM project_files WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rows), 0)

    # 10. Inbox subject/sender with embedded newlines renders on a single line.
    def test_inbox_newlines_collapsed(self):
        path = self._repo_dir()
        project = self._new_project(path)
        now = time.time()
        self.conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, ".party", "fp_newline", "alert@error.com", "Error\nAlert",
             "line one\n line two", "body text", now, project["id"], "open", 1, now, now))
        self.conn.commit()

        report = self._sync(project)
        self.assertIn("inbox.md", report["wrote"])
        inbox_content = self._read(path, "inbox.md")
        self.assertIn("line one line two", inbox_content)
        self.assertIn("Error Alert", inbox_content)
        # Verify it's a single line (the list item itself should not contain \n inside it)
        lines = inbox_content.split("\n")
        # Find the line with the subject
        subject_lines = [l for l in lines if "line one line two" in l]
        self.assertEqual(len(subject_lines), 1)
        self.assertNotIn("\n", subject_lines[0].strip())

    # 11. .party/GOAL.md, .party/PLAN.md, .party/NOTES.md are cached by sync but never written.
    def test_sync_caches_docs_but_never_writes_them(self):
        path = self._repo_dir()
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "GOAL.md"), "w", encoding="utf-8") as f:
            f.write("Ship the thing.\n")
        with open(os.path.join(path, ".party", "PLAN.md"), "w", encoding="utf-8") as f:
            f.write("Next: write tests.\n")
        # NOTES.md deliberately absent -- missing file must cache as "".
        project = self._new_project(path)

        report = self._sync(project)
        for name in projfiles.DOC_NAMES:
            self.assertNotIn(name, report["wrote"])

        rows = {r["name"]: r["text"] for r in self.conn.execute(
            "SELECT name, text FROM project_files WHERE project_id = ?",
            (project["id"],)).fetchall()}
        self.assertEqual(rows["GOAL.md"], "Ship the thing.\n")
        self.assertEqual(rows["PLAN.md"], "Next: write tests.\n")
        self.assertEqual(rows["NOTES.md"], "")

        # Untouched on disk.
        self.assertEqual(self._read(path, "GOAL.md"), "Ship the thing.\n")
        self.assertEqual(self._read(path, "PLAN.md"), "Next: write tests.\n")
        self.assertFalse(os.path.exists(os.path.join(path, ".party", "NOTES.md")))

    # 12. .gitignore never lists the docs -- they are committed, not generated snapshots.
    def test_gitignore_excludes_docs(self):
        for name in projfiles.DOC_NAMES:
            self.assertNotIn(name, projfiles.GITIGNORE_TEXT)

    # 13. GET docs/plan returns text, lines, cap, exists True.
    def test_get_doc_reads_live(self):
        path = self._repo_dir()
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "PLAN.md"), "w", encoding="utf-8") as f:
            f.write("Line one\nLine two\n")
        project = self._new_project(path)

        resp = self.client.get("/projects/%s/docs/plan" % project["id"])
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["doc"], "plan")
        self.assertEqual(data["file"], ".party/PLAN.md")
        self.assertEqual(data["text"], "Line one\nLine two")
        self.assertEqual(data["lines"], 2)
        self.assertEqual(data["cap"], 100)
        self.assertTrue(data["exists"])
        self.assertTrue(data["reachable"])

        # An unknown doc name 404s; a missing project 404s.
        self.assertEqual(self.client.get(
            "/projects/%s/docs/bogus" % project["id"]).status_code, 404)
        self.assertEqual(self.client.get(
            "/projects/does-not-exist/docs/plan").status_code, 404)

    # 14. PUT docs/plan writes .party/PLAN.md; PUT docs/notes -> 405; unreachable path -> 503.
    def test_put_doc(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.put("/projects/%s/docs/plan" % project["id"],
                               json={"text": "Do the thing next.  "})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["text"], "Do the thing next.\n")
        self.assertEqual(self._read(path, "PLAN.md"), "Do the thing next.\n")

        resp2 = self.client.put("/projects/%s/docs/notes" % project["id"],
                                json={"text": "nope"})
        self.assertEqual(resp2.status_code, 405)

        missing = os.path.join(tempfile.mkdtemp(prefix="projfiles-missing-"), "nope")
        self._tmpdirs.append(os.path.dirname(missing))
        project2 = self._new_project(missing)
        resp3 = self.client.put("/projects/%s/docs/plan" % project2["id"],
                                json={"text": "hello"})
        self.assertEqual(resp3.status_code, 503)

    # 15. migrate moves a committed root PLAN.md (via git mv) and an untracked root
    #     NOTES.md, and reports a conflict for GOAL.md when .party/GOAL.md already exists.
    def test_migrate_moves_and_reports_conflicts(self):
        path = self._repo_dir()
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "GOAL.md"), "w", encoding="utf-8") as f:
            f.write("existing gus goal\n")
        with open(os.path.join(path, "GOAL.md"), "w", encoding="utf-8") as f:
            f.write("root goal\n")
        with open(os.path.join(path, "PLAN.md"), "w", encoding="utf-8") as f:
            f.write("root plan\n")
        subprocess.run(["git", "add", "PLAN.md"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add plan"], cwd=path, check=True)
        with open(os.path.join(path, "NOTES.md"), "w", encoding="utf-8") as f:
            f.write("root notes\n")

        result = projfiles.migrate_project(self.machine, path)
        self.assertIsNone(result["skipped"])
        self.assertEqual(set(result["moved"]), {"PLAN.md", "NOTES.md"})
        self.assertEqual(result["conflict"], ["GOAL.md"])

        status = subprocess.run(["git", "status", "--porcelain"], cwd=path,
                                capture_output=True, text=True, check=True).stdout
        self.assertIn("PLAN.md -> .party/PLAN.md", status)
        self.assertTrue(os.path.exists(os.path.join(path, ".party", "NOTES.md")))
        self.assertFalse(os.path.exists(os.path.join(path, "NOTES.md")))
        # Conflict: both copies of GOAL.md are left exactly where they were.
        self.assertEqual(self._read(path, "GOAL.md"), "existing gus goal\n")
        with open(os.path.join(path, "GOAL.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "root goal\n")

    def test_migrate_dry_run_changes_nothing(self):
        path = self._repo_dir()
        with open(os.path.join(path, "PLAN.md"), "w", encoding="utf-8") as f:
            f.write("root plan\n")
        subprocess.run(["git", "add", "PLAN.md"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add plan"], cwd=path, check=True)

        result = projfiles.migrate_project(self.machine, path, dry_run=True)
        self.assertEqual(result["moved"], ["PLAN.md"])
        self.assertTrue(os.path.exists(os.path.join(path, "PLAN.md")))
        self.assertFalse(os.path.exists(os.path.join(path, ".party")))

    # 17. GET docs/loop with no LOOP.md yet -> exists False, non-empty template.
    def test_get_doc_loop_template(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.get("/projects/%s/docs/loop" % project["id"])
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["doc"], "loop")
        self.assertEqual(data["file"], ".party/LOOP.md")
        self.assertFalse(data["exists"])
        self.assertEqual(data["cap"], 150)
        self.assertTrue(data["template"])
        self.assertIn("## Priorities", data["template"])

        # Once the file exists, the template is no longer sent.
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "LOOP.md"), "w", encoding="utf-8") as f:
            f.write("# How to work this project\n\nBuild with make.\n")
        resp2 = self.client.get("/projects/%s/docs/loop" % project["id"])
        data2 = resp2.json()
        self.assertTrue(data2["exists"])
        self.assertEqual(data2["template"], "")

    # 18. PUT docs/loop writes .party/LOOP.md.
    def test_put_doc_loop(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.put("/projects/%s/docs/loop" % project["id"],
                               json={"text": "## Priorities\nShip fast.  "})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["text"], "## Priorities\nShip fast.\n")
        self.assertEqual(self._read(path, "LOOP.md"), "## Priorities\nShip fast.\n")

    # 18b. GET/PUT docs/project -- same shape as docs/loop, cap 400, editable.
    def test_get_and_put_doc_project(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.get("/projects/%s/docs/project" % project["id"])
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["doc"], "project")
        self.assertEqual(data["file"], ".party/PROJECT.md")
        self.assertFalse(data["exists"])
        self.assertEqual(data["cap"], 400)
        self.assertTrue(data["template"])
        self.assertIn("## Stack", data["template"])
        self.assertIn("## Relevant tech docs", data["template"])

        put_resp = self.client.put(
            "/projects/%s/docs/project" % project["id"],
            json={"text": "## Stack\nPython + FastAPI."})
        self.assertEqual(put_resp.status_code, 200)
        self.assertEqual(self._read(path, "PROJECT.md"), "## Stack\nPython + FastAPI.\n")

        resp2 = self.client.get("/projects/%s/docs/project" % project["id"])
        data2 = resp2.json()
        self.assertTrue(data2["exists"])
        self.assertEqual(data2["template"], "")

    # 19. loop_block: unreachable -> "", missing -> the "no LOOP.md" line, present ->
    #     block with the text and "end LOOP.md", plus the over-cap note past 150 lines.
    def test_loop_block(self):
        path = self._repo_dir()
        project = self._new_project(path)  # noqa: F841 -- keeps setup symmetric

        unreachable = os.path.join(tempfile.mkdtemp(prefix="projfiles-missing-"), "nope")
        self._tmpdirs.append(os.path.dirname(unreachable))
        self.assertEqual(projfiles.loop_block(self.machine, unreachable), "")

        missing = projfiles.loop_block(self.machine, path)
        self.assertEqual(missing, "No .party/LOOP.md yet. If you learn how this project "
                          "should be worked -- how to build and verify, what to "
                          "prioritise, what not to touch -- create it (under 150 lines).")

        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "LOOP.md"), "w", encoding="utf-8") as f:
            f.write("## Priorities\nShip fast.\n")
        block = projfiles.loop_block(self.machine, path)
        self.assertIn("Ship fast.", block)
        self.assertIn("end LOOP.md", block)
        self.assertNotIn("over the cap", block)

        with open(os.path.join(path, ".party", "LOOP.md"), "w", encoding="utf-8") as f:
            f.write("\n".join("line %d" % i for i in range(151)) + "\n")
        over_block = projfiles.loop_block(self.machine, path)
        self.assertIn("151 lines -- over the cap; tighten it.", over_block)

        # loaded=True (CLAUDE.md imports it): the rules stay, the text is not repeated.
        named = projfiles.loop_block(self.machine, path, loaded=True)
        self.assertNotIn("line 7", named)
        self.assertIn("Already loaded into this session", named)
        self.assertIn("151 lines -- over the cap; tighten it.", named)

    # 19b. claude_imports: only `@.party/<DOC>.md` lines of the ROOT CLAUDE.md count; no
    #      file, no imports or an unreachable folder is the empty set (inline in full).
    def test_claude_imports(self):
        path = self._repo_dir()
        self.assertEqual(projfiles.claude_imports(self.machine, path), set())
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("@~/projects/loopland/FRAMEWORK.md\n@.party/GOAL.md\n@.party/LOOP.md\n"
                    "see `@.party/PLAN.md` for more\n")
        self.assertEqual(projfiles.claude_imports(self.machine, path),
                         {"GOAL.md", "LOOP.md"})
        self.assertEqual(
            projfiles.claude_imports(self.machine, os.path.join(path, "nope")), set())
        self.assertIn("already loaded", goals.prompt_block("Ship it.", True, loaded=True))
        self.assertNotIn("Ship it.", goals.prompt_block("Ship it.", True, loaded=True))
        self.assertIn("Ship it.", goals.prompt_block("Ship it.", True))

    # 20. seed_loop: writes LOOP.md and clears the prompt for a one-loop project; skips a
    #     two-loop project, a project whose LOOP.md exists, and a blank-prompt project;
    #     dry-run changes nothing.
    def test_seed_loop(self):
        def _rename(project, name):
            self.conn.execute(
                "UPDATE projects SET name = ? WHERE id = ?", (name, project["id"]))
            self.conn.commit()
            return self._project(project["id"])

        one = _rename(self._new_project(self._repo_dir()), "seed-one")
        self.conn.execute(
            "INSERT INTO loops (id, project_id, name, prompt) VALUES (?,?,?,?)",
            ("loop-one", one["id"], "Loop", "Build with make. Never touch prod."))

        two = _rename(self._new_project(self._repo_dir()), "seed-two")
        self.conn.execute(
            "INSERT INTO loops (id, project_id, name, prompt) VALUES (?,?,?,?)",
            ("loop-two-a", two["id"], "Loop A", "focus a"))
        self.conn.execute(
            "INSERT INTO loops (id, project_id, name, prompt) VALUES (?,?,?,?)",
            ("loop-two-b", two["id"], "Loop B", "focus b"))

        blank = _rename(self._new_project(self._repo_dir()), "seed-blank")
        self.conn.execute(
            "INSERT INTO loops (id, project_id, name, prompt) VALUES (?,?,?,?)",
            ("loop-blank", blank["id"], "Loop", ""))

        has_loop_md = _rename(self._new_project(self._repo_dir()), "seed-has-md")
        os.makedirs(os.path.join(has_loop_md["path"], ".party"), exist_ok=True)
        with open(os.path.join(has_loop_md["path"], ".party", "LOOP.md"), "w",
                  encoding="utf-8") as f:
            f.write("already have one\n")
        self.conn.execute(
            "INSERT INTO loops (id, project_id, name, prompt) VALUES (?,?,?,?)",
            ("loop-has-md", has_loop_md["id"], "Loop", "focus text"))
        self.conn.commit()

        lines = projfiles.seed_loop(self.conn, dry_run=True)
        self.assertTrue(any("would write" in l for l in lines))
        self.assertFalse(os.path.exists(os.path.join(one["path"], ".party", "LOOP.md")))
        row = self.conn.execute(
            "SELECT prompt FROM loops WHERE id = ?", ("loop-one",)).fetchone()
        self.assertEqual(row["prompt"], "Build with make. Never touch prod.")

        lines = projfiles.seed_loop(self.conn)
        by_name = {}
        for l in lines:
            n, _, rest = l.partition(":")
            by_name[n] = rest.strip()

        self.assertIn("wrote .party/LOOP.md", by_name[one["name"]])
        self.assertEqual(
            self._read(one["path"], "LOOP.md"),
            "# How to work this project\n\nBuild with make. Never touch prod.\n")
        row = self.conn.execute(
            "SELECT prompt FROM loops WHERE id = ?", ("loop-one",)).fetchone()
        self.assertEqual(row["prompt"], "")

        self.assertIn("skipped", by_name[two["name"]])
        self.assertIn("2 loops", by_name[two["name"]])
        self.assertIn("skipped", by_name[blank["name"]])
        self.assertIn("blank prompt", by_name[blank["name"]])
        self.assertIn("skipped", by_name[has_loop_md["name"]])
        self.assertIn("already exists", by_name[has_loop_md["name"]])

    # 21. LOOP_TEMPLATE no longer has its own Shipping section -- that moved to
    #     .party/DEPLOY.md.
    def test_loop_template_has_no_shipping_section(self):
        self.assertNotIn("## Shipping", projfiles.LOOP_TEMPLATE)
        self.assertIn(".party/DEPLOY.md", projfiles.LOOP_TEMPLATE)

    # 22. GET docs/deploy with no file -> exists False, template starts with the marker
    #     and is not "filled"; once real content exists, template disappears and filled
    #     is True; saving the unfilled template verbatim is still not "filled".
    def test_get_doc_deploy_template(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.get("/projects/%s/docs/deploy" % project["id"])
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["doc"], "deploy")
        self.assertEqual(data["file"], ".party/DEPLOY.md")
        self.assertFalse(data["exists"])
        self.assertEqual(data["cap"], 200)
        self.assertTrue(data["template"])
        self.assertTrue(data["template"].startswith(projfiles.TEMPLATE_MARKER))
        self.assertFalse(data["filled"])

        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "DEPLOY.md"), "w", encoding="utf-8") as f:
            f.write("# Deploy\n\nmerge to main deploys to AWS\n")
        resp2 = self.client.get("/projects/%s/docs/deploy" % project["id"])
        data2 = resp2.json()
        self.assertTrue(data2["exists"])
        self.assertEqual(data2["template"], "")
        self.assertTrue(data2["filled"])

    # 23. PUT docs/deploy writes .party/DEPLOY.md and is "filled"; saving the template
    #     text verbatim (an editor opened, untouched, saved) is not.
    def test_put_doc_deploy(self):
        path = self._repo_dir()
        project = self._new_project(path)

        resp = self.client.put("/projects/%s/docs/deploy" % project["id"],
                               json={"text": "## Release\nmerge to main.  "})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["text"], "## Release\nmerge to main.\n")
        self.assertEqual(self._read(path, "DEPLOY.md"), "## Release\nmerge to main.\n")
        self.assertTrue(data["filled"])

        path2 = self._repo_dir()
        project2 = self._new_project(path2)
        resp2 = self.client.put("/projects/%s/docs/deploy" % project2["id"],
                                json={"text": projfiles.DEPLOY_TEMPLATE})
        data2 = resp2.json()
        self.assertTrue(data2["exists"])
        self.assertFalse(data2["filled"])

    # 24. project.yaml: a fresh render has no `deploy` key. A file written by the OLD
    #     code (which always emitted `deploy: ''`) is unchanged-since-last-sync, so the
    #     DB wins and it is rewritten once without the key; the next sync writes nothing.
    #     A non-empty `deploy` value is kept as an ordinary extra and round-trips.
    def test_project_yaml_deploy_key_dropped_when_empty(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        data = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertNotIn("deploy", data)

        old_render = self._read(path, "project.yaml").replace(
            "errors: []\n", "errors: []\ndeploy: ''\n")
        self.assertIn("deploy: ''", old_render)
        with open(os.path.join(path, ".party", "project.yaml"), "w", encoding="utf-8") as f:
            f.write(old_render)
        self.conn.execute(
            "UPDATE project_files SET text = ? WHERE project_id = ? AND name = 'project.yaml'",
            (old_render, project["id"]))
        self.conn.commit()

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("project.yaml", report["wrote"])
        data2 = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertNotIn("deploy", data2)

        project = self._project(project["id"])
        report2 = self._sync(project)
        self.assertNotIn("project.yaml", report2["wrote"])

        with open(os.path.join(path, ".party", "project.yaml"), "a", encoding="utf-8") as f:
            f.write("deploy: fastlane\n")
        project = self._project(project["id"])
        self._sync(project)
        data3 = yaml.safe_load(self._read(path, "project.yaml"))
        self.assertEqual(data3["deploy"], "fastlane")

        project = self._project(project["id"])
        report4 = self._sync(project)
        self.assertNotIn("project.yaml", report4["wrote"])

    # 25. seed_deploy: a repo whose committed CLAUDE.md has a Shipping section ->
    #     DEPLOY.md gets its body and CLAUDE.md gets the pointer, with the rest of the
    #     file intact; the same but with an uncommitted CLAUDE.md edit -> DEPLOY.md is
    #     still written but CLAUDE.md is left alone; no Shipping-family heading ->
    #     template; DEPLOY.md already there -> untouched; a non-git folder -> skipped;
    #     dry-run -> nothing written.
    def test_seed_deploy(self):
        def _rename(project, name):
            self.conn.execute(
                "UPDATE projects SET name = ? WHERE id = ?", (name, project["id"]))
            self.conn.commit()
            return self._project(project["id"])

        claude_text = ("# CLAUDE.md\n\n"
                       "## Shipping\n\nnpm run deploy\n\n"
                       "## Other\nx\n")

        with_shipping = _rename(self._new_project(self._repo_dir()), "seed-shipping")
        with open(os.path.join(with_shipping["path"], "CLAUDE.md"), "w",
                  encoding="utf-8") as f:
            f.write(claude_text)
        subprocess.run(["git", "add", "CLAUDE.md"], cwd=with_shipping["path"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add claude"],
                       cwd=with_shipping["path"], check=True)

        dirty = _rename(self._new_project(self._repo_dir()), "seed-dirty")
        with open(os.path.join(dirty["path"], "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(claude_text)
        subprocess.run(["git", "add", "CLAUDE.md"], cwd=dirty["path"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add claude"], cwd=dirty["path"],
                       check=True)
        with open(os.path.join(dirty["path"], "CLAUDE.md"), "a", encoding="utf-8") as f:
            f.write("\nuncommitted edit\n")

        no_heading = _rename(self._new_project(self._repo_dir()), "seed-no-heading")
        with open(os.path.join(no_heading["path"], "CLAUDE.md"), "w",
                  encoding="utf-8") as f:
            f.write("# CLAUDE.md\n\n## Setup\nnothing shipping-shaped here\n")

        has_deploy = _rename(self._new_project(self._repo_dir()), "seed-has-deploy")
        os.makedirs(os.path.join(has_deploy["path"], ".party"), exist_ok=True)
        with open(os.path.join(has_deploy["path"], ".party", "DEPLOY.md"), "w",
                  encoding="utf-8") as f:
            f.write("already have one\n")

        non_git = _rename(self._new_project(self._repo_dir(git=False)), "seed-non-git")

        def _by_name(lines):
            out = {}
            for l in lines:
                n, _, rest = l.partition(":")
                out[n] = rest.strip()
            return out

        dry_lines = _by_name(projfiles.seed_deploy(self.conn, dry_run=True))
        self.assertEqual(dry_lines[with_shipping["name"]], "seeded from CLAUDE.md")
        self.assertFalse(os.path.exists(
            os.path.join(with_shipping["path"], ".party", "DEPLOY.md")))
        self.assertEqual(dry_lines[no_heading["name"]], "template")
        self.assertFalse(os.path.exists(
            os.path.join(no_heading["path"], ".party", "DEPLOY.md")))

        by_name = _by_name(projfiles.seed_deploy(self.conn))

        self.assertEqual(by_name[with_shipping["name"]], "seeded from CLAUDE.md")
        self.assertIn("npm run deploy", self._read(with_shipping["path"], "DEPLOY.md"))
        with open(os.path.join(with_shipping["path"], "CLAUDE.md"),
                  encoding="utf-8") as f:
            new_claude = f.read()
        self.assertIn(
            "How this project ships lives in [.party/DEPLOY.md](.party/DEPLOY.md).",
            new_claude)
        self.assertIn("## Other\nx", new_claude)
        self.assertNotIn("npm run deploy", new_claude)

        self.assertIn("dirty", by_name[dirty["name"]])
        self.assertIn("npm run deploy", self._read(dirty["path"], "DEPLOY.md"))
        with open(os.path.join(dirty["path"], "CLAUDE.md"), encoding="utf-8") as f:
            dirty_claude = f.read()
        self.assertIn("uncommitted edit", dirty_claude)
        self.assertIn("npm run deploy", dirty_claude)  # left alone, pointer not added

        self.assertEqual(by_name[no_heading["name"]], "template")
        self.assertEqual(self._read(no_heading["path"], "DEPLOY.md"),
                         projfiles.DEPLOY_TEMPLATE)

        self.assertEqual(by_name[has_deploy["name"]], "DEPLOY.md exists")
        self.assertEqual(self._read(has_deploy["path"], "DEPLOY.md"), "already have one\n")

        self.assertEqual(by_name[non_git["name"]], "template")   # a folder need not be a repo

    # 25b. seed_deploy: a repo with a tracked docs/shipping.md and a template
    #      .party/DEPLOY.md -- the doc wins over both the template and CLAUDE.md-section
    #      seeding, moves via `git mv` (so `git status` shows the rename), and a
    #      docs/shipping.md reference in a clean CLAUDE.md is rewritten to point at
    #      .party/DEPLOY.md. A non-template DEPLOY.md is never touched, docs/shipping.md
    #      or not.
    def test_seed_deploy_moves_tracked_shipping_doc(self):
        def _rename(project, name):
            self.conn.execute(
                "UPDATE projects SET name = ? WHERE id = ?", (name, project["id"]))
            self.conn.commit()
            return self._project(project["id"])

        has_doc = _rename(self._new_project(self._repo_dir()), "seed-has-doc")
        os.makedirs(os.path.join(has_doc["path"], "docs"), exist_ok=True)
        with open(os.path.join(has_doc["path"], "docs", "shipping.md"),
                  "w", encoding="utf-8") as f:
            f.write("# Shipping\n\nRun `fastlane release` from CI.\n")
        with open(os.path.join(has_doc["path"], "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("# CLAUDE.md\n\nSee docs/shipping.md for how this ships.\n")
        subprocess.run(["git", "add", "docs/shipping.md", "CLAUDE.md"],
                       cwd=has_doc["path"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add shipping doc"],
                       cwd=has_doc["path"], check=True)
        os.makedirs(os.path.join(has_doc["path"], ".party"), exist_ok=True)
        with open(os.path.join(has_doc["path"], ".party", "DEPLOY.md"),
                  "w", encoding="utf-8") as f:
            f.write(projfiles.DEPLOY_TEMPLATE)

        real_doc = _rename(self._new_project(self._repo_dir()), "seed-real-deploy")
        os.makedirs(os.path.join(real_doc["path"], "docs"), exist_ok=True)
        with open(os.path.join(real_doc["path"], "docs", "shipping.md"),
                  "w", encoding="utf-8") as f:
            f.write("# Shipping\n\nRun `fastlane release` from CI.\n")
        subprocess.run(["git", "add", "docs/shipping.md"], cwd=real_doc["path"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add shipping doc"],
                       cwd=real_doc["path"], check=True)
        os.makedirs(os.path.join(real_doc["path"], ".party"), exist_ok=True)
        with open(os.path.join(real_doc["path"], ".party", "DEPLOY.md"),
                  "w", encoding="utf-8") as f:
            f.write("# Deploy\n\nAlready a real doc, not a template.\n")

        def _by_name(lines):
            out = {}
            for l in lines:
                n, _, rest = l.partition(":")
                out[n] = rest.strip()
            return out

        by_name = _by_name(projfiles.seed_deploy(self.conn))

        self.assertEqual(by_name[has_doc["name"]], "moved docs/shipping.md -> .party/DEPLOY.md")
        self.assertIn("fastlane release", self._read(has_doc["path"], "DEPLOY.md"))
        self.assertFalse(os.path.exists(os.path.join(has_doc["path"], "docs", "shipping.md")))
        status = subprocess.run(["git", "status", "--porcelain"], cwd=has_doc["path"],
                                capture_output=True, text=True, check=True).stdout
        self.assertIn("docs/shipping.md -> .party/DEPLOY.md", status)
        rename_line = next(l for l in status.splitlines() if "shipping.md" in l)
        self.assertTrue(rename_line.startswith("R"))
        with open(os.path.join(has_doc["path"], "CLAUDE.md"), encoding="utf-8") as f:
            claude_after = f.read()
        self.assertIn(".party/DEPLOY.md", claude_after)
        self.assertNotIn("docs/shipping.md", claude_after)

        self.assertEqual(by_name[real_doc["name"]], "DEPLOY.md exists")
        self.assertEqual(
            self._read(real_doc["path"], "DEPLOY.md"),
            "# Deploy\n\nAlready a real doc, not a template.\n")
        self.assertTrue(os.path.exists(os.path.join(real_doc["path"], "docs", "shipping.md")))

    # 26. Ticking [x] in inbox.md is picked up on the next sync -- moves the item to
    #     "Recently closed" and the file's [x] survives (the merge and the render agree).
    def test_sync_applies_inbox_tick_from_file(self):
        path = self._repo_dir()
        project = self._new_project(path)
        now = time.time()
        iid = uuid.uuid4().hex
        self.conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (iid, ".party", "fp-x", "a@x.com", "A", "Needs a look", "body", now,
             project["id"], "open", 1, now, now))
        self.conn.commit()
        self._sync(project)  # first sync: writes inbox.md, records it as L

        inbox_path = os.path.join(path, ".party", "inbox.md")
        with open(inbox_path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("- [ ] **Needs a look**", text)
        ticked = text.replace("- [ ] **Needs a look**", "- [x] **Needs a look**")
        with open(inbox_path, "w", encoding="utf-8") as f:
            f.write(ticked)

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("inbox.md: 1 closed", report["applied"])
        row = self.conn.execute("SELECT state FROM inbox_items WHERE id = ?",
                                (iid,)).fetchone()
        self.assertEqual(row["state"], "done")
        rendered = self._read(path, "inbox.md")
        closed_section = rendered.split("## Recently closed")[1]
        self.assertIn("Needs a look", closed_section)
        open_section = rendered.split("## Open")[1].split("## Recently closed")[0]
        self.assertNotIn("Needs a look", open_section)

    def test_sync_imports_hand_session_update(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)

        updates_path = os.path.join(path, ".party", "updates.md")
        with open(updates_path, encoding="utf-8") as f:
            text = f.read()
        added = text.replace(
            "_none_",
            "## 2026-09-27 — hand session\nFixed the flaky test. Commit abc123.")
        self.assertNotEqual(text, added)
        with open(updates_path, "w", encoding="utf-8") as f:
            f.write(added)

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("updates.md: 1 imported", report["applied"])
        rows = self.conn.execute(
            "SELECT * FROM updates WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["model"], "hand")
        rendered = self._read(path, "updates.md")
        self.assertIn("<!-- id: %s -->" % rows[0]["id"], rendered)

        project = self._project(project["id"])
        report2 = self._sync(project)
        self.assertNotIn("updates.md", report2["wrote"])
        rows2 = self.conn.execute(
            "SELECT * FROM updates WHERE project_id = ?", (project["id"],)).fetchall()
        self.assertEqual(len(rows2), 1)

    # 28b. A run of one loop's short check-ins is ONE entry in updates.md: the newest in
    #      full, the earlier ones folded under it, and only those that said something
    #      different listed. The long update before them keeps its place, and a second
    #      sync imports nothing from the folded lines.
    def test_updates_md_folds_short_checkins(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        texts = [("local", "Fixed the purchase blocker and shipped it.")]
        texts += [("short reply", "Quiet — same state (flat since 0%d:00)." % i)
                  for i in range(1, 6)]
        texts += [("short reply", "**1.0.187 approved and live**.")]
        texts += [("short reply", "Quiet — same state (flat since %d:00)." % i)
                  for i in range(10, 30)]
        for i, (model, text) in enumerate(texts):
            self.conn.execute(
                "INSERT INTO updates (id, project_id, loop_id, chat_id, text, model, "
                "  created_at) VALUES (?,?,?,?,?,?,?)",
                ("u%02d" % i, project["id"], "loopA", "c1", text, model, 1000.0 + i))
        self.conn.commit()

        project = self._project(project["id"])
        self._sync(project)
        rendered = self._read(path, "updates.md")
        self.assertEqual(rendered.count("\n## "), 2)
        self.assertIn("<!-- id: u26 -->", rendered)
        self.assertIn("25 earlier short check-ins", rendered)
        self.assertIn("**1.0.187 approved and live**.", rendered)
        self.assertEqual(rendered.count("\n- "), 1)
        self.assertIn("Fixed the purchase blocker", rendered)

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertNotIn("updates.md: 1 imported", report["applied"])
        n = self.conn.execute("SELECT COUNT(*) FROM updates").fetchone()[0]
        self.assertEqual(n, len(texts))

    # 29. sync_project(path=...) reads and writes that directory, not project["path"].
    def test_sync_project_path_override(self):
        real_path = self._repo_dir()
        other_path = self._repo_dir()
        project = self._new_project(real_path)
        report = self._sync(project, path=other_path)
        self.assertIsNone(report["skipped"])
        self.assertTrue(os.path.exists(os.path.join(other_path, ".party", "README.md")))
        self.assertFalse(os.path.exists(os.path.join(real_path, ".party")))

    # 30. dry_run applies none of the item-level merges either -- a ticked box in the
    #     file during a dry run leaves the DB untouched.
    def test_dry_run_applies_no_merges(self):
        path = self._repo_dir()
        project = self._new_project(path)
        now = time.time()
        iid = uuid.uuid4().hex
        self.conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (iid, ".party", "fp-dry", "a@x.com", "A", "Dry run item", "body", now,
             project["id"], "open", 1, now, now))
        self.conn.commit()
        self._sync(project)

        inbox_path = os.path.join(path, ".party", "inbox.md")
        with open(inbox_path, encoding="utf-8") as f:
            text = f.read()
        ticked = text.replace("- [ ] **Dry run item**", "- [x] **Dry run item**")
        with open(inbox_path, "w", encoding="utf-8") as f:
            f.write(ticked)

        project = self._project(project["id"])
        report = self._sync(project, dry_run=True)
        self.assertEqual(report["applied"], [])
        row = self.conn.execute("SELECT state FROM inbox_items WHERE id = ?",
                                (iid,)).fetchone()
        self.assertEqual(row["state"], "open")

    # 31. sync_project_async: two calls within the debounce window run the sync once.
    def test_sync_project_async_debounce(self):
        path = self._repo_dir()
        project = self._new_project(path)
        calls = []
        real_sync = projfiles.sync_project

        def _counting_sync(conn, proj, machine, dry_run=False, path=None):
            calls.append(1)
            return real_sync(conn, proj, machine, dry_run=dry_run, path=path)

        projfiles.sync_project = _counting_sync
        try:
            projfiles._last_async_sync.clear()
            projfiles.sync_project_async(project["id"])
            projfiles.sync_project_async(project["id"])
            for _ in range(50):
                if calls:
                    break
                time.sleep(0.05)
        finally:
            projfiles.sync_project = real_sync
        self.assertEqual(len(calls), 1)

    # 32. sync_project on a CLAUDE.md with an uncommitted edit -> the Party block is
    #     inserted and the edit survives; a second sync (nothing changed) writes nothing.
    def test_sync_inserts_claude_block_preserving_uncommitted_edit(self):
        path = self._repo_dir()
        with open(os.path.join(path, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("# CLAUDE.md\n\nMy own uncommitted notes.\n")
        project = self._new_project(path)

        report = self._sync(project)
        self.assertIn("CLAUDE.md", report["wrote"])
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(claudemd.CLAUDE_BEGIN, text)
        self.assertIn(claudemd.CLAUDE_END, text)
        self.assertIn("My own uncommitted notes.", text)

        project = self._project(project["id"])
        report2 = self._sync(project)
        self.assertNotIn("CLAUDE.md", report2["wrote"])

    # 33. Writing .party/LOOP.md and syncing again adds @.party/LOOP.md to the block.
    def test_sync_claude_block_gains_loop_import_once_loop_exists(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            before = f.read()
        self.assertNotIn("@.party/LOOP.md", before)

        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "LOOP.md"), "w", encoding="utf-8") as f:
            f.write("## Priorities\nShip fast.\n")

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("CLAUDE.md", report["wrote"])
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            after = f.read()
        self.assertIn("@.party/LOOP.md", after)

    # 33b. Writing .party/PROJECT.md and syncing again adds @.party/PROJECT.md to the block.
    def test_sync_claude_block_gains_project_import_once_project_md_exists(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self._sync(project)
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            before = f.read()
        self.assertNotIn("@.party/PROJECT.md", before)

        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "PROJECT.md"), "w", encoding="utf-8") as f:
            f.write("## Stack\nPython.\n")

        project = self._project(project["id"])
        report = self._sync(project)
        self.assertIn("CLAUDE.md", report["wrote"])
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            after = f.read()
        self.assertIn("@.party/PROJECT.md", after)

    # 34. path= override writes the OTHER directory's CLAUDE.md, not project["path"]'s.
    def test_sync_claude_block_path_override(self):
        real_path = self._repo_dir()
        other_path = self._repo_dir()
        project = self._new_project(real_path)
        report = self._sync(project, path=other_path)
        self.assertIn("CLAUDE.md", report["wrote"])
        self.assertTrue(os.path.exists(os.path.join(other_path, "CLAUDE.md")))
        self.assertFalse(os.path.exists(os.path.join(real_path, "CLAUDE.md")))

    # 35. dry-run writes nothing, including CLAUDE.md.
    def test_sync_claude_block_dry_run_writes_nothing(self):
        path = self._repo_dir()
        project = self._new_project(path)
        report = self._sync(project, dry_run=True)
        self.assertIn("CLAUDE.md", report["wrote"])  # reported, but nothing touched
        self.assertFalse(os.path.exists(os.path.join(path, "CLAUDE.md")))

    # 36. A repo with no CLAUDE.md at all gets one -- just the block, no title.
    def test_sync_creates_claude_md_when_missing(self):
        path = self._repo_dir()
        project = self._new_project(path)
        report = self._sync(project)
        self.assertIn("CLAUDE.md", report["wrote"])
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith(claudemd.CLAUDE_BEGIN))
        self.assertIn(claudemd.CLAUDE_BEGIN, text)
        # No project_files row is kept for it -- the block is fully derived.
        row = self.conn.execute(
            "SELECT 1 FROM project_files WHERE project_id = ? AND name = 'CLAUDE.md'",
            (project["id"],)).fetchone()
        self.assertIsNone(row)

    # 16. goals.write_goal creates tmp/gus/GOAL.md; read_goal reads it back.
    def test_goal_lives_under_gus(self):
        path = self._repo_dir(git=False)
        machine = {"target": "local", "name": "local"}
        goals.write_goal(machine, path, "hello")
        self.assertTrue(os.path.exists(os.path.join(path, ".party", "GOAL.md")))
        with open(os.path.join(path, ".party", "GOAL.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "hello\n")
        self.assertEqual(goals.read_goal(machine, path), "hello")

    def _set_goal(self, project, goal):
        self.conn.execute("UPDATE projects SET goal = ? WHERE id = ?",
                          (goal, project["id"]))
        self.conn.commit()
        return self._project(project["id"])

    # 37. A project with a goal in the column and no .party/GOAL.md gets the file seeded
    #     by sync_project itself, reports it in "wrote", and the SAME sync's CLAUDE.md
    #     block already imports it.
    def test_sync_seeds_goal_md_from_column(self):
        path = self._repo_dir()
        project = self._new_project(path)
        project = self._set_goal(project, "Ship the thing.")

        report = self._sync(project)

        self.assertIn("GOAL.md", report["wrote"])
        self.assertEqual(self._read(path, "GOAL.md"), "Ship the thing.\n")
        with open(os.path.join(path, "CLAUDE.md"), encoding="utf-8") as f:
            claude_md = f.read()
        self.assertIn("@.party/GOAL.md", claude_md)

    # 38. A second sync, once the file exists, writes nothing more.
    def test_sync_seeds_goal_md_only_once(self):
        path = self._repo_dir()
        project = self._new_project(path)
        project = self._set_goal(project, "Ship the thing.")
        self._sync(project)

        report = self._sync(project)

        self.assertNotIn("GOAL.md", report["wrote"])
        self.assertEqual(self._read(path, "GOAL.md"), "Ship the thing.\n")

    # 39. An existing .party/GOAL.md that disagrees with the column wins: the column is
    #     updated to match the file, and the file itself is left untouched.
    def test_sync_existing_goal_md_wins_over_column(self):
        path = self._repo_dir()
        project = self._new_project(path)
        project = self._set_goal(project, "stale column goal")
        os.makedirs(os.path.join(path, ".party"), exist_ok=True)
        with open(os.path.join(path, ".party", "GOAL.md"), "w", encoding="utf-8") as f:
            f.write("the real goal\n")

        report = self._sync(project)

        self.assertNotIn("GOAL.md", report["wrote"])
        self.assertEqual(self._read(path, "GOAL.md"), "the real goal\n")
        row = self.conn.execute("SELECT goal FROM projects WHERE id = ?",
                                (project["id"],)).fetchone()
        self.assertEqual(row["goal"], "the real goal")

    # 40. dry_run never writes GOAL.md, even when the column has a goal to seed.
    def test_sync_dry_run_does_not_write_goal_md(self):
        path = self._repo_dir()
        project = self._new_project(path)
        project = self._set_goal(project, "Ship the thing.")

        report = self._sync(project, dry_run=True)

        self.assertNotIn("GOAL.md", report["wrote"])
        self.assertFalse(os.path.exists(os.path.join(path, ".party", "GOAL.md")))

    # 41. A blank goal in the column, with no file on disk, creates nothing.
    def test_sync_blank_goal_creates_nothing(self):
        path = self._repo_dir()
        project = self._new_project(path)
        self.assertEqual(project["goal"], "")

        report = self._sync(project)

        self.assertNotIn("GOAL.md", report["wrote"])
        self.assertFalse(os.path.exists(os.path.join(path, ".party", "GOAL.md")))

    # 42. A folder that holds other projects (once ~/projects itself) is not one project:
    #     it gets no .party/ and no GOAL.md of its own.
    def test_a_folder_holding_other_projects_is_skipped(self):
        path = self._repo_dir(git=False)
        os.makedirs(os.path.join(path, "inner"))
        self._new_project(os.path.join(path, "inner"))
        project = self._set_goal(self._new_project(path), "Ship the thing.")
        report = self._sync(project)
        self.assertEqual(report["skipped"], "holds other projects")
        self.assertFalse(os.path.exists(os.path.join(path, ".party", "GOAL.md")))

if __name__ == "__main__":
    unittest.main()
