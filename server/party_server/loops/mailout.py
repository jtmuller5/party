#!/usr/bin/env python3
"""Outgoing mail in the house format — the one way Party sends an email.

Used by `sendmail.py` (how a loop run reports out of band, and how the News loops send
their briefs) and by the loops' own notifications. It was the mailer half of
`schedules.py` until 2026-09-28, when the News workflows became ordinary loops in the
News project and the scheduling half was deleted.

The Gmail address and app password come from the environment or Party's mail.env
(GMAIL_ADDRESS, GMAIL_APP_PASSWORD). An optional page module (`PARTY_MAIL_PAGE_DIR`, a
folder holding `mail_reply.py` with `_save_page(subject, body)`) adds a copy-friendly link
to each message.
"""
import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from . import mailhtml

from .gus_mail import SERVER_ENV as INBOX_ENV   # Party's mail.env


def _gmail_creds() -> tuple[str, str]:
    """Read the Gmail address and app password.

    The process environment first, then Party's mail.env.
    """
    addr = os.environ.get("GMAIL_ADDRESS", "")
    pw = os.environ.get("GMAIL_APP_PASSWORD", "")
    if addr and pw:
        return addr, pw
    try:
        for line in INBOX_ENV.read_text().splitlines():
            if "=" not in line or line.strip().startswith("#"):
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if k.strip() == "GMAIL_ADDRESS" and not addr:
                addr = v
            elif k.strip() == "GMAIL_APP_PASSWORD" and not pw:
                pw = v
    except OSError:
        pass
    return addr, pw


INBOX_DIR = Path(os.environ["PARTY_MAIL_PAGE_DIR"]) if os.environ.get("PARTY_MAIL_PAGE_DIR") else None


def _save_page(subject: str, body: str) -> str:
    """Build the Copy-to-Clipboard page, using the inbox module's own template.

    IMPORTED, not reimplemented. The user reads these on their phone and the copy button is how
    he gets text out of them, so a Party email that merely resembles the house format is
    worse than one that is byte-identical -- the first version of this wrote a bare <div>
    and the difference was immediately obvious. Sharing the function also means a change
    to the template reaches both senders.

    Returns '' if the module cannot be loaded, and the caller then sends a plain message
    rather than failing: a digest without a copy link still beats no digest.
    """
    if INBOX_DIR is None:
        return ""
    try:
        import sys
        if str(INBOX_DIR) not in sys.path:
            sys.path.insert(0, str(INBOX_DIR))
        import mail_reply
        return mail_reply._save_page(subject, body)
    except Exception:
        return ""


def send_mail(recipients: list[str], subject: str, body: str,
              byline: str = "", reply_to: str = "", message_id: str = "",
              page: bool = True) -> str:
    """Send one message in the house format. Returns '' on success or the error text.

    Same shape as `mail_reply.send_reply`: a plain-text part with the copy-friendly URL
    appended, and an HTML part with the Copy to Clipboard button. The ONE difference is
    the recipient list -- `send_reply` hardcodes REPLY_TO, and an editable list is the
    whole point of this feature.

    `byline` signs the message the way the digests sign theirs. It is EMPTY by default
    because this same function carries `sendmail.py`, which is how an agent mails the user a
    cloud-spend verdict — and a budget report signed "curated by Party" reads as a
    newsletter about his own money.

    `reply_to` and `message_id` fingerprint a message whose replies come back to a loop
    (loop_notify, mail_replies). `page=False` leaves out the Copy-to-Clipboard page, whose
    tailnet address is no use to anyone but the user.

    Errors are RETURNED rather than raised so a run records "the work happened but the
    mail failed" instead of losing the output. The fetch is the expensive half.
    """
    to = [r.strip() for r in recipients if r and r.strip()]
    if not to:
        return "no recipients"
    addr, pw = _gmail_creds()
    if not addr or not pw:
        return "no Gmail credentials (checked env and %s)" % INBOX_ENV

    page_url = _save_page(subject, body) if page else ""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = addr
    msg["To"] = ", ".join(to)
    if reply_to:
        msg["Reply-To"] = reply_to
    if message_id:
        msg["Message-ID"] = message_id

    plain = body if not page_url else (
        "%s\n\n---\nCopy-friendly version: %s" % (body, page_url))
    msg.attach(MIMEText(plain, "plain"))

    # RENDERED, not dumped. Until 2026-09-08 the model's markdown went into a
    # `white-space: pre-wrap` div — hashes, asterisks and bare bracket-parenthesis links,
    # in a block that looked nothing like the three digests that arrive in the same
    # inbox. `mailhtml` puts prose into the same house style those use; it is not a call
    # into `digest.render`, which takes structured picks a prose brief does not have.
    footer = ""
    if page_url:
        footer = (
            '\n<hr style="border: none; border-top: 1px solid #ddd; '
            'margin: 1.5rem 0;">\n'
            '<a href="%s" style="display: inline-block; background: #2563eb; '
            'color: white; padding: 8px 16px; border-radius: 6px; '
            'text-decoration: none; font-size: 14px;">Copy to Clipboard</a>'
            % page_url)
    html = mailhtml.page(subject, body,
                         date_str=datetime.now().strftime("%B %d, %Y"),
                         byline=byline, footer=footer)
    msg.attach(MIMEText(html, "html"))

    try:
        # STARTTLS on 587, matching mail_reply. The first version used SMTP_SSL on 465;
        # both work with Gmail, but matching keeps one story about how mail leaves here.
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=60) as server:
            server.starttls()
            server.login(addr, pw)
            server.send_message(msg)
    except Exception as e:
        return str(e)[:300]
    return ""
