#!/usr/bin/env python3
"""Ideas -- a project's backlog of things the loop could TRY.

Asked 2026-09-13: "multiple ideas come up at once, several hours to test each, I
don't want to lose or forget ideas that came out during past discussions." Todos
(`server/todos.py`) are what a run needs the user FOR; this is the mirror in the other
direction -- what the loop could try on its own, when nothing more pressing is in its
plan.

WHY NOT THE INBOX. The inbox is right for mail: an open item is shown every run until it
is closed, because a message someone sent deserves that persistence. An idea is not a
message -- it is a candidate, and a run that has already tried it and written down why it
did not pan out should never be asked to look at it again as if it were new.

WHY NOT PLAN.md. A hackathon project throws up several ideas in one sitting and each
takes hours to test. PLAN.md lives in the repo, is invisible from the phone, and the
model prunes it as the plan moves on -- exactly the pruning that loses an idea nobody
got round to. This table survives the plan that forgot it.

They are shown to a run as ADVICE, never an instruction: "when your plan has nothing more
pressing, take the top one." A run is never told to drop what it is doing for an idea, and
is told never to delete one -- "we tried that, here is why" is the value of the list.
"""
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

_db = None

# The idea itself must fit on one phone line, the same reasoning as todos.py's TEXT_MAX --
# the hunch goes in `why`, anything longer in `detail`.
TEXT_MAX = 120
WHY_MAX = 300
STATUSES = ("open", "testing", "done", "dropped")
SOURCES = ("joe", "run")


def configure(db):
    global _db
    _db = db


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS project_ideas (
        id         TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        text       TEXT NOT NULL,                  -- the idea, one line
        why        TEXT NOT NULL DEFAULT '',       -- the hunch, two sentences
        detail     TEXT NOT NULL DEFAULT '',       -- anything longer
        status     TEXT NOT NULL DEFAULT 'open',   -- open | testing | done | dropped
        result     TEXT NOT NULL DEFAULT '',       -- what testing showed; required to leave testing
        source     TEXT NOT NULL DEFAULT 'joe',    -- joe | run
        chat_id    TEXT,                           -- the chat it came from, if any
        priority   INTEGER NOT NULL DEFAULT 0,     -- higher first among open ones
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        status_at  REAL NOT NULL                   -- when status last changed
    );
    CREATE INDEX IF NOT EXISTS project_ideas_by_project ON project_ideas(project_id, status);
    """)
    conn.commit()


class IdeaIn(BaseModel):
    text: str
    why: str | None = None
    detail: str | None = None
    source: str = "joe"
    chat_id: str | None = None
    priority: int = 0


class IdeaPatch(BaseModel):
    text: str | None = None
    why: str | None = None
    detail: str | None = None
    status: str | None = None
    result: str | None = None
    priority: int | None = None


def _validate_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise HTTPException(400, "an idea needs text")
    if len(text) > TEXT_MAX:
        raise HTTPException(
            400,
            "the idea must fit in %d characters as one line (got %d) -- the hunch "
            "goes in `why`, anything longer in `detail`" % (TEXT_MAX, len(text)))
    return text


def _validate_why(why: str | None) -> str:
    why = (why or "").strip()
    if len(why) > WHY_MAX:
        raise HTTPException(
            400, "why must fit in %d characters (got %d)" % (WHY_MAX, len(why)))
    return why


def _row(r) -> dict:
    return {"id": r["id"], "project_id": r["project_id"], "text": r["text"],
            "why": r["why"], "detail": r["detail"], "status": r["status"],
            "result": r["result"], "source": r["source"], "chat_id": r["chat_id"],
            "priority": int(r["priority"]), "created_at": r["created_at"],
            "updated_at": r["updated_at"], "status_at": r["status_at"]}


def for_project(conn, project_id: str, limit: int = 200) -> list[dict]:
    """Testing first, then open by priority, then done/dropped by when they last changed.

    An idea being tried right now is the one thing worth seeing before anything else; an
    open one worth trying next is ordered by priority so the user's own picks sort above
    whatever a run filed along the way; done and dropped sink, newest change first, so
    "we already tried that" stays reachable without crowding the top of the list.
    """
    sql = ("SELECT * FROM project_ideas WHERE project_id = ? ORDER BY "
           "CASE status WHEN 'testing' THEN 0 WHEN 'open' THEN 1 WHEN 'done' THEN 2 "
           "ELSE 3 END, "
           "CASE status WHEN 'open' THEN -priority ELSE 0 END, "
           "CASE status WHEN 'open' THEN created_at ELSE -status_at END "
           "LIMIT ?")
    return [_row(r) for r in conn.execute(sql, (project_id, limit)).fetchall()]


@router.get("/projects/{project_id}/ideas")
def list_ideas(project_id: str):
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?",
                            (project_id,)).fetchone():
            raise HTTPException(404, "no such project")
        return for_project(conn, project_id)


@router.post("/projects/{project_id}/ideas")
def add_idea(project_id: str, body: IdeaIn):
    """File one. Called by the user from the app, and by a RUN over curl when something comes
    up mid-run that is worth trying later rather than derailing the plan in front of it.
    """
    text = _validate_text(body.text)
    why = _validate_why(body.why)
    if body.source not in SOURCES:
        raise HTTPException(400, "source must be 'joe' or 'run'")
    iid = uuid.uuid4().hex
    now = time.time()
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?",
                            (project_id,)).fetchone():
            raise HTTPException(404, "no such project")
        conn.execute(
            "INSERT INTO project_ideas (id, project_id, text, why, detail, status, "
            "  result, source, chat_id, priority, created_at, updated_at, status_at) "
            "VALUES (?,?,?,?,?,'open','',?,?,?,?,?,?)",
            (iid, project_id, text, why, (body.detail or "").strip(), body.source,
             body.chat_id, body.priority, now, now, now))
        conn.commit()
        r = conn.execute("SELECT * FROM project_ideas WHERE id = ?", (iid,)).fetchone()
    return _row(r)


@router.patch("/ideas/{idea_id}")
def update_idea(idea_id: str, body: IdeaPatch):
    """Move it along, or amend it. Moving to `done` or `dropped` without a `result`
    already set (on the row after this patch is applied) is refused -- see the module
    docstring: a decision with no result recorded is not done, it is still open.
    """
    with closing(_db()) as conn:
        cur = conn.execute("SELECT * FROM project_ideas WHERE id = ?",
                           (idea_id,)).fetchone()
        if not cur:
            raise HTTPException(404, "no such idea")
        current = _row(cur)
        args = [time.time()]
        sets = ["updated_at = ?"]
        if body.text is not None:
            sets.append("text = ?")
            args.append(_validate_text(body.text))
        if body.why is not None:
            sets.append("why = ?")
            args.append(_validate_why(body.why))
        if body.detail is not None:
            sets.append("detail = ?")
            args.append(body.detail.strip())
        if body.priority is not None:
            sets.append("priority = ?")
            args.append(body.priority)
        result = current["result"]
        if body.result is not None:
            result = body.result.strip()
            sets.append("result = ?")
            args.append(result)
        if body.status is not None:
            if body.status not in STATUSES:
                raise HTTPException(
                    400, "status must be one of %s" % ", ".join(STATUSES))
            if body.status in ("done", "dropped") and not result:
                raise HTTPException(
                    400,
                    "write `result` first -- what the test showed is the reason this "
                    "row exists; an idea with no result is not done, it is open")
            sets += ["status = ?", "status_at = ?"]
            args += [body.status, time.time()]
        if sets:
            conn.execute("UPDATE project_ideas SET %s WHERE id = ?" % ", ".join(sets),
                         (*args, idea_id))
            conn.commit()
        r = conn.execute("SELECT * FROM project_ideas WHERE id = ?",
                         (idea_id,)).fetchone()
    return _row(r)


@router.delete("/ideas/{idea_id}")
def delete_idea(idea_id: str):
    """The user's swipe. A run is told in the prompt block never to do this itself."""
    with closing(_db()) as conn:
        conn.execute("DELETE FROM project_ideas WHERE id = ?", (idea_id,))
        conn.commit()
    return {"deleted": idea_id}


def _ago(seconds: float) -> str:
    """How long ago, for the "started N ago" on a testing idea."""
    m = seconds / 60
    if m < 1:
        return "just now"
    if m < 60:
        return "%d min ago" % round(m)
    h = m / 60
    if h < 24:
        return "%s h ago" % ("%g" % round(h, 1))
    d = h / 24
    return "%s d ago" % ("%g" % round(d, 1))


def prompt_block(conn, project_id: str, api: str) -> str:
    """The paragraph a run reads: advice, never an instruction.

    Even when the project has no ideas at all, the block is shown with the POST curl so
    a run is told how to file an idea that comes up mid-run. Without it, a loop would not
    know the table exists or that there is a place to leave ideas for later. The first idea
    has to come from somewhere; this is where it starts (2026-09-13).
    """
    rows = conn.execute(
        "SELECT * FROM project_ideas WHERE project_id = ? ORDER BY "
        "CASE status WHEN 'testing' THEN 0 WHEN 'open' THEN 1 WHEN 'done' THEN 2 "
        "ELSE 3 END, "
        "CASE status WHEN 'open' THEN -priority ELSE 0 END, "
        "CASE status WHEN 'open' THEN created_at ELSE -status_at END",
        (project_id,)).fetchall()
    if not rows:
        return ("Ideas -- this project's backlog of things worth trying. Nothing on it yet.\n"
                "An idea that comes up mid-run goes here, not into your plan and not into a todo:\n"
                "  curl -s -X POST %s/projects/%s/ideas -H 'Content-Type: application/json' "
                "-d '{\"text\":\"one line, under 120 chars\",\"why\":\"the hunch\",\"source\":\"run\"}'\n"
                "The user adds their own from the phone; the next run is shown the list with ids and how to take one." % (api, project_id))
    testing = [r for r in rows if r["status"] == "testing"]
    open_ = [r for r in rows if r["status"] == "open"]
    done = [r for r in rows if r["status"] == "done"]
    dropped = [r for r in rows if r["status"] == "dropped"]
    lines = ["Ideas -- this project's backlog of things worth trying. Advice, not "
             "instructions:"]
    now = time.time()
    for r in testing:
        lines.append("  TESTING  [%s] %s   (started %s)"
                     % (r["id"], r["text"], _ago(now - r["status_at"])))
    shown = open_[:15]
    for r in shown:
        line = "  open     [%s] %s" % (r["id"], r["text"])
        if r["why"]:
            line += " -- %s" % r["why"]
        lines.append(line)
    if len(open_) > len(shown):
        lines.append("  (+%d more open)" % (len(open_) - len(shown)))
    lines.append("  (%d done and %d dropped, with results: curl -s %s/projects/%s/ideas)"
                 % (len(done), len(dropped), api, project_id))
    lines += [
        "When your plan has nothing more pressing, take the top open one. Say so when "
        "you start:",
        "  curl -s -X PATCH %s/ideas/<id> -H 'Content-Type: application/json' "
        "-d '{\"status\":\"testing\"}'" % api,
        "When it is decided, write what you found -- the server refuses done/dropped "
        "without it:",
        "  curl -s -X PATCH %s/ideas/<id> ... -d '{\"status\":\"done\",\"result\":"
        "\"...\"}'   (or \"dropped\")" % api,
        "An idea that comes up mid-run goes here, not into your plan and not into a "
        "todo:",
        "  curl -s -X POST %s/projects/%s/ideas -H 'Content-Type: application/json' "
        "-d '{\"text\":\"one line, under 120 chars\",\"why\":\"the hunch\",\"source\":\"run\"}'" % (api, project_id),
        "Never delete one: \"we tried that, here is why\" is what this list is for.",
    ]
    return "\n".join(lines)
