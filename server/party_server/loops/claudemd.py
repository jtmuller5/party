#!/usr/bin/env python3
"""The Party-managed block in a project's root CLAUDE.md.

Claude Code auto-loads CLAUDE.md at the start of every session, but nothing else --
a hand-started session in a project repo has no idea `.party/` (GOAL.md, LOOP.md, PLAN.md,
NOTES.md, DEPLOY.md, PROJECT.md, project.yaml, mail.yaml, inbox.md, todos.md, updates.md)
exists unless someone runs `/gus`. `projfiles.sync_project` keeps a small marked block at
or near the top of CLAUDE.md pointing at that folder, so the pointer is loaded by
default rather than opt-in.

Split into its own module (rather than folded into `projfiles.py`) because it is a pure
text transform with no I/O of its own -- `sync_project` is the only caller that reads or
writes the file.

THE BLOCK IS FULLY DERIVED, never hand-edited in place: `apply_claude_block` always
either replaces the whole marked region or inserts a fresh one, so nothing here needs to
merge a human's edit the way `project.yaml`/`mail.yaml` do in `projfiles.py`.

THE BLOCK IS MINIMAL AND VERSIONED (2026-09-27). It used to carry its own explanatory
prose; now it is just a marker and a handful of `@path` imports, with the framework's own
rules living in ONE shared file (`~/projects/loopland/FRAMEWORK.md`, Party's own since 2026-12-04) so a change to how
Party works reaches every project without a re-sync writing new prose into each one.
`FRAMEWORK_VERSION` is bumped whenever the block's SHAPE changes (not its content) --
`_BLOCK_RE` matches ANY `gus:begin ... gus:end` pair regardless of version or wording, so
an old block (including the pre-versioned one) is always replaced in place rather than
left beside a new one.
"""

from __future__ import annotations

import re
from pathlib import Path

FRAMEWORK_VERSION = 1

# The one file every project's block imports, always -- the framework's rules (what
# .party/ is, what a run may edit, how it ships) live there and nowhere else, so this
# module never needs to know them.
# Party's own FRAMEWORK.md, at the root of its repo (Loopland's until 2026-12-06).
_FRAMEWORK = Path(__file__).resolve().parents[3] / "FRAMEWORK.md"
FRAMEWORK_IMPORT = "@" + str(_FRAMEWORK).replace(str(Path.home()), "~", 1)

CLAUDE_BEGIN = (
    "<!-- party:begin v%d — managed by Party; edits inside this block are overwritten -->"
    % FRAMEWORK_VERSION
)
CLAUDE_END = "<!-- party:end -->"

# Matches this version's marker AND any earlier (or later) wording of it -- the begin
# line is only ever "<!-- gus:begin ... -->" with no further "-->" inside, so a
# non-greedy match up to the first "-->" is exactly the marker regardless of what the
# "..." says.
_BLOCK_RE = re.compile(r"<!--\s*(?:gus|party):begin.*?-->.*?<!--\s*(?:gus|party):end\s*-->", re.DOTALL)

# The .party/ docs worth a direct `@` import -- GOAL says what the project is for, LOOP says
# how to work it, PROJECT says how the code is put together. PLAN/NOTES/DEPLOY are one
# `/gus` away instead of always inlined, since importing all of them would make
# CLAUDE.md itself balloon.
_IMPORT_DOCS = ("GOAL.md", "LOOP.md", "PROJECT.md")


def render_claude_block(files: dict) -> str:
    """The managed block's text (marker to marker, no leading/trailing blank lines).
    `files` is name -> content-or-None, same shape as `projfiles._read_all`'s result --
    an `@.party/GOAL.md` / `@.party/LOOP.md` / `@.party/PROJECT.md` import line is included only
    when that file is present and non-empty, since Claude Code's `@path` import errors
    on a missing file. `FRAMEWORK_IMPORT` is always included.
    """
    lines = [CLAUDE_BEGIN, FRAMEWORK_IMPORT]
    lines.extend("@.party/%s" % name for name in _IMPORT_DOCS if (files.get(name) or "").strip())
    lines.append(CLAUDE_END)
    return "\n".join(lines)


def apply_claude_block(text: str | None, block: str) -> str:
    """`text` (CLAUDE.md's current contents, `None`/`""` if it does not exist yet) with
    `block` (render_claude_block's output) inserted or replaced in place.

    - No `text`: the block alone -- CLAUDE.md's whole job is now to point at .party/, so
      there is nothing to title.
    - An existing gus:begin/gus:end pair (any version or wording): replaced exactly, in
      place -- everything outside the marker lines is untouched.
    - Otherwise: inserted after the first line if it is a `# ` title (leaving one blank
      line on each side), else at the very top (one blank line before the rest).

    Idempotent: applying this to its own output with the same `block` returns the same
    text.
    """
    if not text:
        return block + "\n"

    m = _BLOCK_RE.search(text)
    if m is not None:
        return text[:m.start()] + block + text[m.end():]

    lines = text.split("\n", 1)
    first = lines[0]
    if first.startswith("# "):
        rest = lines[1] if len(lines) > 1 else ""
        return first + "\n\n" + block + "\n\n" + rest.lstrip("\n")
    return block + "\n\n" + text


def strip_block(text: str | None) -> str:
    """`text` with any Party-managed block (current version, an older one, or the
    pre-versioned wording) removed. Used by `projseed.migrate_claude` to tell "this
    CLAUDE.md is nothing but the block" apart from "there is real content to move into
    .party/PROJECT.md"."""
    if not text:
        return ""
    return _BLOCK_RE.sub("", text)
