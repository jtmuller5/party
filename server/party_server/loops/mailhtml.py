#!/usr/bin/env python3
"""Markdown from a model, rendered into the house newsletter style.

2026-09-08: the Neuroplasticity Brief *"did not use the html the rest of the
newsletters use"*. He was right, and the reason is that the two kinds of News schedule
produce different things:

  digest             fun-money's `digest.py` builds structured PICKS -- track, title,
                     link, source -- and renders them with its own template.
  web_search_email   the model writes PROSE. It has no picks to render, so the mail was
                     the raw markdown dropped into a `white-space: pre-wrap` div: hashes,
                     asterisks and bare bracket-parenthesis links, in a plain sans-serif
                     block that looked nothing like the other three.

So this is NOT a call into `digest.render` -- that function takes a list of picks and
there are none. It is the same HOUSE STYLE applied to prose: 600px, the accent-underlined
heading with a dated byline, uppercase section headers, links in the accent colour. The
two kinds of newsletter now look like they came from the same place, which is the whole
of what was asked.

EVERYTHING FROM THE MODEL IS ESCAPED FIRST, then the inline markers are turned back into
tags on the escaped text. The other order -- format, then escape -- would escape the tags
it had just written. A newsletter is model output arriving in the user's mail client, so the
rule here is the same one `digest.py` states: config is trusted, model output is not.
"""
import html as htmllib
import re

ACCENT = "#2563eb"


def esc(s: str) -> str:
    return htmllib.escape(str(s or ""), quote=True)


def _inline(text: str) -> str:
    """Inline markers on ALREADY-ESCAPED text.

    Links first: a title containing an asterisk would otherwise have half of it eaten by
    the emphasis pass before the link was seen. The href is quoted and checked -- a
    `javascript:` URL in a newsletter is the one genuinely dangerous thing a model could
    write here, and it costs one condition to refuse it.
    """
    def link(m):
        label, href = m.group(1), m.group(2).strip()
        # The text was escaped on the way in, so `&amp;` in a query string is already
        # correct for an attribute; only the scheme needs judging.
        if not re.match(r"^(https?:|mailto:)", href, re.I):
            return label
        return "<a href='%s' style='color: %s;'>%s</a>" % (href, ACCENT, label)

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"`([^`]+)`",
                  "<code style='background: #f4f4f5; padding: 1px 4px; "
                  "border-radius: 3px; font-size: 90%;'>\\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", text)
    # A bare URL on its own becomes a link. Models write them in prose constantly, and an
    # unclickable address in an email read on a phone is an address nobody visits.
    text = re.sub(r"(?<!['>])\b(https?://[^\s<]+[^\s<.,;:!?)])",
                  "<a href='\\1' style='color: %s;'>\\1</a>" % ACCENT, text)
    return text


def body_html(markdown: str, accent: str = ACCENT) -> str:
    """The model's markdown as the body of a house-style email.

    Block level, in the order a line is tested: fence, heading, rule, list item, blank,
    paragraph. Anything unrecognised is a paragraph -- an email that drops a line it did
    not understand is worse than one that shows it plainly.
    """
    out = []
    lst = None          # 'ul' | 'ol' | None
    para: list[str] = []
    fence: list[str] | None = None

    def close_para():
        nonlocal para
        if para:
            out.append("<p style='line-height: 1.6; margin: 0 0 14px 0;'>%s</p>"
                       % _inline("<br>".join(para)))
            para = []

    def close_list():
        nonlocal lst
        if lst:
            out.append("</%s>" % lst)
            lst = None

    for raw in (markdown or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()

        if line.strip().startswith("```"):
            if fence is None:
                close_para()
                close_list()
                fence = []
            else:
                out.append(
                    "<pre style='background: #f4f4f5; padding: 12px; border-radius: 6px; "
                    "overflow-x: auto; font-size: 13px; line-height: 1.45;'>%s</pre>"
                    % esc("\n".join(fence)))
                fence = None
            continue
        if fence is not None:
            fence.append(raw)
            continue

        head = re.match(r"^(#{1,4})\s+(.*)$", line)
        if head:
            close_para()
            close_list()
            level = len(head.group(1))
            text = _inline(esc(head.group(2)))
            if level <= 2:
                # SECTION HEADERS, in the digest's shape: small, uppercase, tracked. The
                # brief's own `#` title is dropped by the caller, so the first heading
                # here is a section rather than a second title.
                out.append("<h2 style='color: %s; margin: 30px 0 10px 0; font-size: 15px; "
                           "text-transform: uppercase; letter-spacing: 1px;'>%s</h2>"
                           % (accent, text))
            else:
                out.append("<h3 style='color: #1a1a1a; margin: 20px 0 6px 0; "
                           "font-size: 15px;'>%s</h3>" % text)
            continue

        if re.match(r"^\s*([-*_])\s*\1\s*\1[\s\-*_]*$", line):
            close_para()
            close_list()
            out.append("<hr style='border: none; border-top: 1px solid #e5e5e5; "
                       "margin: 24px 0;'>")
            continue

        item = re.match(r"^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$", line)
        if item:
            close_para()
            want = "ul" if item.group(1) else "ol"
            if lst != want:
                close_list()
                out.append("<%s style='margin: 0 0 14px 0; padding-left: 22px; "
                           "line-height: 1.6;'>" % want)
                lst = want
            out.append("<li style='margin: 0 0 6px 0;'>%s</li>"
                       % _inline(esc(item.group(3))))
            continue

        if not line.strip():
            close_para()
            close_list()
            continue

        # A line inside a paragraph. Joined with <br> rather than a space because a model
        # writing a list of one-line facts without bullets means them to stay on their
        # own lines, and rewrapping them reads as one run-on sentence.
        para.append(esc(line.strip()))

    if fence is not None:            # unterminated fence: show what there was
        out.append("<pre style='background: #f4f4f5; padding: 12px; "
                   "border-radius: 6px; overflow-x: auto;'>%s</pre>"
                   % esc("\n".join(fence)))
    close_para()
    close_list()
    return "\n".join(out)


def strip_title(markdown: str) -> tuple[str, str]:
    """Pull a leading `# Title` off, so it can become the heading instead of a duplicate.

    Only a FIRST-LINE h1, and only one: a title in the middle of a brief is a section.
    """
    lines = (markdown or "").lstrip().split("\n")
    if lines and re.match(r"^#\s+\S", lines[0]):
        return lines[0].lstrip("# ").strip(), "\n".join(lines[1:]).lstrip("\n")
    return "", markdown or ""


def page(subject: str, markdown: str, date_str: str = "",
         byline: str = "", accent: str = ACCENT,
         footer: str = "") -> str:
    """The whole email: house shell, heading, the date, then the rendered body.

    NO BYLINE BY DEFAULT. `digest.py` signs its own "curated by Party" because it is a
    newsletter; this same function also carries `sendmail.py`, which is how an agent
    mails the user a cloud-spend verdict — and a budget report signed "curated by Party" reads
    as a newsletter about his own money. The caller says if it wants one.
    """
    title, rest = strip_title(markdown)
    heading = title or subject
    parts = [
        "<html><body style='font-family: -apple-system, BlinkMacSystemFont, sans-serif; "
        "max-width: 600px; margin: 0 auto; padding: 20px; color: #333;'>",
        "<h1 style='color: #1a1a1a; border-bottom: 2px solid %s; padding-bottom: 10px; "
        "font-size: 22px;'>%s</h1>" % (accent, esc(heading)),
    ]
    if date_str or byline:
        parts.append("<p style='color: #666; margin-bottom: 24px; font-size: 13px;'>"
                     "%s</p>" % esc(" — ".join(x for x in (date_str, byline) if x)))
    parts.append(body_html(rest, accent))
    if footer:
        parts.append(footer)
    parts.append("</body></html>")
    return "\n".join(parts)
