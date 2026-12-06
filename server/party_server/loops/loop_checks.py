"""Check scripts: the scheduled, model-free trigger of a loop (2026-11-24).

The user: "I don't want to have cron jobs in Party. They should all be loops, and they
should all use the same infrastructure and architecture." He chose this shape: a loop
keeps CHECK SCRIPTS in its folder, each with its own schedule. Party runs them with no
model; when one fires, it files an item for that loop exactly as a webhook does
(inbox_items.loop_id), and an "On events only" loop wakes with what it printed, looks into
it and tells the user through its notification settings. A quiet check costs nothing.

A CHECK IS A FILE, `.party/loops/<slug>/checks/<name>.sh|.py` (or any executable), whose
first lines say how it runs, in comments:

    # schedule: 23 * * * *        cron's five fields, Eastern time (required)
    # fire: exit                  exit (default: exit 10 fires), output (prints anything),
    #                             match <regex>, change (output differs), always
    # timeout: 300                seconds (default 300)

It runs in the loop's run directory on the loop's machine, with GUS_LOOP_DIR,
GUS_RUN_DIR, GUS_LOOP_ID and GUS_LOOP_NAME set, like a setup script. The verdict is the
cron jobs' (`cronjobs.judge`): alert, quiet, or failed (a non-zero exit, a timeout).
An alert files an item every time (one open item per distinct output, not a pile);
a failure files one when the check BREAKS, not on every failing run after.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import shlex
import subprocess
import threading
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException

from .goals import _ssh_argv
from . import cronjobs
from . import loopdir

router = APIRouter()
_db = None

DIR = "checks"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
OUT_KEEP = 20000
RUNS_KEEP = 30
DEFAULT_TIMEOUT = 300
REFRESH_EVERY = 300  # seconds between rescans of every loop's checks/ folder
_MARK = "__LOOPLAND_CHECK__"
_running: set[tuple[str, str]] = set()
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS loop_checks (
    loop_id   TEXT NOT NULL,
    name      TEXT NOT NULL,
    file      TEXT NOT NULL,
    schedule  TEXT NOT NULL DEFAULT '',
    fire      TEXT NOT NULL DEFAULT 'exit',
    pattern   TEXT NOT NULL DEFAULT '',
    timeout_s INTEGER NOT NULL DEFAULT 300,
    problem   TEXT NOT NULL DEFAULT '',
    seen_at   REAL NOT NULL,
    PRIMARY KEY (loop_id, name)
);
CREATE TABLE IF NOT EXISTS check_runs (
    id          TEXT PRIMARY KEY,
    loop_id     TEXT NOT NULL,
    name        TEXT NOT NULL,
    started_at  REAL NOT NULL,
    finished_at REAL,
    exit_code   INTEGER,
    verdict     TEXT NOT NULL DEFAULT '',
    reason      TEXT NOT NULL DEFAULT '',
    output      TEXT NOT NULL DEFAULT '',
    item_id     TEXT,
    manual      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS check_runs_by ON check_runs (loop_id, name, started_at);
"""


def configure(db, start: bool = True) -> None:
    global _db
    _db = db
    with closing(_db()) as conn:
        conn.executescript(SCHEMA)
        conn.commit()
    if start:
        start_clock()


def start_clock() -> None:
    threading.Thread(target=_clock, daemon=True, name="loop-checks").start()


# ------------------------------------------------------------------ reading the folder

def parse_header(text: str) -> dict:
    """The `# key: value` lines among a check's first 25 lines."""
    out = {}
    for line in text.splitlines()[:25]:
        m = re.match(r"\s*#\s*(schedule|fire|timeout)\s*:\s*(.+?)\s*$", line, re.I)
        if m:
            out.setdefault(m.group(1).lower(), m.group(2))
    return out


def spec(name: str, file: str, text: str) -> dict:
    """A check's settings from its header, with `problem` saying what is wrong, if
    anything (a check with a problem is listed but never run)."""
    h = parse_header(text)
    parts = (h.get("fire") or "exit").strip().split(None, 1)
    fire, pattern = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
    problem = ""
    schedule = (h.get("schedule") or "").strip()
    if not schedule:
        problem = "no `# schedule:` line"
    else:
        try:
            cronjobs.parse_schedule(schedule)
        except Exception as exc:  # noqa: BLE001
            problem = "bad schedule: %s" % exc
    if fire not in ("exit", "output", "match", "change", "always"):
        problem = problem or "unknown fire rule %r" % fire
    if fire == "match":
        try:
            re.compile(pattern.strip())
        except re.error as exc:
            problem = problem or "bad pattern: %s" % exc
    try:
        timeout_s = max(5, min(int(h.get("timeout") or DEFAULT_TIMEOUT), 7200))
    except ValueError:
        timeout_s = DEFAULT_TIMEOUT
    return {"name": name, "file": file, "schedule": schedule, "fire": fire,
            "pattern": pattern.strip() if fire == "match" else "", "timeout_s": timeout_s,
            "problem": problem}


def _place(conn, loop):
    from . import loops
    project = loops._project_of(conn, loop) if loop["project_id"] else None
    m, wd = loops.loop_where(conn, loop, project)
    return m, wd, loopdir.rel(loopdir.slug_for(conn, loop))


def scan(loop_id: str) -> list[dict]:
    """Read the loop's checks/ folder and store what is there. Returns the specs."""
    from . import loops
    with closing(_db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        m, wd, rel = _place(conn, loop)
    d = shlex.quote(rel + "/" + DIR)
    script = (f"cd {shlex.quote(wd)} 2>/dev/null || exit 9; [ -d {d} ] || exit 0; "
              f"for f in {d}/*; do [ -f \"$f\" ] || continue; "
              f"echo \"{_MARK} ${{f##*/}}\"; head -n 25 \"$f\"; echo; done")
    try:
        pr = subprocess.run(_ssh_argv(m, script), capture_output=True, text=True,
                            timeout=30, errors="replace")
    except subprocess.TimeoutExpired:
        return stored(loop_id)
    if pr.returncode == 9:
        return stored(loop_id)
    found = []
    for chunk in (pr.stdout or "").split(_MARK + " ")[1:]:
        file, _, text = chunk.partition("\n")
        file = file.strip()
        name = re.sub(r"\.(sh|py)$", "", file)
        if not NAME_RE.match(name) or file.endswith((".md", ".txt", ".json")):
            continue
        found.append(spec(name, file, text))
    now = time.time()
    with closing(_db()) as conn:
        conn.execute("DELETE FROM loop_checks WHERE loop_id = ?", (loop_id,))
        for s in found:
            conn.execute("INSERT INTO loop_checks (loop_id, name, file, schedule, fire, "
                         "pattern, timeout_s, problem, seen_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (loop_id, s["name"], s["file"], s["schedule"], s["fire"],
                          s["pattern"], s["timeout_s"], s["problem"], now))
        conn.commit()
    return found


def stored(loop_id: str) -> list[dict]:
    with closing(_db()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM loop_checks WHERE loop_id = ? ORDER BY name", (loop_id,))]


def _scan_all() -> None:
    with closing(_db()) as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM loops WHERE enabled = 1 AND archived_at IS NULL "
            "AND project_id IS NOT NULL")]
    for lid in ids:
        try:
            scan(lid)
        except Exception:  # noqa: BLE001 -- one unreachable folder must not stop the rest
            pass


# ------------------------------------------------------------------ running one

def _job(check: dict, loop_name: str) -> dict:
    """The shape `cronjobs.judge` and `alert_subject` read."""
    return {"name": "%s (%s)" % (check["name"], loop_name), "trigger": check["fire"],
            "pattern": check["pattern"], "timeout_s": check["timeout_s"]}


def execute(machine, wd: str, rel: str, check: dict, loop) -> tuple[int | None, str, bool]:
    """(exit code, output, timed out). Runs like a setup script, under `timeout`."""
    f = shlex.quote(rel + "/" + DIR + "/" + check["file"])
    t = int(check["timeout_s"])
    script = (f"cd {shlex.quote(wd)} 2>/dev/null || exit 9; "
              f"export GUS_RUN_DIR=\"$PWD\" GUS_LOOP_DIR=\"$PWD/{rel}\"; "
              f"export GUS_LOOP_ID={shlex.quote(loop['id'])} "
              f"GUS_LOOP_NAME={shlex.quote(loop['name'] or '')}; "
              f"if [ -x {f} ]; then cmd={f}; else case {f} in *.py) cmd=\"python3 {f}\";; "
              f"*) cmd=\"bash {f}\";; esac; fi; "
              f"timeout {t} $cmd </dev/null 2>&1")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True, text=True,
                            timeout=t + 60, errors="replace")
    except subprocess.TimeoutExpired:
        return None, "stopped after %d s" % t, True
    out = (pr.stdout or "")[-OUT_KEEP:]
    if pr.returncode == 124:
        return 124, out, True
    return pr.returncode, out, False


def run_check(loop_id: str, name: str, manual: bool = False) -> dict | None:
    """Run one check, record it, and file an item for the loop when it fires. Returns
    the run, or None when that check is already running."""
    from . import loops
    key = (loop_id, name)
    with _lock:
        if key in _running:
            return None
        _running.add(key)
    try:
        with closing(_db()) as conn:
            loop = loops.loop_or_404(conn, loop_id)
            check = conn.execute("SELECT * FROM loop_checks WHERE loop_id = ? AND name = ?",
                                 (loop_id, name)).fetchone()
            if not check:
                raise HTTPException(404, "no such check")
            check = dict(check)
            m, wd, rel = _place(conn, loop)
            prev = conn.execute("SELECT * FROM check_runs WHERE loop_id = ? AND name = ? "
                                "AND finished_at IS NOT NULL ORDER BY started_at DESC "
                                "LIMIT 1", key).fetchone()
            # The baseline for `change` is the last run that worked, alert or not: against
            # the last QUIET one, a check that fired once fired again every run after it
            # (serving-drift, 2026-11-28: 10:00 and 10:15 alerted on the same output).
            good = conn.execute("SELECT output FROM check_runs WHERE loop_id = ? AND "
                                "name = ? AND verdict IN ('quiet', 'alert') "
                                "ORDER BY started_at DESC LIMIT 1", key).fetchone()
            rid = uuid.uuid4().hex
            conn.execute("INSERT INTO check_runs (id, loop_id, name, started_at, manual) "
                         "VALUES (?,?,?,?,?)", (rid, loop_id, name, time.time(),
                                                1 if manual else 0))
            conn.commit()
        code, out, timed_out = execute(m, wd, rel, check, loop)
        job = _job(check, loop["name"] or "loop")
        verdict, reason = cronjobs.judge(job, code, out, timed_out,
                                         good["output"] if good else None)
        was_failing = bool(prev and prev["verdict"] == "failed")
        item_id = None
        # An alert always reaches the loop; a failure only when the check breaks.
        if verdict == "alert" or (verdict == "failed" and not was_failing):
            item_id = _file(loop, check, verdict, reason, out)
        with closing(_db()) as conn:
            conn.execute("UPDATE check_runs SET finished_at = ?, exit_code = ?, verdict = ?, "
                         "reason = ?, output = ?, item_id = ? WHERE id = ?",
                         (time.time(), code, verdict, reason, out, item_id, rid))
            conn.execute("DELETE FROM check_runs WHERE loop_id = ? AND name = ? AND id NOT "
                         "IN (SELECT id FROM check_runs WHERE loop_id = ? AND name = ? "
                         "ORDER BY started_at DESC LIMIT ?)",
                         (loop_id, name, loop_id, name, RUNS_KEEP))
            conn.commit()
            row = conn.execute("SELECT * FROM check_runs WHERE id = ?", (rid,)).fetchone()
        return dict(row)
    finally:
        with _lock:
            _running.discard(key)


def _file(loop, check: dict, verdict: str, reason: str, output: str) -> str:
    """File what the check found as an item for this loop, and wake it. The same output
    while an earlier item about it is still open is that item again, not a new one."""
    from . import inbox
    text = output.strip()
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), reason)
    subject = ("%s failed: %s" % (check["name"], reason) if verdict == "failed"
               else "%s: %s" % (check["name"], first))[:200]
    body = "Check `%s` (%s) %s: %s.\n\n%s" % (
        check["name"], check["schedule"], "FAILED" if verdict == "failed" else "fired",
        reason, text or "(no output)")
    fp = "check:%s:%s:%s" % (loop["id"], check["name"],
                             hashlib.sha1((verdict + text).encode()).hexdigest()[:16])
    now = time.time()
    with closing(_db()) as conn:
        # Stored as fp + ":<suffix>" (fingerprints are unique per account), so the same
        # output can be filed again once the earlier item is closed.
        old = conn.execute("SELECT id FROM inbox_items WHERE account_id = 'check' AND "
                           "fingerprint LIKE ? AND state = 'open'", (fp + ":%",)).fetchone()
        if old:
            conn.execute("UPDATE inbox_items SET seen = seen + 1, last_seen = ? WHERE id = ?",
                         (now, old["id"]))
            conn.commit()
            return old["id"]
        iid = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO inbox_items (id, account_id, fingerprint, sender, sender_name, "
            "  subject, body, received_at, project_id, state, seen, first_seen, last_seen, "
            "  verified, loop_id) VALUES (?, 'check', ?, ?, ?, ?, ?, ?, ?, 'open', 1, ?, ?, "
            "  1, ?)",
            (iid, fp + ":" + uuid.uuid4().hex[:6], "check:" + check["name"],
             "Check: %s" % check["name"], subject, body[:OUT_KEEP], now, loop["project_id"],
             now, now, loop["id"]))
        conn.commit()
    inbox.arrived_for_loop(loop["id"])
    return iid


# ------------------------------------------------------------------ the clock

def due(schedule: str, minute: datetime.datetime) -> bool:
    """Whether the schedule fires on this minute (local time)."""
    try:
        return cronjobs.next_fire(schedule, minute - datetime.timedelta(minutes=1)) == minute
    except Exception:  # noqa: BLE001
        return False


def tick(now: datetime.datetime | None = None) -> list[tuple[str, str]]:
    """Start every check due this minute, each on a thread. Returns what was started."""
    minute = (now or datetime.datetime.now()).replace(second=0, microsecond=0)
    with closing(_db()) as conn:
        rows = conn.execute(
            "SELECT c.loop_id, c.name, c.schedule FROM loop_checks c JOIN loops l ON "
            "l.id = c.loop_id WHERE c.problem = '' AND l.enabled = 1 AND "
            "l.archived_at IS NULL").fetchall()
    started = []
    for r in rows:
        if due(r["schedule"], minute):
            started.append((r["loop_id"], r["name"]))
            threading.Thread(target=_safe_run, args=(r["loop_id"], r["name"]),
                             daemon=True).start()
    return started


def _safe_run(loop_id: str, name: str, manual: bool = False) -> None:
    try:
        run_check(loop_id, name, manual)
    except Exception:  # noqa: BLE001 -- a broken check must not stop the clock
        pass


def _clock() -> None:
    last_scan, last_minute = 0.0, None
    while True:
        now = datetime.datetime.now()
        if time.time() - last_scan > REFRESH_EVERY:
            _scan_all()
            last_scan = time.time()
        minute = now.replace(second=0, microsecond=0)
        if minute != last_minute:
            last_minute = minute
            try:
                tick(minute)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(max(1.0, 60 - datetime.datetime.now().second + 0.5))


# ------------------------------------------------------------------ the API

def _out(conn, loop_id: str, c: dict) -> dict:
    last = conn.execute("SELECT * FROM check_runs WHERE loop_id = ? AND name = ? "
                        "ORDER BY started_at DESC LIMIT 1", (loop_id, c["name"])).fetchone()
    nxt = None
    if not c["problem"]:
        at = cronjobs.next_fire(c["schedule"], datetime.datetime.now())
        nxt = cronjobs._epoch(at) if at else None
    return {k: c[k] for k in ("name", "file", "schedule", "fire", "pattern", "timeout_s",
                              "problem")} | {
        "next_run": nxt, "last_run": dict(last) if last else None,
        "running": (loop_id, c["name"]) in _running}


@router.get("/loops/{loop_id}/checks")
def list_checks(loop_id: str):
    """The loop's checks, read fresh from its folder, with each one's last run."""
    found = scan(loop_id)
    with closing(_db()) as conn:
        return [_out(conn, loop_id, c) for c in found]


@router.post("/loops/{loop_id}/checks/{name}/run")
def run_now(loop_id: str, name: str):
    """Run a check now, in the background (it may take a while)."""
    scan(loop_id)
    if not any(c["name"] == name for c in stored(loop_id)):
        raise HTTPException(404, "no such check")
    threading.Thread(target=_safe_run, args=(loop_id, name, True), daemon=True).start()
    return {"ok": True}


@router.get("/loops/{loop_id}/checks/{name}/runs")
def check_runs(loop_id: str, name: str, limit: int = 30):
    with closing(_db()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM check_runs WHERE loop_id = ? AND name = ? ORDER BY started_at "
            "DESC LIMIT ?", (loop_id, name, max(1, min(limit, 100))))]
