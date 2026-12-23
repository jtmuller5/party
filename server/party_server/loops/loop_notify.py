"""Phone notifications when a loop run ends (2026-11-21).

"Let the loop send me a push notification each time a normal loop session or review
session finishes. This should be a toggle and then give me an optional field to add
specific style or content guidelines for the notification generating prompt."

Per loop: `loops.notify_after` (off by default) and `loops.notify_style` (free text).
After a run or review run has finished and its update is written, `after_run` writes a
title and a body from the update with the small local model, following the style, and
stores it in `loop_notifications`. The phone does not get pushed to: the Party app's
always-on watcher long-polls `GET /notifications/wait` over the tailnet (the user chose that
over Firebase and ntfy: nothing leaves the tailnet).

Other people (`loops.notify_emails`, 2026-11-24): each address gets the same title and
body by email (`mailout.send_mail`) after every run, whether or not the phone one is on.
Each email is FINGERPRINTED (2026-11-24, the user: "when any of the recipients respond, their
response, including any attachments, are passed to the loop session as a message"): a
fresh token in its Reply-To (`gus+lp-<token>@gmail.com`) and its Message-ID, kept in
`loop_mail_threads` with the loop, the run's chat and who it went to. `mail_replies`
matches the answers when the inbox poller reads them.

The user themselves by email (`loops.email_after`, 2026-11-24: "the typing lab loop says it will
email me after each run but I didn't get an email"). It used to let the RUN email him if
it judged it worth it, which almost none did; now Party sends it, to his default
address, with the other recipients. An email is written apart from the phone line, at
email length, following `loops.email_style` (the user's "how to write the email").

Never fails a run. If the model is down the notification still goes out, with the
loop's name as the title and the start of the update as the body.
"""
from __future__ import annotations

import os
import json
import re
import threading
import time
import urllib.request
from contextlib import closing

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter()
_db = None

# Qwen3.6-35B on chonky GPU 0: the house small model for short local calls.
MODEL_URL = os.environ.get("GUS_NOTIFY_LLM_URL") or ""   # set by loops.setup from the gateway
MODEL = "role:fast"   # the gateway's name; MODEL_URL is the gateway
TITLE_MAX = 60
BODY_MAX = 240
WAIT_MAX = 55
BEAT_DEFAULT = 600

_new = threading.Condition()

THREADS = """
CREATE TABLE IF NOT EXISTS loop_mail_threads (
    token TEXT PRIMARY KEY,
    loop_id TEXT NOT NULL,
    chat_id TEXT,
    recipients TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
)
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS loop_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    loop_id TEXT NOT NULL,
    loop_name TEXT NOT NULL DEFAULT '',
    chat_id TEXT,
    kind TEXT NOT NULL DEFAULT 'run',
    ok INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
)
"""

PROMPT = """Write the phone notification for a loop run that just finished.

Loop: {name}
Run: {kind}
Result: {result}

What the run did, in its own words:
---
{text}
---
{style}
Rules: a title of at most {tmax} characters and a body of at most {bmax} characters, plain
text, no markdown. Say what happened or changed, not that a run finished. If nothing
worth knowing happened, say so briefly. Answer with JSON only:
{{"title": "...", "body": "..."}}"""


EMAIL_MAX = 2500

EMAIL_PROMPT = """Write the email that goes out after a loop run that just finished.

Loop: {name}
Run: {kind}
Result: {result}

What the run did, in its own words:
---
{text}
---
{style}
Rules: a subject of at most 90 characters and a plain-text body of at most {bmax}
characters (no markdown symbols; line breaks and short lists are fine). Lead with what
happened or changed, keep links the run gave, and leave out how it went about it. If
nothing worth knowing happened, say so in a line. Answer with JSON only:
{{"subject": "...", "body": "..."}}"""


def configure(db) -> None:
    global _db
    _db = db
    with closing(_db()) as conn:
        conn.execute(SCHEMA)
        conn.execute(THREADS)
        conn.commit()


EMAIL = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")
MAX_EMAILS = 20


def clean_emails(raw: list[str]) -> list[str]:
    """Addresses as typed: trimmed, lower-cased, de-duplicated, malformed ones dropped."""
    out: list[str] = []
    for e in raw or []:
        e = (e or "").strip().lower()
        if EMAIL.fullmatch(e) and e not in out:
            out.append(e)
    return out[:MAX_EMAILS]


def emails_of(loop) -> list[str]:
    """A loop row's `notify_emails`, as a list (an old row or bad JSON is none)."""
    try:
        got = json.loads(loop["notify_emails"] if "notify_emails" in loop.keys() else "[]")
    except (ValueError, TypeError):
        return []
    return got if isinstance(got, list) else []


def reply_address(sender: str, token: str) -> str:
    """Gmail delivers `name+anything@` to `name@`, so the token rides in the address."""
    local, _, domain = sender.partition("@")
    return "%s+lp-%s@%s" % (local, token, domain)


def _mail(emails: list[str], loop: dict, chat_id: str | None, title: str, body: str) -> None:
    from . import mailout  # here, not at the top: it reads the Gmail credentials on use
    import secrets
    sender, _ = mailout._gmail_creds()
    token = secrets.token_hex(6)
    with closing(_db()) as conn:
        conn.execute("INSERT INTO loop_mail_threads (token, loop_id, chat_id, recipients, "
                     "  subject, created_at) VALUES (?,?,?,?,?,?)",
                     (token, loop["id"], chat_id, json.dumps(emails), title, time.time()))
        conn.commit()
    name = loop.get("name") or "Loop"
    mailout.send_mail(
        emails, title,
        "%s\n\n%s, a loop on the user's Party. Reply to this email and your answer, with "
        "anything attached, goes to the loop." % (body, name),
        reply_to=reply_address(sender, token) if sender else "",
        message_id="<lp-%s@party>" % token, page=False)


def _clip(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _ask_model(prompt: str, max_tokens: int = 300) -> dict | None:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.3,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    req = urllib.request.Request(MODEL_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"] or ""
        return json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:  # noqa: BLE001 -- a fallback notification beats none
        return None


def write(loop: dict, chat_id: str | None, kind: str, ok: bool, text: str,
          push: bool = True, emails: list[str] | None = None) -> dict:
    """Compose one notification; store it for the phone when `push`, and mail it to
    `emails`. Returns the notification (its id is None when it was not stored)."""
    style = (loop.get("notify_style") or "").strip()
    name = loop.get("name") or "Loop"
    got = _ask_model(PROMPT.format(
        name=name, kind="review run" if kind == "review" else "normal run",
        result="worked" if ok else "FAILED", text=(text or "(no summary)")[:6000],
        style=("The user's guidelines for these notifications:\n%s\n" % style) if style else "",
        tmax=TITLE_MAX, bmax=BODY_MAX))
    title = _clip((got or {}).get("title") or "", TITLE_MAX)
    body = _clip((got or {}).get("body") or "", BODY_MAX)
    if not title:
        title = "%s%s" % (name, (" review" if kind == "review" else "")
                          + ("" if ok else " failed"))
    if not body:
        body = _clip(text, BODY_MAX) or ("Finished." if ok else "The run failed.")
    now = time.time()
    if emails:
        subject, text_body = compose_email(loop, kind, ok, text, title, body)
        _mail(emails, loop, chat_id, subject, text_body)
    if not push:
        return {"id": None, "loop_id": loop["id"], "loop_name": name, "chat_id": chat_id,
                "kind": kind, "ok": ok, "title": title, "body": body, "created_at": now}
    with closing(_db()) as conn:
        cur = conn.execute(
            "INSERT INTO loop_notifications (loop_id, loop_name, chat_id, kind, ok, "
            "  title, body, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (loop["id"], name, chat_id, kind, 1 if ok else 0, title, body, now))
        conn.commit()
        nid = cur.lastrowid
    with _new:
        _new.notify_all()
    return {"id": nid, "loop_id": loop["id"], "loop_name": name, "chat_id": chat_id,
            "kind": kind, "ok": ok, "title": title, "body": body, "created_at": now}


def compose_email(loop: dict, kind: str, ok: bool, text: str, title: str,
                  body: str) -> tuple[str, str]:
    """(subject, body) for the after-run email; the phone notification's words when the
    model is down."""
    style = (loop.get("email_style") or "").strip()
    name = loop.get("name") or "Loop"
    got = _ask_model(EMAIL_PROMPT.format(
        name=name, kind="review run" if kind == "review" else "normal run",
        result="worked" if ok else "FAILED", text=(text or "(no summary)")[:8000],
        style=("The user's instructions for how to write this email (they come first):\n%s\n"
               % style) if style else "", bmax=EMAIL_MAX), max_tokens=1200)
    subject = _clip((got or {}).get("subject") or "", 90) or "%s: %s" % (name, title)
    text_body = ((got or {}).get("body") or "").strip()[:EMAIL_MAX] or (
        (text or "").strip()[:EMAIL_MAX] or body)
    return subject, text_body


def _source_text(conn, chat_id: str) -> str:
    """The run's update if one was written, else its last reply."""
    u = conn.execute("SELECT text FROM updates WHERE chat_id = ? ORDER BY created_at DESC "
                     "LIMIT 1", (chat_id,)).fetchone()
    if u and (u["text"] or "").strip():
        return u["text"]
    m = conn.execute("SELECT text AS content FROM messages WHERE chat_id = ? AND role = 'assistant' "
                     "ORDER BY id DESC LIMIT 1", (chat_id,)).fetchone()
    return (m["content"] if m else "") or ""


def after_run(chat_id: str, err: str = "") -> None:
    """Called by the chat worker once a loop run (or review run) has finished. Does the
    slow part on a thread of its own, so the chat's next queued turn is not held up."""
    if _db is None:
        return
    try:
        with closing(_db()) as conn:
            c = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
            if not c or not c["loop_id"]:
                return
            loop = conn.execute("SELECT * FROM loops WHERE id = ?", (c["loop_id"],)).fetchone()
            if not loop:
                return
            push = "notify_after" in loop.keys() and bool(loop["notify_after"])
            emails = emails_of(loop)
            if "email_after" in loop.keys() and loop["email_after"]:
                from . import sendmail
                me = [a.strip().lower() for a in sendmail.default_to().split(",") if a.strip()]
                emails = me + [e for e in emails if e not in me]
            if not push and not emails:
                return
            kind = "review" if ("review" in c.keys() and c["review"]) else "run"
            text = _source_text(conn, chat_id)
            loop = dict(loop)
    except Exception:  # noqa: BLE001
        return
    if err:
        text = "Error: %s\n\n%s" % (err[:300], text)
    threading.Thread(target=lambda: _safe_write(loop, chat_id, kind, not err, text,
                                                push, emails),
                     daemon=True).start()


def _safe_write(*a) -> None:
    try:
        write(*a)
    except Exception:  # noqa: BLE001 -- never a run's problem
        pass


def _since(after: int) -> list[dict]:
    with closing(_db()) as conn:
        rows = conn.execute("SELECT * FROM loop_notifications WHERE id > ? ORDER BY id "
                            "LIMIT 50", (after,)).fetchall()
    return [{"id": r["id"], "loop_id": r["loop_id"], "loop_name": r["loop_name"],
             "chat_id": r["chat_id"], "kind": r["kind"], "ok": bool(r["ok"]),
             "title": r["title"], "body": r["body"], "created_at": r["created_at"]}
            for r in rows]


def _last_id() -> int:
    with closing(_db()) as conn:
        r = conn.execute("SELECT max(id) AS m FROM loop_notifications").fetchone()
    return r["m"] or 0


@router.get("/notifications/wait")
def wait(after: int | None = None, timeout: float = 50):
    """What the phone's watcher holds open. Answers as soon as there is anything newer
    than `after`, else after `timeout`. Without `after` it answers at once with nothing
    and the newest id, so a fresh install starts from now rather than replaying history.

    A plain (threaded) route on purpose: the wait blocks a worker thread, not the event
    loop, and there is one watcher.
    """
    if after is None:
        return {"notifications": [], "last_id": _last_id()}
    newest = _last_id()
    if after > newest:
        # The phone is ahead of this database (restored, or rebuilt): resync from now.
        return {"notifications": [], "last_id": newest}
    deadline = time.time() + max(0.0, min(float(timeout), WAIT_MAX))
    while True:
        got = _since(after)
        left = deadline - time.time()
        if got or left <= 0:
            return {"notifications": got,
                    "last_id": got[-1]["id"] if got else max(after, 0)}
        with _new:
            _new.wait(timeout=min(left, 10))


@router.get("/notifications/stream")
def stream(after: int, beat: float = BEAT_DEFAULT):
    """ONE held connection for the phone's watcher (2026-11-21), replacing a new long
    poll every 55 s: each of those woke the phone's radio, and this costs about what FCM's
    own socket does. One JSON object per line: a notification as soon as it is written,
    else `{"beat": true, "last_id": n}` every `beat` seconds, which is only there so the
    phone can tell a dead connection from a quiet one.

    A sync generator on purpose (as `wait` is a threaded route): it waits in steps of at
    most 5 s, so a phone that went away, or a server shutting down, is noticed within
    that.
    """
    beat = max(5.0, min(float(beat), 900.0))
    if after > _last_id():
        after = _last_id()   # the phone is ahead of this database: resync from now

    def lines():
        last, due = after, time.time() + beat
        # Straight away, so the phone knows the connection is up and where it stands.
        yield json.dumps({"beat": True, "last_id": last}) + "\n"
        while True:
            got = _since(last)
            for x in got:
                last = x["id"]
                yield json.dumps(x) + "\n"
            if got:
                due = time.time() + beat
                continue
            if time.time() >= due:
                due = time.time() + beat
                yield json.dumps({"beat": True, "last_id": last}) + "\n"
            with _new:
                _new.wait(timeout=max(0.1, min(due - time.time(), 5)))

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/notifications")
def recent(limit: int = 30):
    """The latest notifications, newest first (for a history view, and for checking)."""
    with closing(_db()) as conn:
        # With the loop's project, so a list can show the project's icon beside each.
        rows = conn.execute("SELECT n.*, l.project_id FROM loop_notifications n "
                            "LEFT JOIN loops l ON l.id = n.loop_id ORDER BY n.id DESC LIMIT ?",
                            (max(1, min(limit, 200)),)).fetchall()
    out = [dict(r) for r in rows]
    for r in out:   # a competition's round waiting for the owner's scores (competition_human.py)
        if not r.get("project_id") and str(r.get("loop_id") or "").startswith("competition:"):
            parts = str(r["loop_id"]).split(":")
            r["project_id"] = parts[1] if len(parts) >= 4 else None
        elif not r.get("project_id") and str(r.get("loop_id") or "").startswith("party:"):
            r["project_id"] = str(r["loop_id"]).split(":")[1]   # party:<project>:<party> (parties/)
    return out


@router.delete("/notifications/{notification_id}")
def dismiss(notification_id: int):
    """Clear one from the list (Party's For you tab: long press, Dismiss)."""
    with closing(_db()) as conn:
        conn.execute("DELETE FROM loop_notifications WHERE id = ?", (notification_id,))
        conn.commit()
    return {"deleted": notification_id}
