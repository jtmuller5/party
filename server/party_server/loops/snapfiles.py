#!/usr/bin/env python3
"""Item-level merge for the editable snapshots -- `.party/inbox.md` and `.party/updates.md`.
(`.party/todos.md` was the third until 2026-12-06, when todos became files: todos.py.)

`projfiles.py` renders these three files fresh from the database on every sync (see its
own docstring for the three-way rule that governs `project.yaml`/`mail.yaml`). Until now
that was one-directional: an agent working the file could tick a box, but only a curl to
the API actually closed anything. Asked 2026-09-27 -- agents are far better at
editing a file in front of them than shelling out to an API they have to remember the
shape of, so the files themselves become the interface and this module reads the edits
back.

THIS IS NOT THE THREE-WAY RULE. That rule is whole-file (`project.yaml`, `mail.yaml`):
unchanged since last sync -> the database wins; changed -> the file wins entirely. A
snapshot is never entirely one or the other -- the user can tick an item on their phone (which
writes the DB directly) in the same window an agent ticks a different one in the file, and
both edits must survive. So the comparison here is PER ITEM: for each id, has ITS mark
changed between the file (F) and the last text this module wrote (L)? Only a changed mark
is applied; an item whose mark is identical in F and L is left alone even if the database
disagrees with both, because that disagreement is somebody else's edit (the phone, another
run) and this sync is not the one to overwrite it.

`sync_project` calls these three functions BEFORE it renders and (maybe) writes the file,
so a merge's effect on the database is what gets rendered back. Each returns a short list
of human-readable notes; `sync_project` joins them onto `"<name>: ..."` for `result["applied"]`.
Called only when the file exists on disk and only when NOT a dry run -- a dry run must
apply nothing, and the file-missing case has no edits to read.
"""

from __future__ import annotations

import re
import time
import uuid

from fastapi import HTTPException


# A line that marks an EXISTING item: "- [<mark>] ... (id: <id>)". Used for
# inbox.md (marks ' '/'~'/'x'/'-').
MARK_LINE_RE = re.compile(r"^-\s\[([ x~-])\]\s.*\(id:\s*([0-9a-f]{8,})\)")

# "## <date> — <title>", optionally carrying "<!-- id: <id> -->" at the end -- an update
# entry that already has one is never re-imported or edited back.
HEADING_RE = re.compile(r"^##\s+(.*?)\s+—\s+(.*)$")
ID_COMMENT_RE = re.compile(r"<!--\s*id:\s*([0-9a-f]{8,})\s*-->\s*$")



def _normalize(s: str) -> str:
    """Collapsed whitespace, stripped -- how every content comparison in this module
    treats text, so a reformatted-but-unchanged line never reads as a new one."""
    return " ".join((s or "").split())


def _parse_marks(text: str) -> dict:
    """id -> mark, for every "- [<mark>] ... (id: <id>)" line in `text`."""
    marks = {}
    for line in text.splitlines():
        m = MARK_LINE_RE.match(line)
        if m:
            mark, item_id = m.group(1), m.group(2)
            marks[item_id] = mark
    return marks


# ---------------------------------------------------------------------------- inbox.md

def merge_inbox(conn, project_id: str, f_text: str, l_text: str | None) -> list[str]:
    """Apply mark changes in `f_text` (inbox.md on disk) to `inbox_items`.

    `x` -> done, `-` -> ignored, ` ` -> open, `~` (handed) -> no change, since it is not
    a mark an agent or the user writes by hand, it is what an item already handed to a chat
    renders as. Unknown ids are ignored. Never creates an inbox item from the file --
    mail only ever arrives through the poller or the "add note" endpoint.
    """
    if l_text is None:
        # First sync since this file became editable: there is no baseline to diff
        # against, so nothing is applied. The render below becomes the baseline for
        # next time.
        return []
    f_marks = _parse_marks(f_text)
    l_marks = _parse_marks(l_text)
    if not f_marks:
        return []
    known = {r["id"] for r in conn.execute(
        "SELECT id FROM inbox_items WHERE project_id = ?", (project_id,)).fetchall()}
    counts = {"closed": 0, "ignored": 0, "reopened": 0}
    for item_id, mark in f_marks.items():
        if item_id not in known or mark not in (" ", "~", "x", "-"):
            continue
        if l_marks.get(item_id) == mark:
            continue
        if mark == "~":
            continue
        if mark == "x":
            conn.execute("UPDATE inbox_items SET state = 'done' WHERE id = ?", (item_id,))
            counts["closed"] += 1
        elif mark == "-":
            conn.execute("UPDATE inbox_items SET state = 'ignored' WHERE id = ?", (item_id,))
            counts["ignored"] += 1
        elif mark == " ":
            conn.execute("UPDATE inbox_items SET state = 'open' WHERE id = ?", (item_id,))
            counts["reopened"] += 1
    conn.commit()
    notes = []
    if counts["closed"]:
        notes.append("%d closed" % counts["closed"])
    if counts["ignored"]:
        notes.append("%d ignored" % counts["ignored"])
    if counts["reopened"]:
        notes.append("%d reopened" % counts["reopened"])
    return notes


# -------------------------------------------------------------------------- updates.md

def _parse_update_entries(text: str) -> list[tuple[str, str, bool]]:
    """[(title, body, has_id), ...] for every "## <date> — <title>" heading in `text`,
    in document order. `has_id` is True when the heading carries a trailing
    "<!-- id: ... -->" comment (stripped out of `title`) -- an entry this module wrote on
    a previous sync, or one already imported.
    """
    entries = []
    lines = text.splitlines()
    i = 0
    title = None
    has_id = False
    body_lines: list = []

    def _flush():
        if title is not None:
            entries.append((title, "\n".join(body_lines).strip(), has_id))

    while i < len(lines):
        line = lines[i]
        m = HEADING_RE.match(line.strip())
        if m:
            _flush()
            rest = m.group(2)
            id_m = ID_COMMENT_RE.search(rest)
            has_id = id_m is not None
            title = (rest[:id_m.start()] if id_m else rest).strip()
            body_lines = []
            i += 1
            continue
        if line.strip().startswith("## "):
            # A heading that does not match "<date> — <title>" -- not one of ours.
            _flush()
            title = None
            body_lines = []
            i += 1
            continue
        if title is not None:
            body_lines.append(line)
        i += 1
    _flush()
    return entries


def _update_keys(title: str, body: str) -> set:
    """Normalized (title, body) keys for one entry, including a truncation-tolerant
    variant -- the 2000-char cap in `_render_updates_md` can leave a trailing "…" on one
    side of a comparison and not the other.
    """
    t = _normalize(title).lower()
    b = _normalize(body)
    keys = {(t, b)}
    if b.endswith("…"):
        keys.add((t, b[:-1].rstrip()))
    else:
        keys.add((t, b + "…"))
    return keys


def merge_updates(conn, project_id: str, f_text: str, l_text: str | None) -> list[str]:
    """Import every id-less "## <date> — <title>" entry in `f_text` (updates.md) as a
    hand-session update, EXCEPT one whose (title, body) already appears somewhere in
    `l_text` -- the old renderer (before this module existed) never stamped an id on
    anything, so on the first sync after this shipped, `f_text` is a project's existing
    updates.md and every entry in it would otherwise read as a brand-new hand session.
    Matching against `l_text`'s own entries (id or no id -- content is what matters) is
    what tells "already here last sync" apart from "just added by hand".

    `l_text is None` (no baseline yet -- this project has never been synced under this
    format) imports nothing: there is nothing yet to tell a pre-existing entry from a new
    one, and Party's own next render becomes the baseline for every sync after.
    """
    if l_text is None:
        return ["no baseline, skipped"]
    f_entries = _parse_update_entries(f_text)
    l_entries = _parse_update_entries(l_text)
    l_keys: set = set()
    for l_title, l_body, _l_has_id in l_entries:
        l_keys |= _update_keys(l_title, l_body)

    imported = 0
    for title, body, has_id in f_entries:
        if has_id:
            continue
        if _update_keys(title, body) & l_keys:
            continue
        if title.strip().lower() == "hand session":
            text = body
        elif body:
            text = "%s\n\n%s" % (title, body)
        else:
            text = title
        text = text.strip()
        if not text:
            continue
        conn.execute(
            "INSERT INTO updates (id, project_id, job_id, loop_id, chat_id, text, "
            "  model, created_at) VALUES (?,?,NULL,NULL,'',?,'hand',?)",
            (uuid.uuid4().hex, project_id, text, time.time()))
        imported += 1
    if imported:
        conn.commit()
    return ["%d imported" % imported] if imported else []
