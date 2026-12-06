"""Collectors: schema rules, dedupe, search and the run/review prompt (collectors.py)."""
import json
import sqlite3
import unittest

from fastapi import HTTPException

from party_server.loops import collectors as C

JOBS = {"fields": [
    {"name": "title", "type": "text", "required": True},
    {"name": "org", "type": "text", "required": True},
    {"name": "url", "type": "url", "required": True},
    {"name": "deadline", "type": "date"},
    {"name": "kind", "type": "enum", "options": ["full-time", "part-time"]}],
    "title": "title", "subtitle": "org", "link": "url", "deadline": "deadline",
    "key": ["org", "title"]}


def _conn(schema=JOBS, status="approved"):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE loops (id TEXT, name TEXT, enabled INT, runs INT, "
                 "round_no INT, last_run REAL)")
    conn.execute("INSERT INTO loops VALUES ('L', 'Jobs', 1, 7, 7, 0)")
    C.init(conn)
    conn.execute("INSERT INTO collectors (loop_id, noun, schema, schema_status, "
                 "created_at, updated_at) VALUES ('L', 'job', ?, ?, 0, 0)",
                 (json.dumps(C.validate_schema(schema)) if schema else "", status))
    return conn


ITEM = {"title": "Development Associate", "org": "Safe Shores",
        "url": "https://example.org/jobs/1?src=x"}


class SchemaTests(unittest.TestCase):
    def test_key_fields_must_be_required(self):
        bad = dict(JOBS, key=["deadline"])
        with self.assertRaisesRegex(ValueError, "must be required"):
            C.validate_schema(bad)

    def test_growth_only(self):
        old = C.validate_schema(JOBS)
        grown = C.validate_schema(dict(JOBS, fields=JOBS["fields"] + [
            {"name": "pay", "type": "text"}]))
        C.check_growth(old, grown)
        shrunk = C.validate_schema(dict(JOBS, fields=JOBS["fields"][:3],
                                        deadline=None))
        with self.assertRaisesRegex(ValueError, "cannot be removed"):
            C.check_growth(old, shrunk)
        with self.assertRaisesRegex(ValueError, "must be optional"):
            C.check_growth(old, C.validate_schema(dict(JOBS, fields=JOBS["fields"] + [
                {"name": "pay", "type": "text", "required": True}])))


class ItemTests(unittest.TestCase):
    def test_new_then_dupe_across_case_and_punctuation(self):
        conn = _conn()
        r = C.add_items(conn, "L", [ITEM])
        self.assertEqual(r[0]["result"], "new")
        r = C.add_items(conn, "L", [dict(ITEM, org="safe shores.",
                                         url="https://other.example/x")])
        self.assertEqual(r[0]["result"], "dupe")
        row = conn.execute("SELECT * FROM collector_items").fetchone()
        self.assertEqual((row["found_run"], row["subtitle"]), (7, "Safe Shores"))

    def test_invalid_items_say_why(self):
        conn = _conn()
        r = C.add_items(conn, "L", [{"title": "x", "org": "y", "url": "nope"},
                                    dict(ITEM, salary="1"),
                                    dict(ITEM, deadline="Nov 4"),
                                    dict(ITEM, kind="contract")])
        self.assertEqual([x["result"] for x in r], ["invalid"] * 4)
        self.assertIn("http", r[0]["error"])
        self.assertIn("unknown field", r[1]["error"])

    def test_dry_run_writes_nothing(self):
        conn = _conn()
        self.assertEqual(C.add_items(conn, "L", [ITEM], dry_run=True)[0]["result"], "new")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM collector_items").fetchone()[0], 0)

    def test_refused_until_approved(self):
        conn = _conn(schema=None, status="none")
        with self.assertRaises(HTTPException):
            C.add_items(conn, "L", [ITEM])

    def test_search_and_status_filter(self):
        conn = _conn()
        C.add_items(conn, "L", [ITEM, dict(ITEM, title="Grants Assistant", org="NED")])
        self.assertEqual([i["title"] for i in C.list_items(conn, "L", q="grant")],
                         ["Grants Assistant"])
        self.assertEqual(len(C.list_items(conn, "L", q='safe "shores')), 1)
        self.assertEqual(len(C.list_items(conn, "L", status="saved")), 0)

    def test_past_deadline_expires(self):
        conn = _conn()
        C.add_items(conn, "L", [dict(ITEM, deadline="2026-01-01"),
                                dict(ITEM, title="Other", deadline="2099-01-01")])
        self.assertEqual(C.expire_past_deadline(conn, "L", today="2026-10-28"), 1)


class PromptTests(unittest.TestCase):
    def test_no_schema_asks_for_one(self):
        conn = _conn(schema=None, status="none")
        block = C.prompt_block(conn, {"id": "L"})
        self.assertIn("propose one", block)
        self.assertNotIn("POST", block)

    def test_pending_draft_keeps_the_loop_running(self):
        conn = _conn(schema=None, status="draft")
        conn.execute("UPDATE collectors SET draft_schema = ?", (json.dumps(JOBS),))
        block = C.prompt_block(conn, {"id": "L"})
        self.assertIn("carry on exactly", block)
        self.assertNotIn("only job", block)

    def test_ordinary_run_collects_and_review_run_does_the_five_jobs(self):
        conn = _conn()
        normal = C.prompt_block(conn, {"id": "L"})
        self.assertIn("Collect.", normal)
        self.assertNotIn("Widen", normal)
        review = C.prompt_block(conn, {"id": "L"}, review=True)
        self.assertIn("Widen", review)
        self.assertIn("has not marked anything", review)
        C.add_items(conn, "L", [ITEM])
        self.assertIn("Development Associate", C.prompt_block(conn, {"id": "L"},
                                                                review=True))

    def test_not_a_collector(self):
        self.assertEqual(C.prompt_block(_conn(), {"id": "other"}, review=True), "")


if __name__ == "__main__":
    unittest.main()
