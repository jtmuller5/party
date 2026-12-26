"""party-status: every party and how it is going, in one plain text short enough for an SMS.

    party-status             # at most 590 characters
    party-status --max 300

Those going on get a line each, the ones that need you first. Those that ended are only
counted. Plain ASCII, because one other character more than doubles what an SMS costs.
"""
from __future__ import annotations

import argparse
import time
import unicodedata

from . import client
from .client import ServerError, die

MAX = 590        # one text of 600, with room for the "(late) " Gus may put in front
TITLE = 28
SHORTEST = 20    # characters: less of a headline than this says nothing
SWAPS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "..."})


def plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").translate(SWAPS))
    return " ".join(text.encode("ascii", "ignore").decode().replace("*", "").replace("`", "").split())


def cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit - 2]
    if " " in head and text[limit - 2] != " ":
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,.;:-") + ".."


def ago(then: float, now: float) -> str:
    s = max(0, now - then)
    return f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def state(p: dict, now: float) -> str:
    asks = p.get("questions") or 0
    said = [f"{asks} question{'s' * (asks > 1)} for you"] if asks else []
    if p["status"] == "stalled":
        said.append("STUCK")
    elif p.get("crashing"):
        said.append("in review")
    elif p.get("agents_working"):
        said.append(f"{p['agents_working']} working")
    elif p.get("coordinator_busy"):
        said.append("planning")
    else:
        said.append("nobody working")
    return ", ".join([*said, ago(p["updated_at"], now) + " ago"])


def overview(parties: list[dict], now: float, limit: int = MAX) -> str:
    going = [p for p in parties if p["status"] in ("running", "stalled")]
    going.sort(key=lambda p: (not p.get("questions"), p["status"] != "stalled", -p["updated_at"]))
    ended = len(parties) - len(going)
    first = (f"{len(going)} part{'y' if len(going) == 1 else 'ies'} going" if going else "No parties going") + (
        f", {ended} ended" if ended else "") + "."
    lines = [f"{n}. {cut(plain(p['title']) or 'Untitled', TITLE)} ({state(p, now)})" for n, p in enumerate(going, 1)]

    def size(ls: list[str]) -> int:
        return len("\n".join([first, *ls]))

    if size(lines) > limit:
        while lines and size([*lines, f"+{len(going)} more"]) > limit:
            lines.pop()
        return "\n".join([first, *lines, f"+{len(going) - len(lines)} more"])[:limit]
    # What is left goes to the headlines: an equal share each, and what a short one leaves to the next.
    news = [plain((p["status"] == "stalled" and p.get("note")) or p.get("headline") or "") for p in going]
    room = limit - size(lines)
    for left, i in zip(range(len(going), 0, -1), sorted(range(len(going)), key=lambda i: len(news[i]))):
        share = room // left - 2     # ": "
        if news[i] and (share >= SHORTEST or len(news[i]) <= share):
            said = ": " + cut(news[i], share)
            lines[i] += said
            room -= len(said)
    return "\n".join([first, *lines])


def main() -> None:
    ap = argparse.ArgumentParser(prog="party-status", description="Every party and how it is going, in one short text.")
    ap.add_argument("--max", type=int, default=MAX, help=f"characters at most (default {MAX})")
    args = ap.parse_args()
    if args.max < 60:
        die("--max must be 60 or more", 2)
    try:
        parties = client.call("GET", "/parties", timeout=10)
    except ServerError as e:
        die(str(e))
    print(overview(parties, time.time(), args.max))


if __name__ == "__main__":
    main()
