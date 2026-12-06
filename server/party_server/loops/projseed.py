#!/usr/bin/env python3
"""One-off migration/seeding commands for a project's `.party/` folder.

Split out of `projfiles.py` (2026-09-27) purely to keep that file under the repo's
1,500-line cap -- these commands are run by hand, once per project, and never touched by
`sync_project` or the server routes. Everything here imports its file-IO primitives from
`projfiles` rather than duplicating them, so there is exactly one place that knows how to
read or write a file over ssh.
"""

from __future__ import annotations

import os

import re
import shlex
import subprocess

from .projfiles import (
    DEPLOY_TEMPLATE,
    FOLDER,
    ROOT_CLAUDE_KEY,
    TEMPLATE_MARKER,
    WRITE_TIMEOUT,
    _read_all,
    _read_one,
    _read_root,
    _resolve_machine,
    _write_file,
    _write_root,
)
from .goals import _ssh_argv  # noqa: F401 -- re-exported shape, kept for parity with projfiles
from . import claudemd


def migrate_project(machine, path: str, dry_run: bool = False) -> dict:
    """Move GOAL.md/PLAN.md/NOTES.md from the project ROOT into `.party/`. Never commits.

    Per file: a `.party/<name>` that already exists is a CONFLICT and both copies are left
    alone; a root file tracked by git is `git mv`ed so its history follows it; an
    untracked root file is a plain `mv`. `--dry-run` reports what it would do and
    touches nothing.
    """
    status, _ = _read_all(machine, path)  # same git-work-tree / folder check as sync
    empty = {"moved": [], "conflict": [], "nothing": [], "errors": []}
    if status != "ok":
        return {"path": path, "skipped": status, **empty}

    move_tracked = ('echo "WOULD $n"' if dry_run else
                    'mkdir -p .party && git mv "$n" ".party/$n" >/dev/null 2>&1 '
                    '&& echo "MOVED $n" || echo "FAILED $n"')
    move_untracked = ('echo "WOULD $n"' if dry_run else
                      'mkdir -p .party && mv "$n" ".party/$n" '
                      '&& echo "MOVED $n" || echo "FAILED $n"')
    script = (
        f"cd {shlex.quote(path)} || exit 9; "
        "for n in GOAL.md PLAN.md NOTES.md; do "
        '  if [ -f ".party/$n" ]; then echo "CONFLICT $n"; '
        f'  elif git ls-files --error-unmatch "$n" >/dev/null 2>&1; then {move_tracked}; '
        f'  elif [ -f "$n" ]; then {move_untracked}; '
        '  else echo "NOTHING $n"; fi; '
        "done"
    )
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=WRITE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"path": path, "skipped": "unreachable", **empty}

    result = {"path": path, "skipped": None, "moved": [], "conflict": [], "nothing": [],
             "errors": []}
    for line in (pr.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        tag, _, name = line.partition(" ")
        if tag in ("MOVED", "WOULD"):
            result["moved"].append(name)
        elif tag == "CONFLICT":
            result["conflict"].append(name)
        elif tag == "NOTHING":
            result["nothing"].append(name)
        elif tag == "FAILED":
            result["errors"].append(name)
    return result


def migrate_all(conn, project_id: str | None = None, dry_run: bool = False) -> list[dict]:
    if project_id:
        rows = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM projects ORDER BY name").fetchall()
    results = []
    for row in rows:
        project = dict(row)
        try:
            machine = _resolve_machine(conn, project.get("machine_id"))
            r = migrate_project(machine, project["path"], dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001
            r = {"path": project.get("path", ""), "skipped": None, "moved": [],
                "conflict": [], "nothing": [], "errors": [str(exc)]}
        r["name"] = project.get("name", "")
        results.append(r)
    return results

# Seeding LOOP.md from a loop's own `prompt` column -- run once per project, by hand
# (`seed-loop`), never automatically. A project qualifies only when there is exactly one
# loop for it (several loops means no single "this project's instructions" to move), its
# prompt is non-blank, and it has no .party/LOOP.md yet.

def seed_loop(conn, project_id: str | None = None, dry_run: bool = False) -> list[str]:
    """One line per project considered. Writes `.party/LOOP.md` and clears the loop's
    `prompt` column, but only after the write succeeds; `dry_run` changes nothing."""
    if project_id:
        rows = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM projects ORDER BY name").fetchall()

    lines: list[str] = []
    for row in rows:
        project = dict(row)
        name = project.get("name", project["id"])
        loops = conn.execute(
            "SELECT * FROM loops WHERE project_id = ?", (project["id"],)).fetchall()
        if len(loops) != 1:
            lines.append("%s: skipped (%d loops, need exactly 1)" % (name, len(loops)))
            continue
        loop = dict(loops[0])
        prompt = (loop.get("prompt") or "").strip()
        if not prompt:
            lines.append("%s: skipped (blank prompt)" % name)
            continue
        try:
            machine = _resolve_machine(conn, project.get("machine_id"))
        except Exception as exc:  # noqa: BLE001
            lines.append("%s: skipped (%s)" % (name, exc))
            continue
        existing = _read_one(machine, project["path"], "LOOP.md")
        if existing is None:
            lines.append("%s: skipped (unreachable or not a git repo)" % name)
            continue
        if existing.strip():
            lines.append("%s: skipped (.party/LOOP.md already exists)" % name)
            continue
        content = "# How to work this project\n\n" + prompt + "\n"
        if dry_run:
            lines.append("%s: would write .party/LOOP.md and clear loop prompt" % name)
            continue
        err = _write_file(machine, project["path"], "LOOP.md", content)
        if err:
            lines.append("%s: write failed (%s)" % (name, err))
            continue
        conn.execute("UPDATE loops SET prompt = '' WHERE id = ?", (loop["id"],))
        conn.commit()
        lines.append("%s: wrote .party/LOOP.md, cleared loop prompt" % name)
    return lines

# Seeding DEPLOY.md from a project's root CLAUDE.md -- run once per project, by hand
# (`seed-deploy`), never automatically. A project qualifies only when its folder is a git
# work tree and it has no .party/DEPLOY.md yet. If CLAUDE.md has a Shipping/Deploy/Release
# H2, that section's body becomes DEPLOY.md and (only if CLAUDE.md is otherwise clean in
# git) the section is replaced with a one-line pointer; if there is no such heading,
# DEPLOY_TEMPLATE is written instead. Never commits.

# `seed_deploy` reads/writes CLAUDE.md at the project ROOT (not under .party/) --
# `_read_root`/`_write_root` (imported from projfiles) are .party/-relative one directory up.
# `projfiles.sync_project` also reads/writes root CLAUDE.md (for the Party-managed block),
# which is why those two helpers stayed there rather than moving here too.

def _root_file_clean(machine, path: str, name: str) -> bool:
    """`git status --porcelain <name>` is empty -- no uncommitted changes to that one
    file. A failed check (unreachable, not a repo) counts as dirty, since the caller's
    fallback (leave CLAUDE.md alone) is always safe."""
    script = f"cd {shlex.quote(path)} || exit 9; git status --porcelain {shlex.quote(name)}"
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return False
    if pr.returncode != 0:
        return False
    return (pr.stdout or "").strip() == ""

# The family of H2 headings in a project's CLAUDE.md that `seed_deploy` treats as "how
# this ships" -- the user's repos use different words for the same section.
_SHIPPING_HEADING_RE = re.compile(
    r"^##[ \t]+(Shipping|Deploy|Deployment|Deploying|Release|Releasing)\b.*$",
    re.IGNORECASE | re.MULTILINE)

def _find_shipping_section(text: str) -> tuple[str, str, int, int] | None:
    """The first H2 whose title matches the shipping/deploy family. Returns
    `(heading_line, body, start, end)` -- `body` is the section's text WITHOUT its
    heading, running to the next `^## ` or EOF; `start`/`end` bound the WHOLE section
    (heading + body) in `text`, so a caller can splice a replacement in. `None` if no
    such heading exists."""
    m = _SHIPPING_HEADING_RE.search(text)
    if m is None:
        return None
    heading_line = m.group(0)
    rest = text[m.end():]
    next_m = re.search(r"^## ", rest, re.MULTILINE)
    body_end = m.end() + (next_m.start() if next_m else len(rest))
    body = text[m.end():body_end]
    return heading_line, body, m.start(), body_end

# The docs/-family paths `seed_deploy` treats as an already-written deploy doc, in the
# priority order the first match wins -- SuppConnect's is docs/shipping.md, but the user's repos
# spell this differently. Checked case-insensitively against `git ls-files`.
_SHIPPING_DOC_CANDIDATES = ("docs/shipping.md", "docs/deploy.md", "docs/deployment.md",
                            "docs/release.md", "docs/releasing.md")

def _find_shipping_doc(machine, path: str) -> str | None:
    """The repo-relative path (as `git ls-files` spells it) of the first tracked file
    matching `_SHIPPING_DOC_CANDIDATES`, case-insensitively, in that priority order.
    `None` if the repo has none of them, or is unreachable."""
    script = f"cd {shlex.quote(path)} 2>/dev/null || exit 9; git ls-files"
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return None
    if pr.returncode != 0:
        return None
    by_lower = {}
    for line in (pr.stdout or "").splitlines():
        line = line.strip()
        if line:
            by_lower.setdefault(line.lower(), line)
    for cand in _SHIPPING_DOC_CANDIDATES:
        if cand in by_lower:
            return by_lower[cand]
    return None

def _move_shipping_doc(machine, path: str, doc_path: str, remove_template: bool) -> str | None:
    """`git mv <doc_path> .party/DEPLOY.md`, removing an untouched DEPLOY.md template first
    if `remove_template` (git mv refuses to overwrite an existing file). Returns an error
    string, or `None` on success."""
    dest = shlex.quote(FOLDER + "/DEPLOY.md")
    steps = []
    if remove_template:
        steps.append(f"rm -f {dest}")
    steps.append(f"mkdir -p {shlex.quote(FOLDER)}")
    steps.append(f"git mv {shlex.quote(doc_path)} {dest}")
    script = f"cd {shlex.quote(path)} || exit 9; " + " && ".join(steps)
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=WRITE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "timed out moving %s" % doc_path
    if pr.returncode != 0:
        return ((pr.stderr or pr.stdout or "").strip() or "exit %d" % pr.returncode)
    return None

def _replace_doc_reference(claude_md: str, doc_path: str) -> str:
    """Every literal occurrence of `doc_path` (e.g. "docs/shipping.md") in CLAUDE.md,
    replaced with ".party/DEPLOY.md" -- a link target, an inline mention, whatever form the
    reference takes, the substring is the same either way."""
    return claude_md.replace(doc_path, ".party/DEPLOY.md")

_DEPLOY_POINTER = "How this project ships lives in [.party/DEPLOY.md](.party/DEPLOY.md)."

def seed_deploy(conn, project_id: str | None = None, dry_run: bool = False) -> list[str]:
    """One line per project considered: `seeded from CLAUDE.md` (optionally noting
    CLAUDE.md was dirty and the pointer was not added) / `template` /
    `skipped (<why>)` / `DEPLOY.md exists`. `dry_run` writes nothing."""
    if project_id:
        rows = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM projects ORDER BY name").fetchall()

    lines: list[str] = []
    for row in rows:
        project = dict(row)
        name = project.get("name", project["id"])
        path = project["path"]
        try:
            machine = _resolve_machine(conn, project.get("machine_id"))
        except Exception as exc:  # noqa: BLE001
            lines.append("%s: skipped (%s)" % (name, exc))
            continue

        status, _ = _read_all(machine, path)
        if status != "ok":
            lines.append("%s: skipped (%s)" % (name, status))
            continue

        existing = _read_one(machine, path, "DEPLOY.md")
        if existing is None:
            lines.append("%s: skipped (unreachable)" % name)
            continue

        is_template = TEMPLATE_MARKER in existing
        if not existing.strip() or is_template:
            # A real deploy doc may already be sitting at docs/shipping.md (or one of its
            # spellings) rather than in CLAUDE.md -- SuppConnect's case. That beats both
            # the CLAUDE.md-section seeding below and a freshly written template, so it
            # is checked first, and only when DEPLOY.md is missing or still the unfilled
            # template (a real DEPLOY.md is never touched, per the check just below).
            doc_path = _find_shipping_doc(machine, path)
            if doc_path is not None:
                if dry_run:
                    lines.append("%s: moved %s -> .party/DEPLOY.md" % (name, doc_path))
                    continue
                err = _move_shipping_doc(machine, path, doc_path, remove_template=is_template)
                if err:
                    lines.append("%s: write failed (%s)" % (name, err))
                    continue
                if _root_file_clean(machine, path, "CLAUDE.md"):
                    claude_now = _read_root(machine, path, "CLAUDE.md")
                    if claude_now and doc_path in claude_now:
                        _write_root(machine, path, "CLAUDE.md",
                                    _replace_doc_reference(claude_now, doc_path))
                lines.append("%s: moved %s -> .party/DEPLOY.md" % (name, doc_path))
                continue

        if existing.strip():
            lines.append("%s: DEPLOY.md exists" % name)
            continue

        claude_md = _read_root(machine, path, "CLAUDE.md")
        section = _find_shipping_section(claude_md) if claude_md else None

        if section is None:
            if dry_run:
                lines.append("%s: template" % name)
                continue
            err = _write_file(machine, path, "DEPLOY.md", DEPLOY_TEMPLATE)
            if err:
                lines.append("%s: write failed (%s)" % (name, err))
            else:
                lines.append("%s: template" % name)
            continue

        heading_line, body, start, end = section
        deploy_text = "# Deploy\n\n" + body.strip("\n") + "\n"
        if dry_run:
            lines.append("%s: seeded from CLAUDE.md" % name)
            continue

        err = _write_file(machine, path, "DEPLOY.md", deploy_text)
        if err:
            lines.append("%s: write failed (%s)" % (name, err))
            continue

        if not _root_file_clean(machine, path, "CLAUDE.md"):
            lines.append("%s: seeded from CLAUDE.md "
                         "(CLAUDE.md dirty, pointer not added)" % name)
            continue

        new_claude = (claude_md[:start] + heading_line + "\n\n"
                     + _DEPLOY_POINTER + "\n\n" + claude_md[end:])
        err2 = _write_root(machine, path, "CLAUDE.md", new_claude)
        if err2:
            lines.append("%s: seeded from CLAUDE.md "
                         "(CLAUDE.md pointer write failed: %s)" % (name, err2))
            continue
        lines.append("%s: seeded from CLAUDE.md" % name)
    return lines

# Moving project-specific guidance out of root CLAUDE.md into .party/PROJECT.md, and
# shrinking CLAUDE.md down to the Party-managed block -- run once per project, by hand
# (`migrate-claude`), never automatically. The user's call (2026-09-27): CLAUDE.md should
# carry nothing but the block; everything else it used to say about how THIS code is
# put together belongs in .party/PROJECT.md instead.

_PROJECT_MD_PATHS_NOTE = "<!-- Paths in this file are relative to the repo root. -->\n"

def _claude_tracked(machine, path: str) -> bool:
    """Whether root CLAUDE.md is tracked by git -- decides `git mv` vs a plain `mv`."""
    script = (f"cd {shlex.quote(path)} || exit 9; "
              f"git ls-files --error-unmatch CLAUDE.md >/dev/null 2>&1")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return False
    return pr.returncode == 0

def _move_claude_to_project_md(machine, path: str, tracked: bool) -> str | None:
    """`git mv CLAUDE.md .party/PROJECT.md` (tracked) or a plain `mv` (untracked). The
    caller overwrites .party/PROJECT.md's content right after -- the rename is what makes
    that overwrite show up as `git status --porcelain` renamed-and-modified rather than
    a plain add/delete. Returns an error string, or `None` on success."""
    dest = shlex.quote(FOLDER + "/PROJECT.md")
    mv_cmd = ("git mv CLAUDE.md %s" % dest) if tracked else ("mv CLAUDE.md %s" % dest)
    script = f"cd {shlex.quote(path)} || exit 9; mkdir -p {shlex.quote(FOLDER)} && {mv_cmd}"
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=WRITE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "timed out moving CLAUDE.md"
    if pr.returncode != 0:
        return ((pr.stderr or pr.stdout or "").strip() or "exit %d" % pr.returncode)
    return None

def migrate_claude(conn, project_id: str | None = None, dry_run: bool = False) -> list[str]:
    """One line per project considered.

    - `.party/PROJECT.md` already exists and is non-empty: nothing to move. Reports
      `PROJECT.md exists`; if CLAUDE.md is nothing but a gus block (or missing) it is
      (re)written to the current canonical block, otherwise it is left untouched and the
      report says so (`CLAUDE.md has other content, left`).
    - Otherwise, if root CLAUDE.md exists and has real content once any gus block is
      stripped out: that content moves to .party/PROJECT.md (`git mv` if CLAUDE.md is
      tracked, else `mv`), CLAUDE.md becomes just the block. Reports
      `moved CLAUDE.md -> .party/PROJECT.md (N lines)`.
    - CLAUDE.md exists but is nothing but a gus block (or blank): just (re)write the
      block. Reports `block only`.
    - No CLAUDE.md at all: write the block. Reports `created CLAUDE.md`.

    Subdirectory CLAUDE.md files are never touched -- only the root one, read via
    `_read_all`'s `ROOT_CLAUDE_KEY`. Never commits. `dry_run` changes nothing.
    """
    if project_id:
        rows = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM projects ORDER BY name").fetchall()

    lines: list[str] = []
    for row in rows:
        project = dict(row)
        name = project.get("name", project["id"])
        path = project["path"]
        try:
            machine = _resolve_machine(conn, project.get("machine_id"))
        except Exception as exc:  # noqa: BLE001
            lines.append("%s: skipped (%s)" % (name, exc))
            continue

        status, files = _read_all(machine, path)
        if status == "ok" and not os.path.isdir(os.path.join(path, ".git")) and subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"], cwd=path,
                capture_output=True).returncode != 0:
            status = "not a git repo"   # moving CLAUDE.md needs git to undo it
        if status != "ok":
            lines.append("%s: skipped (%s)" % (name, status))
            continue

        claude_md = files.get(ROOT_CLAUDE_KEY)
        project_md = files.get("PROJECT.md")

        if (project_md or "").strip():
            rest = claudemd.strip_block(claude_md)
            if rest.strip():
                lines.append("%s: PROJECT.md exists, CLAUDE.md has other content, left"
                             % name)
                continue
            new_block = claudemd.render_claude_block(files)
            new_claude = claudemd.apply_claude_block(claude_md, new_block)
            if new_claude == (claude_md or ""):
                lines.append("%s: PROJECT.md exists" % name)
                continue
            if dry_run:
                lines.append("%s: PROJECT.md exists" % name)
                continue
            err = _write_root(machine, path, "CLAUDE.md", new_claude)
            if err:
                lines.append("%s: PROJECT.md exists (CLAUDE.md write failed: %s)"
                             % (name, err))
            else:
                lines.append("%s: PROJECT.md exists" % name)
            continue

        if claude_md is None:
            # No root CLAUDE.md at all -- write a fresh one, just the block.
            if dry_run:
                lines.append("%s: created CLAUDE.md" % name)
                continue
            new_block = claudemd.render_claude_block(files)
            err = _write_root(machine, path, "CLAUDE.md",
                              claudemd.apply_claude_block(None, new_block))
            if err:
                lines.append("%s: created CLAUDE.md (write failed: %s)" % (name, err))
            else:
                lines.append("%s: created CLAUDE.md" % name)
            continue

        rest = claudemd.strip_block(claude_md)
        if not rest.strip():
            # Nothing but a gus block (any version) and/or whitespace -- ensure it is
            # exactly the current canonical block, but there is nothing to move.
            new_block = claudemd.render_claude_block(files)
            new_claude = claudemd.apply_claude_block(claude_md, new_block)
            if new_claude == claude_md:
                lines.append("%s: block only" % name)
                continue
            if dry_run:
                lines.append("%s: block only" % name)
                continue
            err = _write_root(machine, path, "CLAUDE.md", new_claude)
            if err:
                lines.append("%s: block only (CLAUDE.md write failed: %s)" % (name, err))
            else:
                lines.append("%s: block only" % name)
            continue

        # Real content to move: rest.strip() becomes .party/PROJECT.md's body.
        n = len(rest.strip().splitlines())
        if dry_run:
            lines.append("%s: moved CLAUDE.md -> .party/PROJECT.md (%d lines)" % (name, n))
            continue

        tracked = _claude_tracked(machine, path)
        err = _move_claude_to_project_md(machine, path, tracked)
        if err:
            lines.append("%s: move failed (%s)" % (name, err))
            continue

        project_content = _PROJECT_MD_PATHS_NOTE + rest.strip() + "\n"
        err = _write_file(machine, path, "PROJECT.md", project_content)
        if err:
            lines.append("%s: moved CLAUDE.md -> .party/PROJECT.md (write failed: %s)"
                         % (name, err))
            continue

        new_files = dict(files)
        new_files["PROJECT.md"] = project_content
        new_block = claudemd.render_claude_block(new_files)
        err = _write_root(machine, path, "CLAUDE.md",
                          claudemd.apply_claude_block(None, new_block))
        if err:
            lines.append(
                "%s: moved CLAUDE.md -> .party/PROJECT.md (%d lines) "
                "(CLAUDE.md write failed: %s)" % (name, n, err))
            continue
        lines.append("%s: moved CLAUDE.md -> .party/PROJECT.md (%d lines)" % (name, n))
    return lines
