"""Experience and levels: the work done in a project.

A TURN IS THE UNIT OF WORK: one prompt and everything Claude Code did to answer it. A
turn earns 1 XP, plus 1 for every full five minutes it ran, up to 12 (an hour). So a long
chat earns more than a short one twice over: it has more turns, and its long turns count
for more. Every Claude Code session counts, wherever it was started (a terminal, Remote
Control, a headless run, a Party chat), and XP is kept on the project, so archiving or
deleting a chat or forgetting a session takes nothing away.

WHERE XP COMES FROM
  - `party-hook`: a session's turn is settled when it stops (`settle`, called from the
    hook route), or when the next prompt or the session's end shows it was cut short.
  - Party's own chats: the chat runner awards the turn itself, so chats level a project
    up on a server with no hook installed. The hook skips those sessions.
  - Once, when a server first runs this: the transcripts Claude Code already keeps
    (`backfill`), so a project does not start at level 1 after months of work.

THE CURVE. Reaching level L takes `STEP * (L - 1)^2` XP in all, so each level costs more
than the last: level 2 is 4 XP, level 11 is 400, level 51 is 10,000. No cap.
"""
from __future__ import annotations

import glob
import json
import math
import os
import re
import threading
from datetime import datetime
from typing import Optional

TURN_XP_MAX = 12
BONUS_EVERY = 300.0   # seconds of a turn per extra XP
STEP = 4

_TIMESTAMP = re.compile(r'"timestamp":"([^"]+)"')


def turn_xp(seconds: float) -> int:
    return 1 + min(TURN_XP_MAX - 1, int(max(0.0, seconds) // BONUS_EVERY))


def xp_for(level: int) -> int:
    """The XP at which `level` starts."""
    return STEP * (level - 1) ** 2


def level_of(xp: int) -> dict:
    """`{level, xp, xp_level, xp_next}`: `xp_level` and `xp_next` are where this level
    starts and where the next one does, so a bar is (xp - xp_level) / (xp_next - xp_level)."""
    xp = max(0, int(xp or 0))
    level = 1 + math.isqrt(xp // STEP)
    return {"level": level, "xp": xp, "xp_level": xp_for(level), "xp_next": xp_for(level + 1)}


def award(conn, project_id: Optional[str], amount: int) -> None:
    if project_id and amount > 0:
        conn.execute("UPDATE projects SET xp = xp + ? WHERE id = ?", (amount, project_id))


def settle(conn, agent, now: float, projects: list[dict]) -> None:
    """Award the turn a session has open (`turn_started`), and close it. Party's own chats
    are skipped: the runner awards those."""
    from .projects import project_of
    started = agent["turn_started"]
    if not started:
        return
    conn.execute("UPDATE agents SET turn_started = NULL WHERE session_id = ?", (agent["session_id"],))
    if conn.execute("SELECT 1 FROM chats WHERE session_id = ?", (agent["session_id"],)).fetchone():
        return
    p = project_of(agent["cwd"], agent["machine"], projects)
    award(conn, p["id"] if p else None, turn_xp(now - started))


# --- The first run: what Claude Code's transcripts already hold ------------------------

def _when(text: str) -> Optional[float]:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _is_prompt(line: str) -> Optional[dict]:
    """The entry, if this transcript line is something the user sent (not a tool's result,
    a subagent's message or a note Claude Code wrote itself)."""
    if '"type":"user"' not in line:
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    if not isinstance(d, dict) or d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return None
    content = (d.get("message") or {}).get("content")
    if isinstance(content, list) and any(
            isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    return d


def scan_transcripts(claude_dir: str) -> dict[str, int]:
    """XP per working folder, from `<claude_dir>/projects/*/*.jsonl`. A turn runs from a
    prompt to the last entry before the next one."""
    out: dict[str, int] = {}
    for path in glob.glob(os.path.join(claude_dir, "projects", "*", "*.jsonl")):
        cwd, start, last = "", None, None

        def close():
            if cwd and start is not None:
                out[cwd] = out.get(cwd, 0) + turn_xp((last or start) - start)

        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = _TIMESTAMP.search(line)
                    at = _when(m.group(1)) if m else None
                    d = _is_prompt(line)
                    if d is not None and at is not None:
                        close()
                        cwd, start, last = str(d.get("cwd") or ""), at, at
                    elif at is not None:
                        last = at
            close()
        except OSError:
            continue
    return out


def backfill(app, claude_dir: str = "") -> int:
    """Once per database: add what the transcripts on this machine show. Returns the XP
    added (0 when it already ran)."""
    from .projects import all_projects, project_of
    claude_dir = claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    with app.conn() as conn:
        if conn.execute("SELECT 1 FROM meta WHERE key = 'xp_backfill'").fetchone():
            return 0
    found = scan_transcripts(claude_dir)
    total = 0
    with app.conn() as conn:
        # Checked again: two servers starting on one database must not both add it.
        if conn.execute("SELECT 1 FROM meta WHERE key = 'xp_backfill'").fetchone():
            return 0
        projects = all_projects(conn)
        for cwd, amount in found.items():
            p = project_of(cwd, app.config.machine, projects)
            if p:
                award(conn, p["id"], amount)
                total += amount
        conn.execute("INSERT INTO meta (key, value) VALUES ('xp_backfill', ?)", (str(total),))
        conn.commit()
    return total


def backfill_in_background(app) -> None:
    def run():
        try:
            backfill(app, app.config.claude_dir)
        except Exception as e:  # noqa: BLE001 -- levels are not worth a server that will not start
            print(f"[party] xp backfill failed: {e}", flush=True)

    threading.Thread(target=run, daemon=True, name="xp-backfill").start()
