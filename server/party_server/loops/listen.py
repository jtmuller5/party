"""Listening loops: a loop with no schedule that runs when something lands in its inbox.

2026-10-14: he wanted a long-running session that only reacts -- a chat that sits
idle until mail, a note or a filed item arrives, and does not also run every three hours.
This replaced the ADMIN LOOP (2026-09-30), a role that woke a scheduled loop on mail as
well as its clock. Two ways for one loop to be started, behind a flag that was not its
interval, turned out to be one too many: "On events only" is now an interval like any
other (`loops.EVENTS`), and it is the only kind of loop the inbox starts.

A listening loop is the project's inbox reader (`loops.inbox`), at most one per project,
because a loop that is woken by mail and cannot see it would start, find nothing and stop.
Picking "On events only" hands it the inbox; moving the inbox elsewhere afterwards leaves
it with nothing to hear, and the tile stops saying it is listening.

`loops.wake` is the reaction, a flag on disk rather than a direct call, because the loop
is often busy when mail lands:

    something lands in the project's inbox  ->  wake = 1, and try to start a run now
    a run of that loop starts (any reason)   ->  wake = 0, it is about to be shown it
    the loop was busy / the GPU was capped   ->  wake stays, `_tick` asks again in 60 s

A PAUSED listening loop is not woken: paused means paused, and the mail is there when it
is switched back on.

What does NOT wake it: a repeat of an alert already on file. `inbox.poll_account` only
reports new rows and reopened conversations, so one Sentry issue mailing forty times is
one run, not forty.

Imported by `loops`, so `loops` itself is imported lazily here.
"""

import threading
from contextlib import closing

from fastapi import HTTPException

# One wake pass at a time: the mail poller, the note endpoint and the loop clock all
# call it, and two passes reading "free" for the same loop would start it twice.
_PASS = threading.Lock()

# Kept in step with `loops.EVENTS`; repeated here because `loops` imports this module.
EVENTS = -1

LISTEN_BLOCK = (
    "--- a listening loop ---\n"
    "This loop has no schedule. It runs only when something lands in the project's "
    "inbox (mail, a note, an item filed to the project) or when the user starts it. Deal with "
    "what arrived, close each item when it is handled, and leave anything that needs the user "
    "as a todo for him. A run with nothing to do is fine: say so and stop.")

OWN_BLOCK = (
    "--- a loop started by what is sent to it ---\n"
    "This loop has no schedule. It runs when a note is added for it or its webhook is "
    "called (another loop reads the project's mail), or when the user starts it. Deal with "
    "what arrived, close each item when it is handled, and leave anything that needs the user "
    "as a todo for him. A run with nothing to do is fine: say so and stop.")

MANUAL_BLOCK = (
    "--- a loop the user starts ---\n"
    "This loop has no schedule, and new inbox items do not start it: it runs when the user "
    "starts it. Deal with what is in the inbox below, close each item when it is "
    "handled, and leave anything that needs the user as a todo for them.")

WOKEN_BLOCK = (
    "--- why this run started ---\n"
    "Something just arrived in the project's inbox (listed below). Deal with that, and "
    "close it when it is handled.")



def is_listening(loop) -> bool:
    """On events only, and holding the inbox. Not whether it is switched on: the tile
    shows a paused listener too, dimmed."""
    return loop["hours"] == EVENTS and "inbox" in loop.keys() and bool(loop["inbox"])


def wakes(loop) -> bool:
    """Whether something new in the inbox starts this loop: listening, and its
    "New inbox items" trigger is on (`loops.wake_on_inbox`, 2026-11-21)."""
    return is_listening(loop) and bool(loop["wake_on_inbox"] if "wake_on_inbox" in loop.keys() else 1)


def wakes_on_own(loop) -> bool:
    """Whether an item filed for THIS loop (a note from its page, its webhook) starts it:
    On events only and the switch on. Reading the project's inbox is not needed for its
    own items."""
    return (loop["hours"] == EVENTS
            and bool(loop["wake_on_inbox"] if "wake_on_inbox" in loop.keys() else 1))


def wake_loop(loop_id: str) -> None:
    """Something was filed for this one loop: wake it if it starts on new items."""
    try:
        from . import loops
        with closing(loops._db()) as conn:
            n = conn.execute(
                "UPDATE loops SET wake = 1 WHERE id = ? AND hours = ? AND enabled = 1 "
                "AND COALESCE(wake_on_inbox, 1) = 1", (loop_id, EVENTS)).rowcount
            conn.commit()
        if n:
            wake_pass()
    except Exception:  # noqa: BLE001
        pass


def _woken(conn, chat_id: str) -> bool:
    if not chat_id:
        return False
    r = conn.execute("SELECT woken FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return bool(r and r["woken"])


def woken_block(conn, loop, chat_id: str) -> str:
    return WOKEN_BLOCK if _woken(conn, chat_id) else ""


def prompt_block(conn, loop, chat_id: str = "") -> str:
    """What a listening loop's full prompt says about how it runs, and about this run."""
    if loop["hours"] != EVENTS:
        return ""
    if not wakes_on_own(loop):
        return MANUAL_BLOCK
    woke = woken_block(conn, loop, chat_id)
    head = LISTEN_BLOCK if is_listening(loop) else OWN_BLOCK
    return head + ("\n\n" + woke if woke else "")


def wake(project_ids) -> None:
    """Something landed in these projects' inboxes: wake their listening loops.

    Called by `inbox` through a hook, off its own thread or a request. Never raises --
    a wake that fails must not cost the poll that found the mail.
    """
    ids = [p for p in set(project_ids or []) if p]
    if not ids:
        return
    try:
        from . import loops
        with closing(loops._db()) as conn:
            marks = ",".join("?" * len(ids))
            n = conn.execute(
                "UPDATE loops SET wake = 1 WHERE hours = ? AND inbox = 1 AND enabled = 1 "
                "AND COALESCE(wake_on_inbox, 1) = 1 AND project_id IN (%s)" % marks, (EVENTS, *ids)).rowcount
            conn.commit()
        if n:
            wake_pass()
    except Exception:  # noqa: BLE001
        pass


def wake_pass() -> None:
    """Start every woken listening loop that is free. The ones that are not keep the flag."""
    from . import loops
    with _PASS:
        with closing(loops._db()) as conn:
            rows = conn.execute(
                "SELECT l.id, l.project_id FROM loops l "
                "JOIN projects p ON p.id = l.project_id "
                "WHERE l.wake = 1 AND l.enabled = 1 AND l.hours = ? "
                "  AND COALESCE(l.wake_on_inbox, 1) = 1 "
                "  AND p.archived_at IS NULL", (EVENTS,)).fetchall()
            ready = []
            for r in rows:
                # NOTHING OPEN ANY MORE: the run that was going when it arrived closed
                # it, or the user swiped it away. A run started now would find an empty inbox.
                # Its own items, and the project's if it reads the inbox.
                if conn.execute("SELECT 1 FROM inbox_items i JOIN loops l ON l.id = ? "
                                "WHERE i.project_id = ? AND i.state = 'open' AND "
                                "(i.loop_id = l.id OR (i.loop_id IS NULL AND l.inbox = 1)) "
                                "LIMIT 1", (r["id"], r["project_id"])).fetchone():
                    ready.append(r["id"])
                else:
                    conn.execute("UPDATE loops SET wake = 0 WHERE id = ?", (r["id"],))
            conn.commit()
        for lid in ready:
            try:
                loops.start_run(lid, reason="woken by the inbox", wake=True)
            except HTTPException:
                # Busy, refreshing or the local model is capped: the flag stays, and
                # the clock asks again next tick.
                pass
            except Exception:  # noqa: BLE001 -- one loop must not stop the rest
                pass
