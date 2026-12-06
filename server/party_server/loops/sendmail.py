#!/usr/bin/env python3
"""Send an email from a Party run. The one way a job or a loop reports out of band.

    sendmail.py "subject" "body"
    sendmail.py "subject" -                  # body on stdin, which is the usual way
    sendmail.py "subject" - --to a@b,c@d     # default is the user
    sendmail.py "subject" - --byline "curated by Party"   # sign it like a newsletter

A loop or a job ends in a chat transcript, which is right for work you go and read and
wrong for a report that should arrive whether or not you open the app. This is the second
exit, and it is deliberately a CLI rather than an endpoint: the thing that wants it is an
agent standing in a shell, and `curl` with a JSON body is a quoting trap where a here-doc
is not.

It is a THIN wrapper on `mailout.send_mail` — the same message shape, the same Gmail
credentials from `~/projects/inbox/.env`, one app password in the house. Nothing new about
mail is decided here.

BODY ON STDIN, never as an argv word, for exactly the reason the prompts are: a report
containing a `$`, a backtick or a quote is text, and a shell would read it as syntax.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

from . import mailout as sched

# The fallback, used only when the settings row has never been written and the database
# cannot be read. The real answer lives in `settings.default_email`, so changing the
# address is one switch on the Settings screen rather than an edit here.
FALLBACK_TO = os.environ.get("PARTY_OWNER_EMAIL", "")
DB_PATH = Path(os.environ.get("PARTY_DB") or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "party" / "party.db")


def default_to() -> str:
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        r = conn.execute("SELECT value FROM settings WHERE key = 'default_email'"
                         ).fetchone()
        conn.close()
        if r and r[0].strip():
            return r[0].strip()
    except Exception:  # noqa: BLE001 -- a locked or missing database must not stop mail
        pass
    return FALLBACK_TO


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("body", help="the message, or - to read stdin")
    ap.add_argument("--to", default=None,
                    help="comma-separated recipients (default: the address in Settings)")
    # A NEWSLETTER signs itself; a report about the user's own money does not -- hence off by
    # default (see `mailout.send_mail`). The News loops pass it.
    ap.add_argument("--byline", default="", help='e.g. "curated by Party"')
    args = ap.parse_args()

    body = sys.stdin.read() if args.body == "-" else args.body
    if not body.strip():
        print("nothing to send: the body is empty", file=sys.stderr)
        return 2
    to = args.to or default_to()
    err = sched.send_mail(to.split(","), args.subject, body, byline=args.byline)
    if err:
        print("mail failed: %s" % err, file=sys.stderr)
        return 1
    print("sent to %s" % to)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
