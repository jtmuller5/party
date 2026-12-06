#!/usr/bin/env python3
"""NO LONGER SERVED (2026-11-24, the user: "I don't want to have cron jobs in Party. They
should all be loops"). Its routes are not mounted and the jobs were moved to loops with
check scripts (loop_checks.py), which use this file's schedule parser, `next_fire` and
`judge`. The text below describes the cron jobs as they were.

Cron jobs: scripts on chonky that the app schedules, and that alert only on a trigger.

Asked 2026-10-07. The Cloud spend watch was a LOOP: every three hours a model was
started to run four commands and decide whether to send an email. `billing.py watch`
already makes that decision itself. A loop is for work that needs judgement; this is for
work a script can do, where the only question is whether to tell the user.

A job is a shell command, a cron schedule, and a TRIGGER that says when a run is worth an
alert. Each job is written by hand and differs from the next, so the command is free
text and the trigger is the one thing they share.

WHO RUNS IT. The user crontab, not this server. The enabled jobs are written into one
marked block of the crontab, each line calling `cronrun.py <id>`. A job therefore runs
whether or not Party is up, and `crontab -l` still shows everything scheduled on the box,
which is where the user looks. The block is rewritten ONLY when a job is created, edited or
deleted, never at start-up: the restart watcher imports this tree against an empty
scratch database, and a sync from there would delete every job from the real crontab.

THE TRIGGERS (`TRIGGERS` below). A non-zero exit or a timeout is a FAILURE under every
trigger, and a failure alerts twice: once when the job breaks and once when it works
again. A job that stays broken does not mail every tick.

  exit     the script decides: exit 10 alerts with its output as the message, 0 is quiet
  output   alert when it prints anything
  match    alert when the output matches a regular expression
  change   alert when the output differs from the last good run's
  always   alert on every run

WHERE AN ALERT GOES. Mail (`mailout.send_mail`, the house format) and the phone, each a
switch on the job. The phone has no push channel, so its watcher polls
`/cron/alerts?since=` exactly as it polls `/updates`.
"""
import datetime
import os
import re
import subprocess
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

ROOT = Path(__file__).resolve().parent
RUNNER = ROOT / "cronrun.py"
PYTHON = ROOT / ".venv" / "bin" / "python3"
LOG = ROOT / "cron-jobs.log"
CRONTAB_BACKUP = ROOT / "crontab.bak"

# The house PATH for a cron line: cron's own misses ~/.local/bin, where uv and claude are.
CRON_PATH = (str(Path.home() / ".local" / "bin") + ":/usr/local/sbin:/usr/local/bin:"
             "/usr/sbin:/usr/bin:/sbin:/bin")
BLOCK_BEGIN = "# >>> gus cron jobs: managed by the Party app, edits here are overwritten >>>"
BLOCK_END = "# <<< gus cron jobs <<<"

TRIGGERS = ("exit", "output", "match", "change", "always")
# The exit code a script uses to say "tell the user". Not 1 or 2, which a crash produces.
ALERT_EXIT = 10
NAME_MAX = 80
COMMAND_MAX = 4000
OUTPUT_KEEP = 8000
RUNS_KEEP = 200
TIMEOUT_DEFAULT = 600
TIMEOUT_MAX = 6 * 3600

_db = None
_read_crontab = None
_write_crontab = None


def configure(db, read_crontab=None, write_crontab=None):
    """`read_crontab`/`write_crontab` are for tests, which must never touch the real one."""
    global _db, _read_crontab, _write_crontab
    _db = db
    _read_crontab = read_crontab or _system_read
    _write_crontab = write_crontab or _system_write


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS cron_jobs (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        -- Five cron fields, in the machine's own timezone (America/New_York).
        schedule     TEXT NOT NULL,
        -- One shell line, run by bash in `workdir`. Lives here, not in the crontab, so
        -- a `%` or a quote in it is never read by cron.
        command      TEXT NOT NULL,
        workdir      TEXT NOT NULL DEFAULT '',
        enabled      INTEGER NOT NULL DEFAULT 1,
        trigger      TEXT NOT NULL DEFAULT 'exit',
        -- The regular expression, for trigger = 'match' only.
        pattern      TEXT NOT NULL DEFAULT '',
        notify_email INTEGER NOT NULL DEFAULT 1,
        notify_phone INTEGER NOT NULL DEFAULT 1,
        timeout_s    INTEGER NOT NULL DEFAULT 600,
        created_at   REAL NOT NULL,
        updated_at   REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS cron_runs (
        id          TEXT PRIMARY KEY,
        job_id      TEXT NOT NULL,
        started_at  REAL NOT NULL,
        -- NULL while it runs.
        finished_at REAL,
        exit_code   INTEGER,
        -- quiet | alert | failed, and one line saying why.
        verdict     TEXT NOT NULL DEFAULT '',
        reason      TEXT NOT NULL DEFAULT '',
        -- The tail of stdout and stderr together.
        output      TEXT NOT NULL DEFAULT '',
        -- '' when nothing was sent, else the subject that was.
        alert       TEXT NOT NULL DEFAULT '',
        mail_error  TEXT NOT NULL DEFAULT '',
        manual      INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS cron_runs_job ON cron_runs(job_id, started_at DESC);
    CREATE INDEX IF NOT EXISTS cron_runs_alert ON cron_runs(finished_at) WHERE alert != '';
    """)


# ------------------------------------------------------------------ the schedule

# (name, lowest, highest) for the five fields. Day of week takes 0-7; both ends are Sunday.
_FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31),
           ("month", 1, 12), ("day of week", 0, 7))


def _field(text: str, name: str, low: int, high: int) -> set[int]:
    """One cron field as the set of values it allows. Raises ValueError saying why not."""
    values = set()
    for part in text.split(","):
        body, _, step = part.partition("/")
        if "/" in part and not step.isdigit() or step == "0":
            raise ValueError(f'{name}: "{part}" has a bad step')
        if body == "*":
            first, last = low, high
        elif "-" in body:
            a, _, b = body.partition("-")
            if not (a.isdigit() and b.isdigit()):
                raise ValueError(f'{name}: "{part}" is not a range of numbers')
            first, last = int(a), int(b)
        elif body.isdigit():
            first = int(body)
            # "5/15" means from 5 to the end, every 15.
            last = high if step else first
        else:
            raise ValueError(f'{name}: "{part}" is not a number, a range or *')
        if first < low or last > high or first > last:
            raise ValueError(f"{name}: {part} is outside {low}-{high}")
        values.update(range(first, last + 1, int(step) if step else 1))
    return values


def parse_schedule(text: str) -> tuple[str, list[set[int]]]:
    """The schedule with its spacing tidied, and each field's allowed values."""
    parts = (text or "").split()
    if len(parts) != 5:
        raise ValueError("a schedule is five fields: minute hour day-of-month month "
                         'day-of-week, e.g. "0 */3 * * *"')
    fields = [_field(p, *f) for p, f in zip(parts, _FIELDS)]
    # 7 is Sunday too.
    if 7 in fields[4]:
        fields[4] = (fields[4] - {7}) | {0}
    return " ".join(parts), fields


def next_fire(schedule: str, after: datetime.datetime) -> datetime.datetime | None:
    """The first minute after `after` the schedule fires on, local time."""
    parts = schedule.split()
    minutes, hours, doms, months, dows = parse_schedule(schedule)[1]
    dom_any, dow_any = parts[2] == "*", parts[4] == "*"
    start = after.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    # Four years covers "0 0 29 2 *".
    for offset in range(366 * 4 + 1):
        day = start.date() + datetime.timedelta(days=offset)
        if day.month not in months:
            continue
        dom_ok = day.day in doms
        dow_ok = (day.weekday() + 1) % 7 in dows
        # cron's own rule: with both restricted, either one matching is enough.
        if not (dom_ok and dow_ok if dom_any or dow_any else dom_ok or dow_ok):
            continue
        for hour in sorted(hours):
            for minute in sorted(minutes):
                at = datetime.datetime(day.year, day.month, day.day, hour, minute)
                if at >= start:
                    return at
    return None


# ------------------------------------------------------------------ a job nobody calls

# The runner is the only writer of `cron_runs`, so a job cron has stopped calling (its
# crontab line lost, cron down) writes nothing and would be silent. `cronwatch.py` asks
# this of every job and records the answer as a failed run, which alerts like any other.
MISSED = "cron did not call it"
MISSED_GRACE = 120


def _epoch(at: datetime.datetime) -> float:
    """A naive local time as epoch seconds, the LATER reading when the clock makes it
    ambiguous.

    `next_fire` works in naive local time, and `.timestamp()` on a naive time reads it
    with `fold=0`. In the hour the clock falls back (01:00-02:00 on the first Sunday of
    November) that is the summer reading, an hour before the same wall-clock minute in
    winter. On 2026-11-01 every job cron calls each minute or five was therefore due
    "an hour ago" all through the repeated hour, and cronwatch recorded and mailed
    ~20 false "is not running" alarms. The later reading can only make an alarm an hour
    late, once a year; the earlier one makes it wrong. A minute skipped in spring has no
    reading of its own and comes out the same way.
    """
    return max(at.replace(fold=0).timestamp(), at.replace(fold=1).timestamp())


def missed(conn, job: dict, now: float) -> str:
    """Why this job counts as not being called, or '' when it is on time.

    Two of its scheduled times have passed with no run from cron. One is not enough: a
    run still going when the next tick arrives is skipped by design.
    """
    if not job["enabled"]:
        return ""
    last = conn.execute("SELECT * FROM cron_runs WHERE job_id = ? AND manual = 0 "
                        "ORDER BY started_at DESC LIMIT 1", (job["id"],)).fetchone()
    since = job["updated_at"]
    if last:
        if last["finished_at"] is None and last["started_at"] + job["timeout_s"] + 60 > now:
            return ""
        # Said once. The next run cron does make reports the recovery.
        if last["reason"].startswith(MISSED):
            return ""
        since = max(since, last["started_at"])
    due = datetime.datetime.fromtimestamp(since)
    for _ in range(2):
        due = next_fire(job["schedule"], due)
        if due is None or _epoch(due) + MISSED_GRACE > now:
            return ""
    return (f"{MISSED}: nothing since {datetime.datetime.fromtimestamp(since):%a %H:%M}, "
            f"and it was due twice by {due:%a %H:%M}")


# --------------------------------------------------------------------- the verdict

def judge(job: dict, exit_code: int | None, output: str, timed_out: bool,
          last_good_output: str | None) -> tuple[str, str]:
    """(verdict, reason) for one finished run. `last_good_output` is None on a first run."""
    if timed_out:
        return "failed", f"timed out after {job['timeout_s']}s"
    trigger = job["trigger"]
    if trigger == "exit":
        if exit_code == ALERT_EXIT:
            return "alert", f"the script exited {ALERT_EXIT}"
        if exit_code != 0:
            return "failed", f"exit code {exit_code}"
        return "quiet", "exit code 0"
    if exit_code != 0:
        return "failed", f"exit code {exit_code}"
    text = output.strip()
    if trigger == "output":
        return ("alert", "it printed output") if text else ("quiet", "no output")
    if trigger == "match":
        hit = re.search(job["pattern"], output, re.MULTILINE)
        if hit:
            return "alert", f"output matched /{job['pattern']}/"
        return "quiet", f"no match for /{job['pattern']}/"
    if trigger == "change":
        if last_good_output is None:
            return "quiet", "first run, nothing to compare with"
        if text != last_good_output.strip():
            return "alert", "the output changed"
        return "quiet", "the output is unchanged"
    return "alert", "it alerts on every run"


def alert_subject(job: dict, verdict: str, reason: str, output: str,
                  was_failing: bool) -> str:
    """The subject to send, or '' when this run is not worth one."""
    name = job["name"]
    if verdict == "failed":
        # Once when it breaks. A job that stays broken says nothing more until it heals.
        return "" if was_failing else f"{name} failed: {reason}"
    if verdict == "alert":
        first = next((ln.strip() for ln in output.splitlines() if ln.strip()), reason)
        return f"{name}: {first}"[:160]
    return f"{name} recovered" if was_failing else ""


# --------------------------------------------------------------------- the crontab

def _system_read() -> str:
    p = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    if p.returncode == 0:
        return p.stdout
    if "no crontab for" in p.stderr:
        return ""
    raise RuntimeError(f"crontab -l failed: {p.stderr.strip()}")


def _system_write(text: str) -> None:
    # A scratch database (the restart watcher's import check, a test that forgot to
    # inject) holds none of the real jobs. Writing from it would unschedule them all.
    if os.environ.get("GUS_DB"):
        raise RuntimeError("refusing to write the crontab from a scratch database")
    p = subprocess.run(["crontab", "-"], input=text, capture_output=True, text=True,
                       timeout=20)
    if p.returncode != 0:
        raise RuntimeError(f"crontab - failed: {p.stderr.strip()}")


def cron_block(jobs: list[dict]) -> str:
    """The managed block for these jobs, or '' when none is enabled."""
    lines = []
    for job in sorted(jobs, key=lambda j: j["name"].lower()):
        if not job["enabled"]:
            continue
        lines.append("# " + " ".join(job["name"].split()))
        lines.append(f"{job['schedule']} PATH={CRON_PATH} {PYTHON} {RUNNER} {job['id']} "
                     f">> {LOG} 2>&1")
    if not lines:
        return ""
    return "\n".join([BLOCK_BEGIN, *lines, BLOCK_END]) + "\n"


def merge_crontab(current: str, block: str) -> str:
    """`current` with its managed block replaced by `block`. Everything else is kept."""
    kept, inside = [], False
    for line in current.splitlines():
        if line.strip() == BLOCK_BEGIN:
            inside = True
        elif line.strip() == BLOCK_END:
            inside = False
        elif not inside:
            kept.append(line)
    if inside:
        raise RuntimeError("the crontab has a Party block with no end marker. Fix it by "
                           "hand before changing a job")
    body = "\n".join(kept).rstrip("\n")
    if not block:
        return body + "\n" if body else ""
    return (body + "\n\n" if body else "") + block


def sync_crontab(conn) -> bool:
    """Write the enabled jobs into the crontab. True when it changed."""
    jobs = [dict(r) for r in conn.execute("SELECT * FROM cron_jobs")]
    current = _read_crontab()
    wanted = merge_crontab(current, cron_block(jobs))
    if wanted == current:
        return False
    if current and _write_crontab is _system_write:
        CRONTAB_BACKUP.write_text(current)
    _write_crontab(wanted)
    return True


# ------------------------------------------------------------------------- the API

class CronJobIn(BaseModel):
    name: str | None = None
    schedule: str | None = None
    command: str | None = None
    workdir: str | None = None
    enabled: bool | None = None
    trigger: str | None = None
    pattern: str | None = None
    notify_email: bool | None = None
    notify_phone: bool | None = None
    timeout_s: int | None = None


def _clean(body: CronJobIn, old: dict | None) -> dict:
    """The row this request describes, validated. `old` is the job being edited."""
    job = dict(old or {"workdir": "", "enabled": 1, "trigger": "exit", "pattern": "",
                       "notify_email": 1, "notify_phone": 1,
                       "timeout_s": TIMEOUT_DEFAULT})
    sent = body.model_dump(exclude_none=True)
    for key in ("enabled", "notify_email", "notify_phone"):
        if key in sent:
            sent[key] = int(sent[key])
    job.update(sent)

    job["name"] = " ".join((job.get("name") or "").split())
    if not job["name"]:
        raise HTTPException(400, "a job needs a name")
    if len(job["name"]) > NAME_MAX:
        raise HTTPException(400, f"the name must be {NAME_MAX} characters or under")
    job["command"] = (job.get("command") or "").strip()
    if not job["command"]:
        raise HTTPException(400, "a job needs a command")
    if len(job["command"]) > COMMAND_MAX:
        raise HTTPException(400, f"the command must be {COMMAND_MAX} characters or "
                                 "under. Put it in a script and call that")
    try:
        job["schedule"] = parse_schedule(job.get("schedule") or "")[0]
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    job["workdir"] = (job["workdir"] or "").strip()
    if job["workdir"] and not Path(job["workdir"]).expanduser().is_dir():
        raise HTTPException(400, f'{job["workdir"]} is not a folder on chonky')
    if job["trigger"] not in TRIGGERS:
        raise HTTPException(400, "trigger must be one of: " + ", ".join(TRIGGERS))
    job["pattern"] = job["pattern"] or ""
    if job["trigger"] == "match":
        if not job["pattern"]:
            raise HTTPException(400, 'the "match" trigger needs a pattern')
        try:
            re.compile(job["pattern"])
        except re.error as e:
            raise HTTPException(400, f"the pattern is not a regular expression: {e}"
                                ) from None
    if not 1 <= job["timeout_s"] <= TIMEOUT_MAX:
        raise HTTPException(400, f"the timeout must be 1 to {TIMEOUT_MAX} seconds")
    return job


def _run_out(row) -> dict:
    run = dict(row)
    run["manual"] = bool(run["manual"])
    return run


def _job_out(conn, row) -> dict:
    job = dict(row)
    for key in ("enabled", "notify_email", "notify_phone"):
        job[key] = bool(job[key])
    last = conn.execute("SELECT * FROM cron_runs WHERE job_id = ? "
                        "ORDER BY started_at DESC LIMIT 1", (job["id"],)).fetchone()
    job["last_run"] = _run_out(last) if last else None
    job["running"] = bool(last and last["finished_at"] is None)
    at = next_fire(job["schedule"], datetime.datetime.now()) if job["enabled"] else None
    job["next_run"] = _epoch(at) if at else None
    job["overdue"] = missed(conn, job, time.time())
    return job


def _get(conn, job_id: str):
    row = conn.execute("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such cron job")
    return row


def _sync_or_502(conn) -> None:
    """Sync after a change that is already in the transaction; undo it if cron refuses."""
    try:
        sync_crontab(conn)
    except Exception as e:  # noqa: BLE001 -- whatever crontab said, the job did not land
        conn.rollback()
        raise HTTPException(502, f"the crontab was not updated, so nothing was saved: {e}"
                            ) from None
    conn.commit()


def phone_alert(conn, job, subject: str, body: str, ok: bool) -> None:
    """Hand an alert to the Party app's notification watcher (2026-11-24: cron moved
    from the Party app to Party). A row in `loop_notifications`, which the watcher's
    held stream reads within seconds even from cron's own process; `loop_id` is
    "cron:<job id>", which the app opens as that job. Only for a job with phone alerts
    on; never raises, an alert's mail must not depend on it."""
    try:
        if not job["notify_phone"]:
            return
        text = " ".join((body or "").split())
        conn.execute(
            "INSERT INTO loop_notifications (loop_id, loop_name, chat_id, kind, ok, title, "
            "  body, created_at) VALUES (?, ?, NULL, 'cron', ?, ?, ?, ?)",
            ("cron:" + job["id"], job["name"], 1 if ok else 0, (subject or job["name"])[:120],
             text[:400], time.time()))
    except Exception:  # noqa: BLE001 -- no notifications table (a test), or locked
        pass


@router.get("/cron")
def list_cron_jobs():
    with closing(_db()) as conn:
        rows = conn.execute("SELECT * FROM cron_jobs ORDER BY name COLLATE NOCASE")
        return [_job_out(conn, r) for r in rows.fetchall()]


@router.post("/cron")
def create_cron_job(body: CronJobIn):
    job = _clean(body, None)
    now = time.time()
    job.update(id=uuid.uuid4().hex, created_at=now, updated_at=now)
    with closing(_db()) as conn:
        conn.execute(
            "INSERT INTO cron_jobs (id, name, schedule, command, workdir, enabled, "
            "trigger, pattern, notify_email, notify_phone, timeout_s, created_at, "
            "updated_at) VALUES (:id, :name, :schedule, :command, :workdir, :enabled, "
            ":trigger, :pattern, :notify_email, :notify_phone, :timeout_s, :created_at, "
            ":updated_at)", job)
        _sync_or_502(conn)
        return _job_out(conn, _get(conn, job["id"]))


# Declared before `/cron/{job_id}`, which would otherwise take "alerts" for an id.
@router.get("/cron/alerts")
def list_cron_alerts(since: float | None = None, limit: int = 20):
    """Alerts for the PHONE, newest first. `since` is exclusive, as `/updates` is."""
    with closing(_db()) as conn:
        rows = conn.execute(
            "SELECT r.id, r.job_id, j.name, r.alert, r.verdict, r.output, "
            "  r.finished_at AS created_at "
            "FROM cron_runs r JOIN cron_jobs j ON j.id = r.job_id "
            "WHERE r.alert != '' AND j.notify_phone = 1 AND r.finished_at > ? "
            "ORDER BY r.finished_at DESC LIMIT ?",
            (since or 0, max(1, min(100, limit)))).fetchall()
        return [dict(r) for r in rows]


@router.get("/cron/{job_id}")
def get_cron_job(job_id: str):
    with closing(_db()) as conn:
        return _job_out(conn, _get(conn, job_id))


@router.patch("/cron/{job_id}")
def patch_cron_job(job_id: str, body: CronJobIn):
    with closing(_db()) as conn:
        job = _clean(body, dict(_get(conn, job_id)))
        job["updated_at"] = time.time()
        conn.execute(
            "UPDATE cron_jobs SET name = :name, schedule = :schedule, command = :command, "
            "workdir = :workdir, enabled = :enabled, trigger = :trigger, "
            "pattern = :pattern, notify_email = :notify_email, "
            "notify_phone = :notify_phone, timeout_s = :timeout_s, "
            "updated_at = :updated_at WHERE id = :id", job)
        _sync_or_502(conn)
        return _job_out(conn, _get(conn, job_id))


@router.delete("/cron/{job_id}")
def delete_cron_job(job_id: str):
    with closing(_db()) as conn:
        _get(conn, job_id)
        conn.execute("DELETE FROM cron_jobs WHERE id = ?", (job_id,))
        conn.execute("DELETE FROM cron_runs WHERE job_id = ?", (job_id,))
        _sync_or_502(conn)
    return {"ok": True}


@router.get("/cron/{job_id}/runs")
def list_cron_runs(job_id: str, limit: int = 30):
    with closing(_db()) as conn:
        _get(conn, job_id)
        rows = conn.execute("SELECT * FROM cron_runs WHERE job_id = ? "
                            "ORDER BY started_at DESC LIMIT ?",
                            (job_id, max(1, min(RUNS_KEEP, limit)))).fetchall()
        return [_run_out(r) for r in rows]


@router.post("/cron/{job_id}/run")
def run_cron_job_now(job_id: str):
    """Run it now, outside its schedule. Judged and alerted exactly like a cron run."""
    with closing(_db()) as conn:
        _get(conn, job_id)
    with LOG.open("a") as log:
        subprocess.Popen([sys.executable, str(RUNNER), job_id, "--manual"], stdout=log,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True, env={**os.environ, "PATH": CRON_PATH})
    return {"started": True}
