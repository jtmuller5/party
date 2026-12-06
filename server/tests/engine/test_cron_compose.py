#!/usr/bin/env python3
"""Tests for cron_compose.py and loopdir.gus_block. Every DB is a fresh temp sqlite
file; nothing here ever touches the live gus.sqlite3."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from fastapi import FastAPI
from fastapi.testclient import TestClient

from party_server.loops import cron_compose
from party_server.loops import loopdir


class CronComposeTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix="-gus-cron-compose-test.sqlite3")
        os.close(fd)
        with closing(self._conn()) as conn:
            cron_compose.init(conn)
        self.made, self.queued = [], []

        def create_chat(project_id, title):
            chat = {"id": "chat%d" % len(self.made), "title": title,
                    "project_id": project_id}
            self.made.append(chat)
            return chat

        def queue(chat_id, text, **kw):
            self.queued.append((chat_id, text, kw))
            return {"queued": True}

        cron_compose.configure(db=self._conn, create_chat=create_chat,
                               queue_message=queue,
                               home_project_id=lambda conn: "general-id")
        app = FastAPI()
        app.include_router(cron_compose.router)
        self.client = TestClient(app)

    def tearDown(self):
        try:
            os.remove(self.db_path)
        except OSError:
            pass

    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def test_compose_makes_the_chat_and_sends_the_description(self):
        r = self.client.post("/cron/compose", json={"prompt": " watch the disk "})
        self.assertEqual(r.status_code, 200)
        chat = r.json()
        self.assertEqual(chat["project_id"], "general-id")
        self.assertEqual(chat["title"], cron_compose.TITLE)
        self.assertEqual(self.queued, [(chat["id"], "watch the disk",
                                        {"from_joe": True})])

    def test_empty_prompt_is_refused(self):
        r = self.client.post("/cron/compose", json={"prompt": "  "})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.made, [])

    def test_other_chats_get_no_prompt(self):
        self.assertIsNone(cron_compose.prompt_for_chat("someone-else"))


class GusBlockTestCase(unittest.TestCase):
    def test_names_the_engine_doc_and_check_scripts(self):
        b = loopdir.gus_block()
        self.assertIn("docs/loop-engine.md", b)
        self.assertIn("checks/", b)
        self.assertNotIn("cron job", b.lower())


if __name__ == "__main__":
    unittest.main()
