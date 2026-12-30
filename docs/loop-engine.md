# How loops work

A **loop** is a recurring, unattended Claude Code run in a project's folder, with its own
schedule and its own focus. A project can have none, one or several (a daily build loop and
a weekly review, say). Each run is an ordinary Party chat, answered by the same runner as
the chats you type into, so everything a chat can do a run can do, and you can open any run
and read it. The engine is `server/party_server/loops/`.

The server runs loops only with `loops = true` in its config. Run that on one server only:
two servers with the same loops run every loop twice.

## The project's folder

Every Party project has a `.party/` folder. The loops read it and keep their own part of it:

| Path | What |
|---|---|
| `GOAL.md` | what the project is for and what done looks like |
| `LOOP.md` | how to work the project, for every loop and for hand sessions |
| `PROJECT.md` | how the code is put together: stack, commands, conventions, gotchas |
| `PLAN.md`, `NOTES.md`, `DEPLOY.md` | what is next, what happened, how it ships |
| `loops/<name>/` | one folder per loop: its own `LOOP.md` (the loop's focus, the source of its prompt), its notes, lists and scripts |
| `todos/<id>.json` | the open todos (below) |
| `inbox.md`, `updates.md`, `loops.md` | snapshots Party writes for agents to read (gitignored) |
| `requests/` | questions agents ask you with `party-ask` (gitignored) |

A run edits its loop's `LOOP.md` and keeps notes beside it, so the next run does better.
The folder is committed (except the snapshots), so a loop changing its own instructions
shows up as a diff you can read and revert. The project's `CLAUDE.md` gets a small managed
block that imports `FRAMEWORK.md` and the main docs, so hand sessions see the same picture.

## When a loop runs

`hours` sets the schedule: `1`, `3`, `6`, `12`, `24`, `48`, `168` or `720` hours between
runs, `0` for constantly (the next run starts when one ends), or `-1` for **on events
only**: no schedule, it starts within about half a minute of something landing in the
project's inbox (a mail, a note you leave, a webhook, a check script firing), told what
arrived.

- **Run now** starts one at once. A **burst** runs it N times back to back (1 to 10), with a
  goal, then puts the loop back as it was.
- A run that ends in seconds with almost nothing to say is spaced out (5, 15, 30 minutes),
  and so is a loop that keeps failing; three failures in a row file a todo for you.
- New loops are created paused.

## What a run is told

Party builds each run's prompt from: the loop's `LOOP.md`, the project's `GOAL.md`,
`LOOP.md` and `PROJECT.md`, a standing prompt for every loop (a setting), the open inbox
items, the todos already waiting on you (so it doesn't ask twice) and any answers you gave
since the last run, the todos you left for the agent, the last few runs' updates, how long
runs usually take, and a **starter**: words for the next run only.

Every `review_every` runs (default 10, 0 for never) an ordinary run is followed by a
**review run**, which does no regular work and improves the loop itself: it reads what the
recent runs did, sharpens the loop's `LOOP.md`, scripts what the runs keep doing by hand,
and prunes stale notes.

## Fresh or persistent

A loop's runs are fresh chats by default. With `session: persistent` the loop is one chat
that each run continues (a check-in), so it keeps its context. When the session fills past
a share of its window (`refresh_ctx_pct`, default 60%), or every N check-ins, it is asked
to wrap up: write down what it learned and a hand-off, which the next session starts from.

## After a run

Each run writes an **update**: a short summary for you to read on a phone, written on a
fork of the run's session so the session itself is untouched. Updates show on the loop's
page, and a loop can also send its update as a notification (For you in the app, behind the bell on Parties) or an
email.

## Todos

A todo is something only you can do, that the run should not wait on: a credential, a
purchase, a decision. Runs file them with the `todo` skill's script (`skills/todo/`), which
writes `.party/todos/<id>.json` in the project; a run with no shell can write the file
itself. Party shows each project's open todos on the project and in For you. A task closes
with a tick; a decision is answered by picking an option, and the next run is told the
answer. You can hand any task to an agent with a swipe: a chat in its project does it.

## Check scripts, loaders, webhooks

- **Check scripts**, `.party/loops/<name>/checks/<script>`, headed `# schedule: <cron>`
  (and optionally `# fire: exit|output|match <regex>|change|always` and `# timeout:`), run
  with no model on their schedule. When one fires (by default: exit 10) it files an inbox
  item for the loop, which wakes an on-events loop. A quiet check costs nothing. This is
  how a "watch" is built: a script decides whether anything is wrong, a run looks into it.
- **Loaders**, `.party/loops/<name>/load/`, run before every run; what they print goes
  into the prompt (a feed, a status page, a queue).
- A **webhook**, `POST /hooks/<token>`, files whatever is posted as an inbox item.

## Mail

Mailboxes are listed in the server's config (`[[mailbox]]`: an id, an address, a policy,
and the name of the variable in `mail.env` that holds its app password). Mail rules route
messages to projects. An email's text is written by whoever sent it, so a turn that carries
one runs **restricted**: it can read the folder and tick the inbox, and anything more
becomes a todo for you. Your own replies (from `owner_email`) to a loop's email reach the
loop as answers.

## Safety

- A run sees only the MCP servers its project names (`loop_mcp`): none by default.
- A run is capped in memory (24 GB by default, per project with `memory_max`); a project
  killed twice at its cap earns a higher one, up to a ceiling.
- Runs share the project's checkout; two loops can run at once, so a loop that edits code
  should commit only its own files.
