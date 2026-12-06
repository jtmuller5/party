---
name: loops
description: Create, change, run or explain a project's loops in Party, the recurring unattended agent runs the user uses to work a project (a daily build loop, a weekly review, a loop that watches the project's mail). Use when the user says "make a loop", "set up a loop for X", "run it every N hours", "watch / monitor / react to the mail", "run the loop now", "run it 5 times", "pause / turn on the loop", "change what the loop focuses on", asks how a project's loops work, or when you need Party's loop API for a project (force a file sync, read or write a project doc, read one inbox item in full).
---

# Loops

Party (`~/projects/party`; a phone and Mac app with its own server) shows the user's projects,
and a project can have **loops**: recurring agent runs, each with its own schedule and
focus, in the project's folder. Most projects have none; some have several (a daily build
loop and a weekly review). A loop shows on its project's page in Party. Loops came from
Loopland, which retired on 2026-12-06; the engine is `server/party_server/loops/` and how
it works is `docs/loop-engine.md`.

```bash
B=$(python3 - <<'EOF'
import tomllib, pathlib
d = tomllib.loads((pathlib.Path.home() / ".config/party/server.toml").read_text())
print("http://%s:%s" % (d.get("host", "127.0.0.1"), d.get("port", 8140)))
EOF
)
T=$(cat ~/.config/party/token)          # on the server's machine a run needs no token
PID=$(curl -s -H "Authorization: Bearer $T" $B/projects | jq -r --arg p "$PWD" '.[] | select(.path==$p) | .id')
```

## A loop's files

- `.party/loops/<name>/` (committed): one folder per loop. Its `LOOP.md` is that loop's
  focus, the source of its prompt. A run edits it, and keeps NOTES.md, lists and scripts
  beside it, so the next run does better.
- `.party/loops.md` (gitignored, read-only): each loop's schedule, its run number, when
  its next review run comes, and which prompts go into every run or only review runs.
- Every `review_every` runs (default 10, 0 = off) an ordinary run is followed by a REVIEW
  run, which does no regular work and improves the loop itself.
- Each run is a fresh chat in the folder unless `session` is `persistent`. Only the first
  loop reads the project's mail. Two loops can run at once in the same checkout.
- A scheduled watch is a **check script**, not a cron job: `.party/loops/<name>/checks/`,
  headed `# schedule: <cron>`, run with no model; it starts the loop only when it fires.

## Create one

`POST $B/projects/$PID/loops` with any of:

| Field | Values |
|---|---|
| `name` | what it is for: "Build", "Weekly review" |
| `hours` | -1 = on events only, 0 = constant, 1, 3, 6, 12, 24, 48, 168, 720 |
| `prompt` | its standing focus (the project's `.party/LOOP.md` still applies) |
| `model` | a Party model id: `""` (the default), `opus`, `sonnet`, `haiku`, `gw:local`, ... (`GET $B/models`) |
| `session` | `fresh` or `persistent` |
| `email_after` | bool |
| `starter_text` | instructions for the next run only |

**New loops are created paused.** Turn one on (`PATCH $B/loops/<id>` `{"enabled":true}`)
only when the user asked for it to start; otherwise tell them it is ready on the project's page
in Party.

**On events only (`hours: -1`).** No schedule: it takes the project's inbox and starts
within about half a minute of anything landing there (mail, a note, a filed item, a check
script firing), told what arrived. With `session: persistent` it is a chat that listens.
When the user asks for a loop to "monitor", "watch" or "react to" something without a
schedule, use this.

## The API

Every call takes `-H "Authorization: Bearer $T"`, except from the server's own machine.

| Call | What |
|---|---|
| `GET /projects/{id}/loops` · `POST /projects/{id}/loops` · `PATCH /loops/{loop_id}` | list, create, change (`enabled`, `hours`, `prompt`, `model`, `review_now: true`, ...) |
| `POST /loops/{loop_id}/run` | run once now |
| `POST /loops/{loop_id}/burst` body `{"runs":1-10,"goal"?}` | run N times back to back, then stop |
| `GET /inbox/{id}` | one inbox item in full (`.party/inbox.md` has only an excerpt) |
| `POST /projects/{id}/gus-files/sync` | sync the `.party/` files with Party now (otherwise every 15 min) |
| `GET /projects/{id}/docs/{goal\|plan\|notes\|loop\|deploy\|project}` | read one doc, with the cached text if the file is unreachable |
| `PUT /projects/{id}/docs/{plan\|loop\|deploy\|project}` | write a doc (writes the file first; `notes` and `goal` are 405) |

Todos are the `todo` skill, not this one.
