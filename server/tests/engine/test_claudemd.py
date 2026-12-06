#!/usr/bin/env python3
"""Tests for claudemd.py -- the Party-managed block in a project's root CLAUDE.md."""

import unittest

from party_server.loops import claudemd

# The wording used before the block was versioned (2026-09-27) -- kept here, rather than
# imported, so this test still exercises the OLD text even after claudemd.py forgets it.
OLD_BEGIN = "<!-- gus:begin — managed by Party; edits inside this block are overwritten on the next sync -->"


class RenderClaudeBlockTestCase(unittest.TestCase):
    def test_framework_import_always_present(self):
        block = claudemd.render_claude_block({})
        self.assertIn(claudemd.FRAMEWORK_IMPORT, block)

    def test_imports_only_for_existing_non_empty_docs(self):
        block = claudemd.render_claude_block(
            {"GOAL.md": "the goal", "LOOP.md": "how to work it", "PROJECT.md": "the code"})
        self.assertIn("@.party/GOAL.md", block)
        self.assertIn("@.party/LOOP.md", block)
        self.assertIn("@.party/PROJECT.md", block)

    def test_skips_missing_or_blank_docs(self):
        block = claudemd.render_claude_block(
            {"GOAL.md": None, "LOOP.md": "   \n", "PROJECT.md": ""})
        self.assertNotIn("@.party/GOAL.md", block)
        self.assertNotIn("@.party/LOOP.md", block)
        self.assertNotIn("@.party/PROJECT.md", block)

    def test_only_one_present(self):
        block = claudemd.render_claude_block({"GOAL.md": "the goal", "LOOP.md": None})
        self.assertIn("@.party/GOAL.md", block)
        self.assertNotIn("@.party/LOOP.md", block)
        self.assertNotIn("@.party/PROJECT.md", block)

    def test_starts_and_ends_with_markers(self):
        block = claudemd.render_claude_block({})
        self.assertTrue(block.startswith(claudemd.CLAUDE_BEGIN))
        self.assertTrue(block.endswith(claudemd.CLAUDE_END))

    def test_minimal_with_nothing_present(self):
        # Just the marker, the framework import, and the end marker -- no body prose.
        block = claudemd.render_claude_block({})
        self.assertEqual(
            block,
            "\n".join([claudemd.CLAUDE_BEGIN, claudemd.FRAMEWORK_IMPORT, claudemd.CLAUDE_END]))


class ApplyClaudeBlockTestCase(unittest.TestCase):
    def setUp(self):
        self.block = claudemd.render_claude_block({"GOAL.md": "goal text", "LOOP.md": ""})

    def test_none_returns_block_only(self):
        out = claudemd.apply_claude_block(None, self.block)
        self.assertEqual(out, self.block + "\n")

    def test_empty_string_same_as_none(self):
        out = claudemd.apply_claude_block("", self.block)
        self.assertEqual(out, claudemd.apply_claude_block(None, self.block))

    def test_inserted_after_title_line(self):
        text = "# CLAUDE.md\n\nExisting project notes.\n"
        out = claudemd.apply_claude_block(text, self.block)
        self.assertTrue(out.startswith("# CLAUDE.md\n\n" + self.block + "\n\n"))
        self.assertIn("Existing project notes.", out)

    def test_no_title_inserted_at_top(self):
        text = "Some prose with no heading at all.\n"
        out = claudemd.apply_claude_block(text, self.block)
        self.assertTrue(out.startswith(self.block + "\n\n"))
        self.assertIn("Some prose with no heading at all.", out)

    def test_current_block_replaced_in_place_rest_untouched(self):
        text = ("# CLAUDE.md\n\n"
                "## Before\nkeep this\n\n"
                + claudemd.CLAUDE_BEGIN + "\n"
                "stale content that should be gone\n"
                + claudemd.CLAUDE_END + "\n\n"
                "## After\nkeep this too\n")
        out = claudemd.apply_claude_block(text, self.block)
        self.assertIn(self.block, out)
        self.assertNotIn("stale content", out)
        self.assertIn("## Before\nkeep this\n", out)
        self.assertIn("## After\nkeep this too\n", out)

    def test_old_wording_block_replaced_in_place(self):
        text = ("# CLAUDE.md\n\n"
                "## Before\nkeep this\n\n"
                + OLD_BEGIN + "\n"
                "stale content from the pre-versioned block\n"
                + claudemd.CLAUDE_END + "\n\n"
                "## After\nkeep this too\n")
        out = claudemd.apply_claude_block(text, self.block)
        self.assertIn(self.block, out)
        self.assertNotIn("stale content", out)
        self.assertNotIn(OLD_BEGIN, out)
        self.assertIn("## Before\nkeep this\n", out)
        self.assertIn("## After\nkeep this too\n", out)

    def test_idempotent_from_none(self):
        once = claudemd.apply_claude_block(None, self.block)
        twice = claudemd.apply_claude_block(once, self.block)
        self.assertEqual(once, twice)

    def test_idempotent_with_title(self):
        text = "# CLAUDE.md\n\nExisting project notes.\n"
        once = claudemd.apply_claude_block(text, self.block)
        twice = claudemd.apply_claude_block(once, self.block)
        self.assertEqual(once, twice)

    def test_idempotent_no_title(self):
        text = "Some prose with no heading at all.\n"
        once = claudemd.apply_claude_block(text, self.block)
        twice = claudemd.apply_claude_block(once, self.block)
        self.assertEqual(once, twice)


class StripBlockTestCase(unittest.TestCase):
    def test_none_is_empty(self):
        self.assertEqual(claudemd.strip_block(None), "")

    def test_empty_is_empty(self):
        self.assertEqual(claudemd.strip_block(""), "")

    def test_removes_current_block(self):
        block = claudemd.render_claude_block({})
        text = "Some notes\n\n" + block + "\n\nMore notes\n"
        out = claudemd.strip_block(text)
        self.assertNotIn(claudemd.CLAUDE_BEGIN, out)
        self.assertIn("Some notes", out)
        self.assertIn("More notes", out)

    def test_removes_old_wording_block(self):
        text = "Prose\n\n" + OLD_BEGIN + "\nstale\n" + claudemd.CLAUDE_END + "\n\nMore\n"
        out = claudemd.strip_block(text)
        self.assertNotIn("stale", out)
        self.assertIn("Prose", out)
        self.assertIn("More", out)

    def test_no_block_returns_text_unchanged(self):
        text = "Nothing but ordinary prose.\n"
        self.assertEqual(claudemd.strip_block(text), text)


if __name__ == "__main__":
    unittest.main()
