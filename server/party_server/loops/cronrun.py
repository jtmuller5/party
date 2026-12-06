#!/usr/bin/env python3
"""Run one cron job: what a line in the Party block of the crontab calls.

    cronrun.py <job id>            # from cron: skipped when the job is switched off
    cronrun.py <job id> --manual   # "Run now" in the app: runs a switched-off job too

It runs the job's command, records the run in `cron_runs`, decides whether the run is
worth an alert (`cronjobs.judge`), and sends one. It opens the database itself and needs
no server, so a job still runs and still mails while Party is down or restarting.

One run of a job at a time. A job still going when its next tick arrives is skipped, not
stacked: a sweep that takes four minutes on an every-minute schedule would otherwise
pile up until the box fell over.
"""
import argparse
import contextlib
import datetime
import fcntl
import os
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import cronjobs
from . import mailout
from . import sendmail

DB_PATH = Path(os.environ.get("PARTY_DB") or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "party" / "party.db")


def log(text: str) -> None:
    print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {text}", flush=True)


@contextlib.contextmanager
def connect():
    """One short transaction: committed and closed on the way out."""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def execute(job: dict) -> tuple[int | None, str, bool]:
    """(exit code, output, timed out). stderr is folded into stdout, in order."""
    env = {**os.environ, "PATH": cronjobs.CRON_PATH, "GUS_CRON_JOB": job["id"],
           "GUS_CRON_ALERT_EXIT": str(cronjobs.ALERT_EXIT)}
    # The runner's own database override must not leak into a job that calls Party tools.
    env.pop("GUS_DB", None)
    cwd = Path(job["workdir"]).expanduser() if job["workdir"] else Path.home()
    try:
        proc = subprocess.Popen(["/bin/bash", "-c", job["command"]], cwd=cwd, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, errors="replace",
                                start_new_session=True)
    except OSError as e:
        return 127, f"could not start: {e}", False
    try:
        output, _ = proc.communicate(timeout=job["timeout_s"])
        return proc.returncode, output, False
    except subprocess.TimeoutExpired:
        # The whole group: the command is a shell line, and killing bash alone would
        # leave whatever it started holding the pipe open.
        os.killpg(proc.pid, signal.SIGKILL)
        output, _ = proc.communicate()
        return None, output, True


def run(job_id: str, manual: bool, send=mailout.send_mail) -> int:
    with connect() as conn:
        row = conn.execute("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        log(f"{job_id}: no such job. Its crontab line is stale")
        return 0
    job = dict(row)
    if not job["enabled"] and not manual:
        log(f"{job['name']}: switched off, skipped")
        return 0

    with open(f"/tmp/gus-cron-{job_id}.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log(f"{job['name']}: the last run is still going, skipped")
            return 0
        return _locked_run(job, manual, send)


def _locked_run(job: dict, manual: bool, send) -> int:
    job_id = job["id"]
    run_id, started = uuid.uuid4().hex, time.time()
    with connect() as conn:
        # A row left unfinished by a runner that was killed would read as running forever.
        conn.execute("UPDATE cron_runs SET finished_at = ?, verdict = 'failed', "
                     "reason = 'the runner was killed' "
                     "WHERE job_id = ? AND finished_at IS NULL", (started, job_id))
        previous = conn.execute(
            "SELECT verdict FROM cron_runs WHERE job_id = ? ORDER BY started_at DESC "
            "LIMIT 1", (job_id,)).fetchone()
        good = conn.execute(
            "SELECT output FROM cron_runs WHERE job_id = ? AND verdict != 'failed' "
            "ORDER BY started_at DESC LIMIT 1", (job_id,)).fetchone()
        conn.execute("INSERT INTO cron_runs (id, job_id, started_at, manual) "
                     "VALUES (?, ?, ?, ?)", (run_id, job_id, started, int(manual)))

    exit_code, output, timed_out = execute(job)
    output = output[-cronjobs.OUTPUT_KEEP:]
    verdict, reason = cronjobs.judge(job, exit_code, output, timed_out,
                                     good["output"] if good else None)
    was_failing = bool(previous and previous["verdict"] == "failed")
    subject = cronjobs.alert_subject(job, verdict, reason, output, was_failing)

    mail_error = ""
    if subject and job["notify_email"]:
        body = output.strip() or reason
        mail_error = send(sendmail.default_to().split(","), subject, body) or ""

    with connect() as conn:
        conn.execute(
            "UPDATE cron_runs SET finished_at = ?, exit_code = ?, verdict = ?, "
            "reason = ?, output = ?, alert = ?, mail_error = ? WHERE id = ?",
            (time.time(), exit_code, verdict, reason, output, subject, mail_error, run_id))
        if subject:
            cronjobs.phone_alert(conn, job, subject, output.strip() or reason,
                                 ok=verdict != "failed")
        conn.execute(
            "DELETE FROM cron_runs WHERE job_id = ? AND id NOT IN (SELECT id FROM "
            "cron_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT ?)",
            (job_id, job_id, cronjobs.RUNS_KEEP))
    log(f"{job['name']}: {verdict} ({reason})" + (f", alerted: {subject}" if subject else "")
        + (f", MAIL FAILED: {mail_error}" if mail_error else ""))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--manual", action="store_true")
    args = ap.parse_args()
    return run(args.job_id, args.manual)


if __name__ == "__main__":
    raise SystemExit(main())
