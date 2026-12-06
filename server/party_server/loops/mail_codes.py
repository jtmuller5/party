"""One-time codes from recent EMAIL, for the Party keyboard (2026-10-21: "I also get codes
by email but normal keyboards can't search those").

The phone keyboard finds codes in texts itself (SmsCodes.kt). Email it cannot reach, so it
asks here: `GET /keyboard/codes` logs in to each mailbox Party reads (the `mail_accounts`
rows: personal and gus) read-only, looks at what arrived in the last RECENT_S seconds,
and returns the code in the newest message that has one. Same extraction rules as the
phone's (`extract` mirrors SmsCodes.extract). Cached CACHE_S seconds, so a keyboard that
opens five times in a minute logs in once.

Read-only like the rest of the mail code: BODY.PEEK, nothing marked, moved or deleted.
"""
from __future__ import annotations

import email
import imaplib
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email.utils import parseaddr

from fastapi import APIRouter

from . import gus_mail

router = APIRouter()

RECENT_S = 10 * 60
CACHE_S = 20
LOOK_AT = 15  # newest messages per mailbox to check

_db = None
_lock = threading.Lock()
_cache = {"at": 0.0, "out": None}


def configure(db) -> None:
    global _db
    _db = db


HINT = re.compile(r"code|verif|otp|passcode|password|\bpin\b|one[- ]time|2fa|log ?in|"
                  r"sign[- ]?in|security|confirm|authenticat", re.I)
NEAR = 60
YEAR = re.compile(r"(19|20)\d\d")
CANDIDATE = re.compile(r"(?<![\d$€£.,:/])(?<!\d-)(\d{3}[- ]\d{3}|\d{4,8})(?![\d%]|[.,:/-]\d)")


def extract(text: str) -> str | None:
    """The code nearest a word like "code", on either side; None if it does not read
    like a code message. Mirrors SmsCodes.extract on the phone."""
    words = list(HINT.finditer(text))
    if not words:
        return None
    found = list(CANDIDATE.finditer(text))
    if not found:
        return None

    def dist(m):
        return min(min(abs(m.start() - w.end()), abs(w.start() - m.end())) for w in words)
    # AN EMAIL IS LONG: "2026" in a digest's footer and a street number in a sign-up mail
    # both sat somewhere near a "log in" (measured 2026-10-21). So the code must be within
    # NEAR characters of the word, and a 4-digit year is never one.
    found = [m for m in found if dist(m) <= NEAR and not YEAR.fullmatch(m.group(1))]
    if not found:
        return None
    return re.sub(r"\D", "", min(found, key=dist).group(1))


def _mailbox(address: str, password: str) -> list[dict]:
    out = []
    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        mail.login(address, password)
        mail.select('"INBOX"', readonly=True)
        since = time.strftime("%d-%b-%Y", time.gmtime(time.time() - 86400))
        status, data = mail.search(None, "SINCE", since)
        ids = (data[0].split() if status == "OK" and data and data[0] else [])[-LOOK_AT:]
        for msg_id in reversed(ids):
            status, meta = mail.fetch(msg_id, "(INTERNALDATE)")
            if status != "OK" or not meta or not meta[0]:
                continue
            at = imaplib.Internaldate2tuple(meta[0] if isinstance(meta[0], bytes) else meta[0][0])
            when = time.mktime(at) if at else 0
            if time.time() - when > RECENT_S:
                break  # newest first: everything after this is older
            status, payload = mail.fetch(msg_id, "(BODY.PEEK[])")
            if status != "OK" or not payload or not payload[0]:
                continue
            msg = email.message_from_bytes(payload[0][1])
            subject = gus_mail.header(msg, "Subject")
            plain, html_text, _, _ = gus_mail.parts_of(msg)
            body = gus_mail.choose_body(plain, html_text)[:4000]
            # ONLY A CODE EMAIL: its subject says so ("Your verification code", "Sign in to
            # X"), and it is not a reply. A PR thread mentions "code" next to numbers all
            # day (a false 31611 from GitHub, 2026-10-21).
            if not HINT.search(subject) or re.match(r"\s*(re|fwd?):", subject, re.I):
                continue
            # The subject first: "Your code is 123456" there is the clearest case.
            code = extract(subject) or extract(body)
            if code:
                out.append({"code": code, "at": when, "from": parseaddr(gus_mail.header(msg, "From"))[0]
                            or parseaddr(gus_mail.header(msg, "From"))[1], "subject": subject[:120],
                            "id": f"{address}:{msg_id.decode()}", "account": address})
                break  # the newest code in this mailbox is enough
    finally:
        try:
            mail.logout()
        except Exception:  # noqa: BLE001
            pass
    return out


def _accounts() -> list[tuple[str, str]]:
    with closing(_db()) as conn:
        rows = conn.execute("SELECT address, cred_key FROM mail_accounts").fetchall()
    out = []
    for r in rows:
        pw, _ = gus_mail.credential(r["cred_key"])
        if pw:
            out.append((r["address"], pw))
    return out


@router.get("/keyboard/codes")
def codes():
    """{"codes": [{code, at, from, subject, id, account}], newest first}: at most one per
    mailbox, only from the last ten minutes."""
    with _lock:
        if _cache["out"] is not None and time.time() - _cache["at"] < CACHE_S:
            return _cache["out"]
    t0 = time.time()
    found, problems = [], []
    accounts = _accounts()
    with ThreadPoolExecutor(max(1, len(accounts))) as pool:
        for (address, _), fut in zip(accounts, [pool.submit(_mailbox, a, p) for a, p in accounts]):
            try:
                found += fut.result(timeout=15)
            except Exception as e:  # noqa: BLE001
                problems.append(f"{address}: {str(e)[:120]}")
    out = {"codes": sorted(found, key=lambda c: -c["at"]), "problems": problems,
           "ms": round((time.time() - t0) * 1000)}
    with _lock:
        _cache.update(at=time.time(), out=out)
    return out
