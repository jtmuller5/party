#!/usr/bin/env python3
"""Reading Gmail — the mail half of the inbox, with no database in it.

LIFTED FROM `~/projects/fun-money/loop/mail.py`, which has been reading Party's mailbox
since 2026-08-03. The parsing here is a copy rather than a rewrite: every one of these
functions exists because a real message broke a simpler version of it, and those lessons
are worth more than the fifty lines they cost. What is NOT copied is everything about
fun-money's board — autofile, `mail-triage.jsonl`, the task filing, and `mailkeywords`,
which reads each project's checkout. Party has a database, so those are rows.

TWO MAILBOXES, TWO POLICIES. 2026-09-04:

  OPEN      — a work account connected to the services you build with, so everything in
              it is work and everything is kept.
  FILTERED  — a personal account: everything reaches it, so a message is kept ONLY when
              a rule matches. Silence is the default and the rules are the door.

The policy lives on the account row, not in this module. What this module does is fetch
and parse; `inbox.py` decides what survives.

NOTHING HERE MARKS, MOVES OR DELETES. The mailbox is opened read-only and every fetch
uses BODY.PEEK, so the unread flag is untouched. That matters more now than it did in
fun-money: the loop is ALSO reading the gus mailbox, and two readers that both consumed
the unread flag would each hide mail from the other.
"""
import email
import hashlib
import imaplib
import os
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

# The credential files, in the order they are consulted. `inbox/.env` holds the gus
# account's app password and is shared with the loop and with the mailer -- one password,
# not three copies of it. A second account needs its own line in Party's `mail.env`
# (beside server.toml, mode 600; Loopland's server/core/.env until 2026-12-06).
SERVER_ENV = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "party" / "mail.env"


def _env_file(path: Path, key: str) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return None


def credential(cred_key: str) -> tuple[str | None, str]:
    """The app password for one account, and where it came from.

    Returned WITH its origin because "it did not log in" and "it logged in as the wrong
    account" are different problems, and a health check that cannot tell them apart sends
    you looking in the wrong file.
    """
    pw = os.environ.get(cred_key)
    if pw:
        return pw, "environment"
    pw = _env_file(SERVER_ENV, cred_key)
    if pw:
        return pw, str(SERVER_ENV)
    return None, "not set"


# ------------------------------------------------------------------ mail parsing


# ------------------------------------------------------- what a person cannot see
#
# PROMPT INJECTION BY EMAIL (2026-10-18). A message can carry text addressed to the model
# that reads it and invisible to the person: white on white, `display:none`, a zero-size
# font, zero-width or Unicode "tag" characters. Barracuda documented the attack in
# October 2026, and a Party run woken by mail is exactly the reader it targets. Anything a
# person would not see is dropped here, before rules, fingerprints or a model see it, and
# the count is kept so the row can say that something was hidden -- hiding text in an
# email is itself the tell.

# Zero-width and bidi controls, the soft hyphen, the word joiners and the BOM, plus the
# Unicode TAG block (U+E0000-E007F), which spells ASCII invisibly ("ASCII smuggling").
INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064"
                       "\u2066-\u2069\ufeff\U000e0000-\U000e007f]")

# Elements whose text never reaches the screen.
_NEVER_SHOWN = ("script", "style", "head", "title", "template")
# Elements that have no end tag, so they never go on the open-element stack.
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
         "param", "source", "track", "wbr"}

_WHITE = {"white", "#fff", "#ffffff", "#fefefe", "#fdfdfd", "rgb(255,255,255)",
          "rgba(255,255,255,1)"}
# What hides an element and everything in it, whatever its children say.
_HIDING_STYLE = re.compile(
    r"(?:^|;)(?:display:none|visibility:hidden|opacity:0(?:\.0+)?(?:;|$))|"
    r"(?:^|;)(?:max-)?(?:height|width):0(?:px)?(?:;|$).*overflow:hidden|"
    r"(?:^|;)overflow:hidden.*;(?:max-)?(?:height|width):0(?:px)?(?:;|$)|"
    r"(?:^|;)text-indent:-\d{3,}|(?:^|;)(?:left|top):-\d{3,}px|(?:^|;)clip:rect\(0")
_ZERO_SIZE = re.compile(r"^0(?:\.\d+)?(?:px|pt|em|rem|%)?$|^1px$")


def strip_invisible(text: str) -> tuple[str, int]:
    """Text without invisible characters, and how many there were."""
    out, n = INVISIBLE.subn("", text or "")
    return out, n


def _style(attrs) -> str:
    return "".join((dict(attrs).get("style") or "").lower().split())


def _prop(style: str, pattern: str) -> str | None:
    m = re.search(r"(?:^|;)(?:%s):([^;!]+)" % pattern, style)
    return m.group(1) if m else None


class _Text(HTMLParser):
    """Enough HTML to read a message, and only the part a person would see.

    Firebase and Apple send HTML-only mail. Without this the body reads as a wall of
    markup, and whoever reads it next is guessing from the subject line.

    HIDDEN TEXT IS DROPPED and counted in `hidden` (see the note above). Two kinds:

    - HIDES ALL OF IT: `display:none` and its relatives, the `hidden` attribute. Nothing
      inside can come back.
    - INHERITED: font size and colour. MJML templates set `font-size:0` on a cell to close
      the gaps between blocks and reset it on the child that holds the text (measured on
      x.ai's login notice, 2026-10-18: treating the cell as hidden emptied the message),
      so the size that counts is the nearest one set. Text is white-on-white only when
      the nearest colour is white AND the nearest background set is white -- a dark
      background set by a CSS class is invisible from here, and guessing would drop real
      text from dark-themed mail.

    Script, style and head are skipped and not counted: they were never text. Comments
    were always dropped -- HTMLParser skips them.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self.hidden = 0
        # One dict per open element: tag, skip (never text), hides, size, fg, bg.
        self.stack: list[dict] = []

    def _nearest(self, key):
        for e in reversed(self.stack):
            if e[key] is not None:
                return e[key]
        return None

    def _skipping(self) -> bool:
        return any(e["skip"] for e in self.stack)

    def _hiding(self) -> bool:
        if any(e["hides"] for e in self.stack):
            return True
        size = self._nearest("size")
        if size is not None and _ZERO_SIZE.match(size):
            return True
        return self._nearest("fg") in _WHITE and self._nearest("bg") in _WHITE

    def handle_starttag(self, tag, attrs):
        if tag not in _VOID:
            style, a = _style(attrs), dict(attrs)
            bg = _prop(style, "background-color|background")
            if bg is None and a.get("bgcolor"):
                bg = "".join(a["bgcolor"].lower().split())
            if bg is not None and bg not in _WHITE:
                bg = "colour"  # anything not plain white counts as a real background
            fg = _prop(style, "color")
            if fg is None and tag == "font" and a.get("color"):
                fg = "".join(a["color"].lower().split())
            self.stack.append({
                "tag": tag, "skip": tag in _NEVER_SHOWN,
                "hides": "hidden" in a or bool(_HIDING_STYLE.search(style)),
                "size": _prop(style, "font-size"), "fg": fg, "bg": bg})
        if self._skipping() or self._hiding():
            return
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "table"):
            self.parts.append("\n")
        if tag == "a":
            # Kept apart from the text. The identity of an alert is usually in a link
            # TARGET -- a Sentry issue URL sits in the href while the link text reads
            # "View issue" -- so matching needs these and a human reading does not.
            for k, v in attrs:
                if k == "href" and v:
                    self.links.append(v)

    def handle_endtag(self, tag):
        # Close back to the matching open element; mail HTML leaves plenty unclosed.
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not data.strip() or self._skipping():
            return
        if self._hiding():
            self.hidden += len(data.strip())
            return
        self.parts.append(data.strip())


def render_html(html: str) -> tuple[str, str, int]:
    """Return (readable text, one link target per line, characters hidden)."""
    p = _Text()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001 -- malformed markup must not lose the message
        stripped = re.sub(r"<[^>]+>", " ", html)
        hrefs = re.findall(r"""href=["']([^"']+)["']""", html, re.I)
        return re.sub(r"\s+", " ", stripped).strip(), "\n".join(hrefs), 0
    text = " ".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text, "\n".join(dict.fromkeys(p.links)), p.hidden


def parts_of(msg) -> tuple[str, str, str, int]:
    """Return (text/plain, text/html rendered down, link targets, characters hidden).

    Invisible characters are stripped from both renderings and counted with the hidden
    HTML, so the count is everything in the message a person reading it would not see.
    """
    plain, html = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if part.get_filename():
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="replace")
            if part.get_content_type() == "text/plain" and not plain:
                plain = text
            elif part.get_content_type() == "text/html" and not html:
                html = text
    else:
        payload = msg.get_payload(decode=True) or b""
        charset = msg.get_content_charset() or "utf-8"
        text = payload.decode(charset, errors="replace")
        if msg.get_content_type() == "text/html":
            html = text
        else:
            plain = text
    text, links, hidden = render_html(html)
    plain, n_plain = strip_invisible(plain)
    text, n_html = strip_invisible(text)
    return plain.strip(), text, links, hidden + n_plain + n_html


# 200 characters. Below it a text/plain part is a stub -- "plain fallback", "This message
# requires an HTML-capable reader" -- and showing it loses the whole message. Above it the
# plain part is the real thing and is cleaner than any rendering of the HTML, which drags
# in navigation and unsubscribe footers.
STUB = 200


def choose_body(plain: str, html_text: str) -> str:
    """Which rendering a person -- or the model -- should read."""
    if len(plain) >= STUB or not html_text:
        return plain or html_text
    return html_text if len(html_text) > len(plain) else plain


def search_text(plain: str, html_text: str, links: str = "") -> str:
    """Both renderings, for matching rules and for the fingerprint.

    Never `choose_body`'s answer. Measured in fun-money on injected mail 2026-08-03: a
    Sentry notice carried its issue URL and a Firebase notice its bundle id in the HTML
    part ALONE, so matching against the chosen body missed both. If a fact is anywhere in
    the message it counts -- what a rule matches must not depend on which rendering
    happened to read better.
    """
    return f"{plain}\n{html_text}\n{links}"


def header(msg, name: str) -> str:
    raw = msg.get(name)
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except Exception:  # noqa: BLE001
        return str(raw).strip()


def attachments_of(msg) -> list[str]:
    """Filenames only. The bytes stay in Gmail; `inbox/fetch_attachments.py` gets them."""
    names = []
    if msg.is_multipart():
        for part in msg.walk():
            name = part.get_filename()
            if name:
                try:
                    names.append(str(make_header(decode_header(name))))
                except Exception:  # noqa: BLE001
                    names.append(str(name))
    return names


# ------------------------------------------------------------ answers to a loop
#
# A loop's notification email carries a token (loop_notify, 2026-11-24): in its Reply-To,
# `gus+lp-<token>@gmail.com`, and in its Message-ID, `<lp-<token>@loopland>`. An answer
# shows it in its To (or Delivered-To), or failing that in In-Reply-To / References.

LOOP_TOKEN = re.compile(r"\+lp-([0-9a-f]{12})@|<lp-([0-9a-f]{12})@(?:loopland|party)>")
ATTACHMENT_CAP = 25 * 1024 * 1024  # Gmail's own limit on what a message can carry


def loop_token(msg) -> str:
    for name in ("To", "Cc", "Delivered-To", "X-Original-To", "In-Reply-To", "References"):
        for value in msg.get_all(name) or []:
            m = LOOP_TOKEN.search(str(value))
            if m:
                return m.group(1) or m.group(2)
    return ""


def attachment_files(msg) -> list[tuple[str, bytes, str]]:
    """(filename, bytes, media type) of each attachment. Only read for an answer to a
    loop; every other message keeps its bytes in Gmail."""
    out = []
    for part in msg.walk() if msg.is_multipart() else []:
        name = part.get_filename()
        if not name:
            continue
        try:
            name = str(make_header(decode_header(name)))
        except Exception:  # noqa: BLE001
            name = str(name)
        data = part.get_payload(decode=True) or b""
        if data and len(data) <= ATTACHMENT_CAP:
            out.append((name, data, part.get_content_type()))
    return out


QUOTED = re.compile(r"^(On .{5,200}wrote:\s*$|-{2,} ?Original Message|From: .+@)", re.M)


def without_quote(body: str) -> str:
    """An answer's own words: cut where the mail program starts quoting what it answers."""
    m = QUOTED.search(body or "")
    text = body[:m.start()] if m else (body or "")
    text = "\n".join(l for l in text.splitlines() if not l.startswith(">"))
    return text.strip() or (body or "").strip()


# ------------------------------------------------------------ who really sent it
#
# THE FROM HEADER IS WHATEVER THE SENDER TYPED. A rule on `healthypetconnect.com` matched
# a forged From just as well as the real one, and a matched message can wake a loop. Gmail
# checks DKIM, SPF and DMARC on arrival and records the verdict in an
# `Authentication-Results: mx.google.com; ...` header it puts at the TOP of the message.
# Only that first header counts: anything below it came with the message, and a forger
# can write one that says "pass".


def _org(domain: str) -> str:
    """The registrable part, near enough: the last two labels (getsentry.com)."""
    return ".".join(domain.lower().strip(".").split(".")[-2:])


def authenticated(msg, sender: str) -> bool:
    """Did Gmail vouch that this message really comes from the From domain?

    True on `dmarc=pass` for the From domain, or on `dkim=pass` with a signing domain in
    the same organisation (Sentry sends From md.getsentry.com and signs as getsentry.com;
    domains with no DMARC record never get `dmarc=pass`).
    """
    results = msg.get_all("Authentication-Results") or []
    if not results:
        return False
    first = " ".join(str(results[0]).split()).lower()
    if not first.startswith("mx.google.com"):
        return False
    domain = sender.rpartition("@")[2].lower()
    if not domain:
        return False
    org = _org(domain)
    for m in re.finditer(r"dmarc=pass\b[^;]*?header\.from=([^\s;]+)", first):
        if _org(m.group(1)) == org:
            return True
    for m in re.finditer(r"dkim=pass\b[^;]*?header\.(?:i|d)=@?([^\s;]+)", first):
        if _org(m.group(1).rpartition("@")[2]) == org:
            return True
    return False


_NUMS = re.compile(r"\d+")
_WS = re.compile(r"\s+")


def normalised_subject(subject: str) -> str:
    """A subject with everything that changes per firing taken out.

    Counts, dates and durations move on every message about one unchanging problem --
    "3 new events" then "11 new events" -- so they are the first to go.
    """
    s = subject.lower()
    s = re.sub(r"^(re|fwd):\s*", "", s)
    s = _NUMS.sub("#", s)
    return _WS.sub(" ", s).strip()


# Identity patterns, tried in order against subject + body + links. The first capture
# becomes the fingerprint, which is what makes one Sentry issue ONE row however often it
# mails. Copied from `loop/mail.json`, where each was added after watching the real
# mailbox repeat itself.
IDENTITY_PATTERNS = [
    r"sentry\.io/[^\s]*issues/(\d+)",
    r"issues/(\d{6,})",
    r"\b([A-Z][A-Z0-9]+-\d+)\b",                     # a Jira key
    r"console\.firebase\.google\.com/[^\s]*/([a-z0-9-]+)/",
    r"\b(com\.[a-z0-9_.]+)\b",                       # a bundle id
]


def fingerprint(subject: str, searchable: str) -> tuple[str, str]:
    """Return (fingerprint, what it was derived from).

    AN ALERT FIRES AGAIN EVERY TIME ITS CONDITION HOLDS. Keying a row on the message id
    would show forty alerts where there is one problem and thirty-nine repeats, and would
    re-open something already dealt with the next time it fired. So each message is
    reduced to a stable identity, and that is what the inbox row is keyed on.
    """
    hay = f"{subject}\n{searchable[:8000]}"
    for pat in IDENTITY_PATTERNS:
        m = re.search(pat, hay)
        if m:
            return m.group(1), f"matched {pat}"
    digest = hashlib.sha1(normalised_subject(subject).encode()).hexdigest()[:10]
    return f"s{digest}", "normalised subject"


def fetch(address: str, password: str, days: int = 3,
          mailbox: str = "INBOX") -> tuple[list[dict], list[str]]:
    """Every message from the last [days], parsed. Returns (messages, problems).

    Read-only, and every fetch PEEKS -- nothing is marked, moved or deleted. Freshness is
    the caller's business, tracked by fingerprint in the database, because the unread flag
    is shared with whoever else reads this mailbox and consuming it would make each reader
    invisible to the other.
    """
    problems: list[str] = []
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%d-%b-%Y")
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(address, password)
    except Exception as exc:  # noqa: BLE001
        return [], [f"imap login as {address} failed: {exc}"]

    rows: list[dict] = []
    try:
        status, _ = mail.select(f'"{mailbox}"', readonly=True)
        if status != "OK":
            return [], [f"cannot open mailbox {mailbox}"]
        status, data = mail.search(None, "SINCE", since)
        if status != "OK":
            return [], [f"search of {mailbox} failed"]
        ids = data[0].split() if data and data[0] else []

        for msg_id in ids:
            try:
                status, payload = mail.fetch(msg_id, "(BODY.PEEK[])")
                if status != "OK" or not payload or not payload[0]:
                    continue
                msg = email.message_from_bytes(payload[0][1])
                subject = header(msg, "Subject")
                sender = header(msg, "From")
                name, addr = parseaddr(sender)
                plain, html_text, links, hidden = parts_of(msg)
                subject, _ = strip_invisible(subject)
                body = choose_body(plain, html_text)
                searchable = search_text(plain, html_text, links)
                fp, how = fingerprint(subject, searchable)
                try:
                    received = parsedate_to_datetime(header(msg, "Date")).timestamp()
                except Exception:  # noqa: BLE001
                    received = 0.0
                token = loop_token(msg)
                rows.append({
                    "loop_token": token,
                    "message_id": header(msg, "Message-ID"),
                    "files": attachment_files(msg) if token else [],
                    "fingerprint": fp,
                    "fingerprint_from": how,
                    "subject": subject,
                    "sender": addr.lower(),
                    "sender_name": name or addr,
                    "body": body,
                    "searchable": searchable,
                    "received_at": received,
                    "attachments": attachments_of(msg),
                    "verified": authenticated(msg, addr),
                    "hidden": hidden,
                })
            except Exception as exc:  # noqa: BLE001 -- one bad message must not stop
                problems.append(f"message {msg_id!r}: {exc}")
    finally:
        try:
            mail.logout()
        except Exception:  # noqa: BLE001
            pass
    return rows, problems
