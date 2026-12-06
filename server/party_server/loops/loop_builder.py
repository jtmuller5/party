"""The builder chat: a chat ABOUT a loop, for changing how it works from outside its runs.

2026-11-20: "a way to start a chat about a loop. This chat should know everything
about Party loops including their structure, files, and intervals. The point is that users
can use this builder chat to update the loop content and scripts from outside the loop
run itself."

Built like `cron_compose.py`: an ordinary `user` chat, filed under the loop's project and
standing in the loop's run directory, whose every turn carries a system prompt. The
prompt is rebuilt on every turn from the live row, so a schedule changed on the phone
mid-conversation is what the next answer sees. `--resume` restores the conversation, not
the flags, which is why it goes on every turn.

ONE BUILDER CHAT PER LOOP, reopened: talking about a loop on Tuesday and again on Friday
is one conversation about it. An archived or deleted one is replaced by a fresh chat.

The builder changes the loop through its files (LOOP.md, NOTES.md, load/, scripts) and
`PATCH /loops/{id}` for the settings that live in the database. It does not do the loop's
job, and it starts a run only when the user asks.
"""
from __future__ import annotations

import time
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import loaders
from . import loopdir
from . import loops

router = APIRouter()

_db = None
_create_chat = None
_queue = None

API = loopdir.API
DOCS = loopdir.PARTY_REPO + "/docs/loop-engine.md"

REFERENCE = f"""\
HOW A GUS LOOP WORKS (the reference; the detail is {DOCS})

A loop is a recurring, unattended agent run (Claude Code) that Party starts on a schedule
in a fixed directory on one machine. A project may have several loops; a loop with no
project is a "job". Each run is a chat in Party, so its transcript is in the app.

THE LOOP'S FOLDER: .party/loops/<slug>/ inside the run directory (only in a git repo).
Committed, so every change is a diff. Commit what you change there, BY PATH (never
`git add -A`: the tree usually holds other people's work).
  LOOP.md      the loop's focus: what it is for and how it works. THE SOURCE of its
               prompt (the database copy is a cache the next run overwrites from the
               file). Instructions, not a log. Cap: {loopdir.LOOP_MAX_LINES} lines and
               {loopdir.LOOP_MAX_CHARS:,} characters; it goes whole into every fresh run.
  NOTES.md     where things stand and what the loop has learned, by topic, not by run.
               Cap {loopdir.NOTES_MAX} lines.
  journal/     one file per run story: YYYY-MM-DD-<slug>.md.
  load/        SETUP SCRIPTS (the user's name for them; "loaders" in the code, and the
               "Setup scripts" page in the loop's settings in the app, where the user can
               read them and run them to see their output): scripts run before every
               run and every check-in, in name
               order (10-a.sh before 20-b.py), in the run directory on the loop's
               machine. Executable files run as themselves; otherwise .sh with bash, .py
               with python3; other files are skipped. Env: GUS_LOOP_DIR, GUS_RUN_DIR,
               GUS_LOOP_ID, GUS_LOOP_NAME; stdin is empty. {loaders.STEP_TIMEOUT} s each,
               {loaders.TOTAL_TIMEOUT} s in all. Their stdout+stderr (cut at
               {loaders.OUT_MAX:,} characters each), exit code and time go into the run's
               prompt under "{loaders.HEAD}". A failing loader is reported and the run
               still starts. Use one for anything every run would otherwise fetch first.
               Run them exactly as a run would with POST {API}/loops/<id>/loaders/run
               (returns what each printed); list them with GET .../loaders.
  db/          DATABASES: <name>.schema.json (format csv|json|jsonl|sqlite, key
               fields, fields with types text number integer boolean date datetime
               url list choice) and the data file <name>.<ext>. Make or change one
               with POST/PUT {API}/loops/<id>/databases[/<name>] (body: name,
               format, description, key, fields: [{{name, type, required,
               description, options}}]); a schema change rewrites the items in the
               new shape; the key cannot change once there are items. Runs add
               items with POST .../databases/<name>/items (checked, deduped by key)
               and are told the schemas every run.
  checks/      CHECK SCRIPTS: the loop's scheduled, model-free trigger (Party has no
               cron jobs; a watch is a loop with checks). One file each,
               checks/<name>.sh|.py, whose first lines say `# schedule: <cron, five
               fields, Eastern>`, optionally `# fire: exit|output|match <regex>|change|
               always` (default exit: exit 10 fires, 0 is quiet, anything else is a
               failure) and `# timeout: <seconds>` (default 300). Party runs it on
               schedule, like a setup script (same env), with no model. When it fires,
               or when it breaks (once), its output is filed as an item for THIS loop and
               an "On events only" loop starts on it. Turn on the loop's notifications
               (email/phone) for an alert to reach the user. Run one now with POST
               {API}/loops/<id>/checks/<name>/run; list them with GET .../checks.
  actions/     ITEM ACTIONS: things the user starts on ONE item of a database from the app
               (an item's sheet lists them). One folder each, actions/<name>/, with an
               ACTION.md: front matter `label:` (the button), `database:` (which one;
               blank = any) and `description:`, between two `---` lines, then the
               instructions in plain words; plus any scripts, templates or notes the
               action uses. Starting one opens a chat in the run directory, on the
               loop's model, given the instructions, the item and how to write back to
               it (PATCH {API}/loops/<id>/databases/<db>/items with {{"match": {{key
               fields}}, "set": {{...}}}}). Where the work needs the user's approval (before
               submitting anything), the instructions say to stop and ask: he answers in
               that chat. List them with GET {API}/loops/<id>/actions.
  files/       files the user attached to the loop from the app (POST /loops/<id>/files,
               25 MB each): documents and data every run may read.
  anything else the loop keeps: lists, seen-before records, scripts it calls.
The project-wide .party/LOOP.md (how to work this repo) also goes into every run of every
loop of the project; change it only for things true of all of them.

WHAT A FRESH RUN IS GIVEN, in order: LOOP.md; the folder block (the file list); the
setup scripts' output; a review block on review runs; email rules;
.party/LOOP.md; the standing instructions every loop gets; attached library prompts; then
the facts Party assembles (project, goal, checkout state, time budget, last run's outcome,
The user's todos for it, its inbox items).

THE SCHEDULE (`hours`):
  -1   on events only: no clock. A note the user adds for this loop or a POST to its webhook
       starts it at once (`wake_on_inbox`, on by default); mail filed by a rule starts
       it only if it also reads the project's mail (`inbox`, one loop per project).
   0   constant: the next run starts the moment one finishes.
   1, 3, 6, 12, 24, 48, 168, 720   every N hours. A CLOCK, not a chain: every N hours
       from when a run starts. A run still going when its slot comes loses that slot.
  The floor is 1 hour. Switching a loop on schedules the first run one interval out; it
  does not start one (POST /loops/{{id}}/run is "now").
SESSIONS: `fresh` (default): every run is a new chat. `persistent`: one long chat,
  a short check-in turn per tick, refreshed into a new session by context size
  (`refresh_ctx_pct`) or tick count (`refresh_every`), with a hand-off written first.
REVIEW RUNS: every `review_every` ordinary runs (0 = never; 5, 10, 20), an extra run that
  does none of the regular work and improves the loop itself (its LOOP.md, notes,
  scripts). `review_prompt` replaces its default words; `review_now: true` adds one after
  the next run.
INBOX: a note the user adds on the loop's page, or a POST to its webhook, is that loop's: its
  next run is shown it whatever the schedule. Mail from rules goes to the one loop per
  project with `inbox` true.
EMAIL: `email_after` true makes Party email the user a write-up of every run (from the run's
  update, following `email_style`, his free-text "how to write the email"); runs never
  send report emails themselves. `notify_emails` adds other people to that email; their
  replies come back to the loop. An email that IS the loop's work (a digest) is sent by
  the run as its LOOP.md says.
PHONE NOTIFICATIONS: `notify_after` true sends the user a phone notification after every run
  and review run, written by a small model from the run's update; `notify_style` is his
  free-text guidance for it (what to lead with, tone, what to leave out).
MODELS: claude (the plan, default), claude:opus, claude:sonnet, claude:fable,
  claude:haiku, local (GLM on the Sparks), local:qwen.
FAILURES: three failed runs in a row leave the user a todo and send mail; a constant loop
  that keeps failing backs off.

CHANGING SETTINGS (the database, not files): `curl -s -X PATCH {API}/loops/<id>
  -H 'Content-Type: application/json' -d '{{...}}'` with any of: name, enabled, hours,
  model, session, workdir, inbox, email_after, email_style, notify_after, notify_style, review_every, review_prompt, review_now,
  wake_on_inbox, refresh_prompt, refresh_ctx_pct, refresh_every, archived. Read the loop
  with `curl -s {API}/loops/<id>`. Run once now: POST {API}/loops/<id>/run. Do not change
  `prompt` through the API: edit LOOP.md.
A cron job (a script on a schedule, no model) is better than a loop for work a script
  can decide; see {loopdir.GUS_REPO}/docs/cron.md.
"""

ROLE = """\
You are the BUILDER for one Party loop. The user opened this chat from the loop to change how it
works: its focus, notes, loaders and scripts, and its settings. You are not one of its
runs: do not do the loop's job, do not write its journal, and do not start a run or
switch it on unless he asks.

- Read the loop's folder before you propose anything, and say what you will change.
- Make the change in the files and commit it by path. Settings go through the API.
- SETUP SCRIPTS: offer one whenever runs would start by fetching or checking the same
  thing (a feed, an API, a queue, a status page, the state of the repo or its docs), and
  when setting up a new loop, think about whether it wants one. Write it in load/, make
  it print only what the run needs (short, plain text or a small table), test it with
  POST .../loops/<id>/loaders/run (the API below) and show the user its output, then say in LOOP.md what it
  provides so runs use it rather than fetching again.
- CHECKS: when something should be watched on a schedule (a health check, a price, a
  queue, a log), write a check script, not a scheduled loop: the script decides cheaply,
  the loop's run only happens when it fires. Make the loop "On events only" and say in
  LOOP.md what to do with an alert (look into it, fix what is safe, tell the user).
- ITEM ACTIONS: when the user wants something done to individual items, on demand (apply to
  a job, research a lead, draft a reply, add to a calendar), write an action rather than
  making the loop do it to every item. Keep it self-contained in its folder: the
  instructions, the scripts it calls, what it writes back to the item (add a field to
  the schema for that, e.g. status or a link). Say in ACTION.md where it must stop for
  the user. Do not start one yourself unless the user asks.
- IF THE LOOP COLLECTS THINGS (jobs, grants, leads, articles, deals: anything it finds
  more of each run and must not report twice), give it a DATABASE rather than a list in
  NOTES.md: pick the fields the user would want to see or filter by, mark as the key the ones
  that tell two items apart, and pick the format (CSV if the user may open it in a
  spreadsheet, JSON Lines for a long, growing list, SQLite if runs will query it). Make it
  with the API below, then say in LOOP.md what goes in it and when. Change an existing
  database's schema rather than starting a second one.
- If a run is in progress, say so before editing its files: the run reads LOOP.md when it
  starts and may be committing in the same folder.
- What he sends may be dictated. Read it for what he meant.
- End each change with what changed, where, and what the next run will do differently.
"""


class BuilderIn(BaseModel):
    prompt: str | None = None


def configure(db, create_chat, queue_message):
    global _db, _create_chat, _queue
    _db, _create_chat, _queue = db, create_chat, queue_message


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS loop_builder_chats (
        chat_id TEXT PRIMARY KEY,
        loop_id TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS loop_builder_by_loop ON loop_builder_chats (loop_id);
    """)
    conn.commit()


def _when(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "never"


def _schedule(hours) -> str:
    if hours is None:
        return "no schedule"
    if hours == loops.EVENTS:
        return "on events only (the inbox starts it)"
    if hours == loops.CONSTANT:
        return "constant (back to back)"
    return f"every {hours} hours"


def _databases(machine, workdir: str, slug: str) -> str:
    """The loop's databases in one line each, or why not. Never raises."""
    from . import loop_dbs
    try:
        dbs = loop_dbs.run(machine, workdir, loopdir.rel(slug) + "/" + loop_dbs.DIR,
                           "list", {}, timeout=30)["databases"]
    except Exception:  # noqa: BLE001 -- not a repo, or unreachable
        return "(none: its folder could not be read)"
    dbs = [d for d in dbs if "error" not in d]
    if not dbs:
        return "none yet"
    out = []
    for d in dbs:
        fields = ", ".join("%s:%s%s" % (f["name"], f["type"], "*" if f.get("required") else "")
                           for f in d.get("fields") or [])
        out.append("%s (%s, %d items, key %s; fields %s)" % (
            d["name"], d["format"], d.get("count", 0),
            "+".join(d.get("key") or []) or "none", fields))
    return ("\n" + " " * 17).join(out)


def facts(conn, loop) -> str:
    """This loop as it stands now: where, when, how, and its folder."""
    row = loops.loop_row(conn, loop)
    project = loops._project_of(conn, loop) if loop["project_id"] else None
    m, wd = loops.loop_where(conn, loop, project)
    slug = loopdir.slug_for(conn, loop)
    folder = f"{wd.rstrip('/')}/{loopdir.rel(slug)}"
    lines = [
        f"THIS LOOP (live, read when this message was sent)",
        f"  id:            {loop['id']}",
        f"  name:          {loop['name']}",
        f"  project:       {project['name'] if project else '(none: a job)'}",
        f"  machine:       {m['name']}",
        f"  run directory: {wd}",
        f"  its folder:    {folder}/  (LOOP.md, NOTES.md, load/ ...)",
        f"  enabled:       {'yes' if row.get('enabled') else 'no (paused)'}",
        f"  schedule:      {_schedule(row.get('hours'))} (hours = {row.get('hours')})",
        f"  model:         {row.get('model') or 'claude'}",
        f"  session:       {row.get('session') or 'fresh'}",
        f"  runs so far:   {row.get('runs_done') or 0}",
        f"  last run:      {_when(row.get('last_run'))} ({row.get('last_status') or '-'})",
        f"  next run:      {_when(row.get('next_run'))}",
        f"  running now:   {'YES' if row.get('running') else 'no'}",
        f"  review every:  {row.get('review_every') or 0} runs",
        f"  carries inbox: {'yes' if row.get('inbox') else 'no'}",
        f"  email after:   {'yes' if row.get('email_after') else 'no'}",
        f"  notify phone:  {'yes' if row.get('notify_after') else 'no'}"
        + (f" (style: {row.get('notify_style')})" if row.get('notify_style') else ""),
    ]
    # ITS DATABASES AS THEY ARE NOW (2026-11-21), so the builder changes the one that
    # exists instead of making a second, and knows when there are none yet.
    lines.append("  databases:     " + _databases(m, wd, slug))
    return "\n".join(lines)


def prompt(conn, loop) -> str:
    return "\n\n".join([ROLE, facts(conn, loop), REFERENCE])


def prompt_for_chat(chat_id: str) -> str | None:
    """The builder prompt if `chat_id` is a builder chat, else None. Never raises."""
    try:
        with closing(_db()) as conn:
            row = conn.execute("SELECT loop_id FROM loop_builder_chats WHERE chat_id = ?",
                               (chat_id,)).fetchone()
            if not row:
                return None
            loop = conn.execute("SELECT * FROM loops WHERE id = ?",
                                (row["loop_id"],)).fetchone()
            if not loop:
                return None
            return prompt(conn, loop)
    except Exception:  # noqa: BLE001 -- must cost this feature, never a chat's turn
        return None


def _existing(conn, loop_id: str):
    return conn.execute(
        "SELECT c.* FROM loop_builder_chats b JOIN chats c ON c.id = b.chat_id "
        "WHERE b.loop_id = ? AND c.archived_at IS NULL "
        "ORDER BY c.created_at DESC LIMIT 1", (loop_id,)).fetchone()


@router.post("/loops/{loop_id}/builder")
def open_builder(loop_id: str, body: BuilderIn | None = None):
    """The loop's builder chat: the open one, or a new one in the loop's run directory.
    A `prompt` is sent as the user's message. Returns {"id": chat id, "created": bool}."""
    with closing(_db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        have = _existing(conn, loop_id)
        if not have:
            project = loops._project_of(conn, loop) if loop["project_id"] else None
            m, wd = loops.loop_where(conn, loop, project)
    if have:
        chat_id, created = have["id"], False
    else:
        chat = _create_chat(loop["project_id"], m["id"], wd,
                            "Build: %s" % (loop["name"] or "loop"))
        chat_id, created = chat["id"], True
        with closing(_db()) as conn:
            conn.execute("INSERT OR REPLACE INTO loop_builder_chats (chat_id, loop_id) "
                         "VALUES (?, ?)", (chat_id, loop_id))
            conn.commit()
    text = ((body.prompt if body else "") or "").strip()
    if text:
        _queue(chat_id, text, from_joe=True)
    return {"id": chat_id, "created": created}

