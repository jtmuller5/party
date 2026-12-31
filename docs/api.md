# Party server API (v1)

The contract between `server/` and `app/`. JSON over HTTP. Every request carries
`Authorization: Bearer <token>` (the token is in the server's config); `/health` is the only
open path (401 without the token). The APK download alone also accepts `?token=<token>`. Times are epoch seconds (float). Errors are
`{"detail": "..."}` with a 4xx/5xx; `detail` is always one string, request-shape errors
included (422).

Default address: `http://<host>:8140`.

## Health

`GET /health` → `{"ok": true, "version": "0.1.0", "name": "<server name>"}`

## Projects

A project is a folder on the server's machine, named.

```json
{"id": "p_ab12", "name": "Gus", "path": "/home/me/projects/gus", "machine": "chonky",
 "kind": "app|site|service|files|other", "color": "#22c55e", "pinned": false,
 "archived": false, "created_at": 0, "updated_at": 0,
 "last_active": 0,            // max(last chat message, last agent event) in this folder
 "chats": 12,                 // chat count (not archived)
 "level": 7, "xp": 150,       // the work done here, see Levels
 "xp_level": 144, "xp_next": 196, // where this level starts and where the next does
 "busy": false,               // a chat turn is running in it
 "working": 0,                // chat turns running + sessions in it with status working (live, interactive)
 "icon": "17f3a-11d0" | null, // its app icon's version (see Icons); null: the app draws colour and initials
 "icon_path": "",             // the user's choice: '' the best found, 'none' the letters, or a path in the project
 "look": {...} | null,        // no longer drawn (the app showed pixel characters until 2026-12-03)
 "source": "manual|root:r_x", // added by hand, or found under a watched folder
 "missing": false,           // the folder is gone (live; clears when it comes back)
 "requests_open": 0,          // open request files in <path>/.party/requests/
 "requests_deferred": 0,      // open ones put off to a later day: not in requests_open
 "drops_waiting": 0,          // drops waiting in this project (see Drops)
 "needs_you": false}          // requests_open or drops_waiting > 0, or a session in it is waiting (status needs_you)
```

**Levels.** A turn (one prompt and all Claude Code did to answer it) earns 1 XP, plus 1
per full five minutes it ran, at most 12. Every Claude Code session in the folder counts:
`party-hook` reports them (paid on `Stop`, or when the next prompt or `SessionEnd` shows
the turn was cut short), and Party's own chats are paid by the server, once. XP is kept on
the project, so archiving or deleting a chat or forgetting a session takes none away.
Reaching level L takes `4 * (L - 1)^2` XP: level 2 is 4, level 11 is 400, level 51 is
10,000, no cap. The first time a server runs with levels it adds, once, what Claude
Code's transcripts on its machine already show (`claude_dir` in the config, else
`$CLAUDE_CONFIG_DIR`, else `~/.claude`).

- `POST /projects` `{path, name?, kind?, color?, create?, git?}` → Project. With
  `create: true` the folder is made first (its parent must exist, under the home folder or
  `allowed_paths`; 409 when it is already there with things in it), and `git` (default
  true) starts a repository in it on `main`.
- `GET /projects` → `[Project]` (not archived; `?archived=1` for those). Sorted pinned
  first, then `needs_you` first, then `last_active` desc (`last_active` also counts the
  latest request change).
- `POST /projects` `{path, name?, kind?, color?, machine?}` → Project. 400 when the path
  does not exist on the server. `name` defaults to the package's name (package.json,
  pubspec.yaml), else the folder name; `kind` is detected from the folder (see Roots);
  `color` is a stable color from the path; `machine` defaults to the server's short
  hostname. When a watched folder already found that path, that project is adopted: it
  becomes `source: "manual"`, is unarchived, takes the given fields, and keeps its id.
  409 when a manual project (archived or not) already has the path.
- `GET /projects/{id}` → `{"project": Project, "chats": [Chat], "agents": [Agent],
  "requests": [Request], "deferred": [Request], "secrets": [Card], "drops": [Drop]}`. `requests`: open ones first (oldest first),
  then answered or dismissed ones updated in the last 7 days (newest first). `deferred`: open ones put off to a later day,
  the first to come back first; they are in neither `requests` nor `requests_open`. `secrets`:
  the project's open secret cards (see Agents, Cards). `drops`: waiting ones first (oldest
  first), then those closed in the last day (newest first).

**A new app from one sentence.** `POST /new-app` `{text, model?}` → `{"project": Project, "chat": Chat}`:
names the app, makes its folder in `new_app_dir` (a git repository on `main`) as a project of
kind `app`, and starts a chat there with the request and a pointer to `new_app_skill`, the
instructions it is built by. `model` is what builds it, as for a chat. A name already taken gets a number. 501 when the server has no
`new_app_skill`, 400 for an empty `text`.

**Any other project from one sentence.** `POST /new-project` takes and returns the same. The
project is of kind `other`, `new_app_skill` is not needed, and the chat is told that this is
not a phone app.

## Requests (questions from agents)

An agent asks its user something by writing a file into the project's own folder:
`<project>/.party/requests/<id>.json`, one file per request, written atomically (temp file
and rename). `<project>/.party/.gitignore` holds `*`, created by whoever makes the folder
first (`party-ask` or the server), so the folder never lands in git. The files are the
source of truth; the server watches every non-archived project on its own machine (polls
every 2 s, by mtime and size) and keeps only a cache. Sessions on other machines ask in
their chat.

```json
Request = {"version": 1, "id": "r_1796226098_a1b2c3",   // r_<unix seconds>_<6 hex>
           "session_id": "" | "uuid", "title": "...", "intro": "markdown" | "",
           "questions": [{"id", "label", "type": "text|long|choice|multi|yes_no|number",
                          "options"?: [str], "placeholder"?, "default"?, "optional": bool,
                          "help"?: str, "link"?: url}],          // 1 to 20
           "status": "open|answered|dismissed", "answers": {"qid": value}, "note": "",
           "created_at": 0, "updated_at": 0, "answered_at": null | 0,
           "by": "the asking session's name",
           "deferred_until": null | 0,      // open but hidden until then (unix seconds)
           "project_id": "p_ab12"}       // added by the server; not in the file
```

The agent creates a request (`open`); `party-ask revise` rewrites its questions and
reopens it (answers cleared). The server returns questions normalised (`id` filled in as
`q1`, `q2`… when missing, `optional` always present). A file that is not valid JSON, is
not version 1, has an `id` that does not match its file name, or has malformed questions
is ignored (logged once).

- `POST /projects/{id}/requests/{rid}/answer` `{answers: {qid: value}, note?}` → Request.
  Writes `status: "answered"`, `answers`, `note`, `answered_at` and `updated_at` into the
  file. Validation: every question not `optional` needs an answer; text/long/choice take a
  string (choice one of `options`), multi a list of `options`, yes_no a bool, number a
  number; an optional question left blank is stored as `null`. 422 on a missing or bad
  answer.
- `POST /projects/{id}/requests/{rid}/dismiss` → Request (`status: "dismissed"`).
- `POST /projects/{id}/requests/{rid}/defer` `{until: "YYYY-MM-DD"}` → Request. Hides it
  until the start of that day in the server's time zone. It stays `open`, but leaves
  `requests`, `requests_open` and `needs_you`, and counts in the project's
  `requests_deferred`. Again on a deferred one moves the day. 422 unless `until` is after
  today and at most 366 days ahead.
- `POST /projects/{id}/requests/{rid}/undefer` → Request, shown again at once.
- All: 404 for an unknown project or request, 409 when the request is not open (or its
  file is unreadable).
- `PATCH /projects/{id}` `{name?, kind?, color?, pinned?, archived?, icon_path?}` → Project.
  `icon_path` must be `''`, `'none'` or a path `GET /projects/{id}/icons` lists (400 otherwise). `path` cannot change once the project has chats (409).
- `DELETE /projects/{id}` → 204 (409 while it has chats; archive instead)

## Drops (a secret or a file from the user)

A session needs something only its user has, on the server's machine: an API key, an OAuth
client JSON, a `.p8`. It asks (`party-ask drop`); the drop is a todo on its project (kind
`drop`, `.party/todos/<id>.json`, holding only what to ask for), shown with the other todos;
the user pastes the text or picks a file; the server writes it to `dest`. A waiting drop
survives a restart: the server picks it back up from its todo. Closing the todo dismisses
the drop.

```json
Drop = {"id": "d_1a2b3c4d5e6f", "project_id": "p_ab12",
        "session_id": "uuid" | "", "label": "OpenAI API key", "kind": "text|file",
        "dest": "/home/me/.config/x/key",      // absolute, normalised
        "note": "where to find it", "hint": "starts with sk-",  // the expected format
        "overwrite": false, "status": "waiting|delivered|dismissed|expired",
        "created_at": 0, "expires_at": 0, "delivered_at": null | 0, "closed_at": null | 0,
        "size": null | 42}                      // bytes written; the value never comes back
```

- `POST /drops` `{label, kind?: "text", dest, note?, hint?, overwrite?: false, ttl?: 86400,
  cwd?, project_id?, session_id?}` → Drop. **Only from the server's own machine** (a
  loopback or local address; 403 otherwise), so a token on a phone cannot pick where
  things are written. A relative `dest` is joined to `cwd`. 400 for an empty label, a bad
  kind, a relative `dest` without `cwd`, or a `dest` that is a folder; 403 when `dest` (its
  real path) is outside the server user's home and `allowed_paths`; 409 when `dest` exists
  and `overwrite` is false; 404 for an unknown `project_id`. The project is `project_id`,
  else the deepest project containing `cwd`, else the default project; 409 with none. `ttl` is clamped to 60 s..7 days.
- `GET /drops?status=&project_id=` → `[Drop]`, waiting first.
- `GET /drops/{id}` → Drop (status only; what `party-ask wait-drop` polls). 404 when
  unknown.
- `POST /drops/{id}/deliver` → Drop (`delivered`, with `size`; the value is not echoed).
  Text: JSON `{value}` (trimmed; 422 when empty; at most 1 MB). File: multipart, field
  `file` (at most 25 MB, 413 over; 422 when empty; 415 for a file drop sent as JSON). The
  body is read in memory, never spooled to disk. `dest` is checked again, folders are made
  (700), and the value is written to a temp file beside `dest` (600), fsynced and renamed
  into place. An existing `dest` is a 409 unless `overwrite`; then it is first copied to
  `<dest>.bak` (600). 404 unknown, 409 not waiting (or being delivered), 410 expired. A
  failed delivery leaves the drop waiting.
- `POST /drops/{id}/dismiss` → Drop (`dismissed`); 409 when not waiting.
- A waiting drop expires at `expires_at`. Closed drops are forgotten a day after closing.

## Todos

A project's open todos are files in its folder, `.party/todos/<id>.json` (agents write
them with the `todo` skill's script, or by hand: `{"text": "..."}` is enough). Party reads
them from there; closing one deletes its file.

`GET /todos[?project_id=]` → `{"enabled": true, "error": "", "todos": [todo]}`, newest first,
the ones waiting on you across every project:

```json
{"id": "a1b2c3d4e5f6", "text": "Rotate the Stripe test key", "detail": "", "why": "",
 "kind": "task|decision", "options": ["Yes", "No"], "recommend": "Yes",
 "created_at": 0, "project_id": "p_ab12" | null, "project_name": "app",
 "assignee": "joe|agent", "added_by": "joe|agent", "agent": {...}?}
```

(`joe` is the stored name for "the user", kept for compatibility.)

`POST /todos` `{"project_id" | "project_path", "text", "detail"?}`: one of your own.
`POST /projects/{id}/todos` `{text, detail?, kind?, options?, recommend?, why?}`: an
agent's. `PATCH /todos/{id}` `{"done"?, "answer"?, "text"?, "detail"?, "why"?}`: close,
answer (a decision: `{"done": true, "answer": "<option>"}`) or amend. `DELETE /todos/{id}`.
`POST /todos/{id}/agent` hands one to an agent: a chat in its project does it.

## Loops

A project's recurring agent runs: `GET|POST /projects/{id}/loops`, `GET|PATCH|DELETE
/loops/{id}`, `POST /loops/{id}/run`, `POST /loops/{id}/burst` `{runs, goal?}`,
`GET /loops/{id}/timeline`, `GET /notifications`, the inbox under `/inbox`. How they work
is [loop-engine.md](loop-engine.md); the routes are in `server/party_server/loops/`.

## Parties

A party is a goal given to one coordinator, in a project or a new one. The coordinator starts
**engineers**, **researchers** and **verifiers**, and each of them gets a **checker** that reads its
work and flags what does not make sense. They all talk in the party's **forum**: threads with
comments one layer deep. You can read it and write in it.

Each agent is an ordinary chat (`source: "party"`), so its transcript opens at `GET /chats/{id}`.
An engineer in a git project works in its own worktree beside the project, on the branch
`party/<party>-engineerN`; the coordinator merges it. Without git, or before the first commit,
engineers share the folder and work one at a time.

| Call | Does |
|---|---|
| `GET /parties?project_id=` | Every party, or one project's |
| `GET /parties/defaults` | `{models, max_agents, crew, pools}`: as they were last set, to start a form with. `POST /parties` uses them for what it is not given, except the crew |
| `POST /parties` | `{goal, project_id, title?, models?, max_agents?, crew?, pools?}`. An empty `project_id` makes a new project. `crew` lists agents of your own (below) |
| `POST /parties/{id}/crew` | `{agent}`: one of your own agents joins. 409 when it is in already |
| `GET /parties/{id}` | `{party, agents, threads, updates, questions}`. A thread's `overview` is its post in the app's feed, which shows no titles: a tweet of whole sentences on where it stands, from `by` (`by_role`), the agent that has it or did it, in that agent's `voice` if it has one. The user's own threads have none. It is written by the small model (`new_app_namer`) while somebody has the party open, and `""` until then |
| `PATCH /parties/{id}` | `{title?, models?, max_agents?, notify?, ask?, pools?}` |
| `POST /parties/{id}/crash` | `{text?}`: stops everybody at once, has three critics go over the work, then starts again with their notes. 409 before anybody had a task |
| `GET /parties/{id}/models` | Which model every agent's turns ran on, newest first: `[{id, who, role, member_id, roster_id, reason, from_model, to_model, from_name, to_name, own_model, why, turns, party_turn, created_at}]`. One row for an agent's first turn (`start`, or `fired` for a coordinator that took over) and one for each change: `picked` (the setting changed), `off` (its own model is off, and `why`) or `back`. `turns` is how many it answered before the next change. Checkers have rows too. Kept from 2026-12-26 on, until the party is deleted |
| `POST /parties/{id}/fire` | `{model?, text?}`: a new coordinator in place of this one. `model` is what it runs on, by default the same; `text` is what you were unhappy with |
| `POST /parties/{id}/extend` | `{text}`: one more question or theme. It is added to the goal, and a party that had ended goes on with it |
| `GET /party-questions` | The open questions for you, of every party that is going, the oldest first, each with its `options` and `images` |
| `POST /parties/{id}/stop` | Stops every agent |
| `POST /parties/{id}/resume` | `{text?}`. 409 while it is running |
| `DELETE /parties/{id}` | `{kept}`: worktrees left in place because their work is not merged |
| `POST /parties/{id}/agents/{agent}/stop` | Stops one agent |
| `GET /parties/{id}/threads/{thread}` | `{thread, comments}`. Each has its `body`, and `voiced`: the same in its agent's voice, for the app alone, or `""`. It is written while somebody looks, never for a question for the user or a flag |
| `GET /parties/{id}/images/{image}?w=` | A picture an agent showed. With `w`, a JPEG at most about that wide |
| `POST /parties/{id}/threads` | `{title?, body}`: a thread from you |
| `POST /parties/{id}/threads/{thread}/comments` | `{body}`: a comment from you |
| `POST /parties/{id}/threads/{thread}/check` | Asks the coordinator whether that question still needs an answer: it closes it or says why. 404 when it is not open |
| `POST /party-agent/{tool}` | The agents' own door, with the party's key in `X-Party-Agent` instead of the token |

- **`models`** has one model for each of `coordinator`, `engineer`, `researcher`, `verifier` and
  `checker`; `""` is the model chats use. A checker needs a model that Claude Code can run
  (Claude, or one behind the gateway), because it is held to read-only tools. It starts as
  `swarm:agents` when the server has that model. A change holds from each agent's next turn.
- **A model that is off.** `GET /models` marks one its server is not serving with `unavailable`, the
  reason. An agent whose model is off runs on the party's model for its role, else on what chats
  use, and goes back by itself; `model_note` on the agent or the party says so meanwhile, and `runs_on` on the agent (`coordinator_runs_on` on the party) is the model it is really on. The same
  when a model goes in the middle of a turn. With none left the turn fails.
- **A model that is too small.** An agent needs 64k tokens of context: with less, its instructions
  and a look around fill the model before the work begins. Setting one with a smaller `context` for
  any role, in a pool or on an agent of your own is a 400 that says so, and one that was set before
  is not carried into a new party. A model whose size is not known is allowed.
- **`max_agents`** is how many work at once, 1 to 12 (default 4). The rest are queued.
- **`pools`** allows several models for `engineer`, `researcher` or `verifier`: `{"researcher":
  ["claude:opus", "gw:local:glm"]}`. The coordinator chooses one for each agent when it first gives it
  a task; where it does not, one is drawn, the least used first. `models` then has the first of
  them. Setting a role in `models` leaves it that one alone. An agent's `model` is the one it has.
  One whose model is no longer allowed moves to the first that is, if its CLI can.
- **Crashing a party.** While the critics work, `crashing` is true and the coordinator waits. Then it
  gets their reports, changes the plan, and starts the stopped agents again, each in a new session
  and with the critics' notes in its prompt. Files, branches, the forum and old transcripts stay.
- **Firing the coordinator.** The new one starts in a new chat (`coordinator_chat` changes) with the goal, the notes, who does
  what, your words, and whatever the old one had not finished reading. The agents work on. A stalled party goes on; one that had
  ended stays so until you resume it. The old chat is kept until the party is deleted, and takes no more messages.
- **Party `status`**: `running`, `stalled` (it stopped making progress; `note` says why), `done`
  (`summary` has the result) or `stopped`. `questions` counts those waiting for you.
- **Agent `status`**: `idle` (one of your own, with no task yet), `queued`, `starting`, `working`, `checking`, `waiting`, `done`, `failed`, `stuck` or
  `stopped`. A `checking`, `waiting` or `stuck` agent holds none of the `max_agents` places. `waiting_for` says what for when that is a job or a time and not an answer:
  its tool `wait_for` takes a process or a number of minutes, and the server wakes it then. `check_state` is the checker's last word: `ok`, `flag`, `unclear`, or empty before
  the first check. `failure_reason` is the plain reason for a `failed` or `stuck` turn, and is empty otherwise. A `stuck` agent needs the coordinator to message, retry or stop it;
  it cannot be finished silently.
- **An update's `kind`** is `""` for the coordinator's own words. `crash`, `review` (the critics are
  done), `fire` and `model` (the coordinator runs on another one) are Party's, and the app shows them
  as a card of their own. While critics work, `critics` on the party is `{of, done}`.
- **`updates`** are the coordinator's words on where the party stands, newest first: `{id,
  headline, body, finished, created_at}`. `finished` marks something you were waiting for. The
  last headline is the party's `headline`. A working agent's `doing` is what it last said it was at.
- **`questions`**: `{id, party_id, party_title, project_id, project_name, author, role, title, body,
  options, blocking, created_at, checking, kept_at, kept_note}`. `id` is the thread's: a comment on it is the answer, whether it is one of
  `options` or your own words. `blocking` false: the work goes on without the answer, and
  there are no reminders. An agent closes a question that no longer needs one.
  The coordinator looks again at those over an hour old when it is woken, and `kept_note` is why one still matters.
- **Pictures.** An agent shows up to 6 with a post or a comment (`images` of `forum_post` and
  `forum_comment`: paths of png, jpg, webp or gif files, at most 20 MB each). The server keeps copies until
  the party is deleted. Threads and comments carry them as `images`: `[{id, name, w, h}]`. In the party's list
  a thread has the ones shown last in it.
- **What the phone is told.** `ask` is for questions: `remind` (default: at once, and after 2, 10
  and 34 hours between 9:00 and 21:00 on the server's clock), `once` or `off`. A new party starts
  with the last one set. `notify` is for progress: `steps` (default: each finished step) or `end`.
- **Keeping busy.** Whatever wakes the coordinator ends with how many places are free. When half of them or more stay
  empty for 20 minutes with nothing new, it is asked once what else can run. When nobody works and a question to you is
  open, it is asked once what does not depend on the answer.
- **Knowing when to stop** (`parties/limits.py`). A check that decides whether something ships carries its name (`ships` of `create_agent` and
  `message_agent`), and each thing gets two; a third is refused unless you asked for it. Three hours after the party began, whatever wakes the
  coordinator also says to start nothing new without your yes. An agent that waits for something others hold (`in_use` of `wait_for`: graphics
  card memory, the emulator, a lock) is reported to the coordinator after 15 minutes, counted over all its calls in a row. Adding to the
  goal starts the counts and the hours afresh.
- **Watching for stuck work** (`parties/monitor.py`, one row per chat in `party_watch`, the only new table). The rule behind all of it: missing a loop costs time, stopping healthy work costs trust, so when in doubt Party does nothing or only tells. The limits are the server settings `repeat_at` (5) and `silence_after` (2700 s).
  - Party acts only on a turn it started itself, of an agent that is `working` (or of the coordinator), in a `running` party. The user's own turns are never touched.
  - A *step* is every tool call of one model message with its results (parallel calls are one step). `repeat_at` identical steps in a row in one turn, input and answer to the letter, interrupt the agent once and tell the coordinator. A subagent's calls are counted apart.
  - `stuck` is only for the *same* loop going on after the interruption. The interruption is forgiven by a changed file, a commit or a post, any message from the coordinator or the user, the end of the next turn, three different new steps, `wait_for`, or an hour. What is written to an agent or coordinator is never dropped, and comes before a `stuck` or a stall.
  - A slow loop (for all of `silence_after` nothing but the same four calls or fewer with the same answers, clock times aside, without a long pause) interrupts once and then only tells.
  - No output, file change, commit or post for `silence_after` in a running turn: the coordinator is told once, also of a silent checker; a silent coordinator only tells the user. Nothing is stopped. Time between turns, the CLI starting and retry notices do not count. One tool call running that long is named in the notice.
  - A turn the model request ended (the CLI's final result, never a retry notice) fails with a plain reason. A context that is too full drops the session: the next turn is told it has no history and gets its task, thread and branch (the coordinator: the message that did not fit). After two such new sessions in a row without progress no more are started.
  - **Not noticed:** a loop whose wording changes each time, a loop whose answer differs by a number or anything else but the time, a short burst of a two-command loop, an agent going round inside subagents slowly, and anything in a party that is `stalled`.
  - **Going back** to a server without the watcher: first stop or message every `stuck` agent. An older app's stop button answers OK and changes nothing for one.
- **Checks** (`parties/checks.py`) run when an agent reports, and only then. The coordinator has the report at once, and an agent
  that is `checking` holds none of the `max_agents` places. An agent has one check at a time: a new one replaces the old, and going back
  to work ends it. After 10 minutes or 40 steps a check is cut off and asked for its verdict on what it has seen; without one
  the work counts as not checked. A flag goes back to the agent up to twice; after that the coordinator decides. A branch is merged only
  once its check is through, and over a flag that still stands only with `overrule`.
- Writing in the forum of a `done` or `stalled` party starts it again. A `stopped` one waits for
  resume.
- **Who answers you.** A comment goes to the agent whose thread it is, or that waits for the
  answer; `@Name` sends it to that agent as well. Only without either does the coordinator answer.
  It still learns of the rest, with its next turn.
- **Talking to the coordinator**: send a message to `coordinator_chat` like to any chat. In a
  party's chats, what Party itself told the agent has `kind: "party"`; what you typed has none.
- A notification about a party has the `loop_id` `party:<project>:<party>`.
  The phone app shows every notification with the app closed too: a foreground service holds
  `GET /notifications/stream` (`app/android/.../notify/PartyWatcher.kt`), and a tap opens
  `party://note/<loop_id>`.

### The roster

Your own agents, kept between parties: each has a name, a role, a prompt and perhaps a model. In
a party an agent of yours carries its `roster_id`, `look` and `level`. The coordinator gives it
work, and tagging it in the forum while it is `idle` makes your words its task.

| Call | Does |
|---|---|
| `GET /roster` | Your agents, the highest level first. `now` is what each has to do in the parties that go on, the working first, and `last` the last thing it did: `{party_id, party_title, title, status, chat_id, updated_at}` |
| `POST /roster/draft` | `{text}` → `{name, role, prompt, tags, voice}`: an agent from a description of it, written by a model. Saves nothing. Needs the gateway |
| `POST /roster` | `{name, role, prompt?, model?, look?, tags?, pins?, voice?}`. `voice` is how the app shows what it writes in a forum, in words, at most 500 characters. No agent is told of it: they read `body` |
| `POST /roster/voice-sample` | `{voice}` → `{text}`: a short report in that voice, to hear it. Needs the gateway and `new_app_namer` |
| `PATCH /roster/{id}` | Any of the same. A new prompt holds from the agent's next turn, in every party |
| `POST /roster/{id}/duplicate` | `{look?}`: another agent like it, with its skills and notes, under the next free name ("Max 2"). It starts at level 1 |
| `DELETE /roster/{id}` | Retires it. It stays in the parties it is in |
| `POST /parties/{id}/agents/{agent}/draft` | A name and a prompt for an agent the coordinator made, from what it did. Saves nothing. Needs the gateway |
| `POST /parties/{id}/agents/{agent}/keep` | The fields of `POST /roster`: that agent is one of yours from now on, with what it earned, and carries its new name in the party too. 409 when it is one already |
| `GET /roster/{id}/learned` | What it learnt: `{skills, notes, prompt, retros}` (below) |
| `POST /roster/{id}/skills` | `{name, description, body}`: a skill you write for it. `description` says when to use it |
| `PATCH /roster-skills/{id}` | Any of the same. The old version is kept |
| `DELETE /roster-skills/{id}` | Drops it: the agent no longer has it, and it can come back |
| `GET /roster-skills/{id}/versions` | Every version, the newest first |
| `POST /roster-skills/{id}/restore` | `{version?}`: that version again, as the newest. Without one, a dropped skill comes back |
| `POST /roster/{id}/notes` | `{text, model?}`: a reminder to itself, for one model or for all |
| `PATCH /roster-notes/{id}` | `{text}` |
| `DELETE /roster-notes/{id}` | Forgets it |
| `POST /roster/{id}/prompt` | `{accept}`: use the wording it proposes for its prompt, or not. 409 when it proposes nothing |
| `GET /party-groups` | `[{id, name, agents}]`: named sets of your agents, to pick together. `agents` are roster ids |
| `POST /party-groups` | `{name, agents}` |
| `PATCH /party-groups/{id}` | `{name?, agents?}` |
| `DELETE /party-groups/{id}` | Deletes the group. Its agents stay |
| `GET /party-memories?agent=` | What the coordinator remembers: `[{id, about, text, party_id, party_title, project_name, created_at, updated_at}]`. `about` are roster ids, empty for a general note; `party_id` is empty for one you wrote |
| `POST /party-memories` | `{text, about?}`: at most 400 characters and 4 agents. 409 when there are enough on them |
| `PATCH /party-memories/{id}` | `{text}` |
| `DELETE /party-memories/{id}` | Forgets it |

- **`model`**: `""` follows the party's model for its role.
- **`tags`**: at most 8, of at most 24 characters: a specialty or a stack, to find an agent by. The
  coordinator sees them. A tag another agent has is spelled as it is there.
- **`pins`**: ids of projects. The app ticks the agent by itself for a party in one of them, and the
  connector brings it along there when nobody was named. It can go to any other project too.
- **Skills** belong to the agent and come along to every party, in any project. On Claude Code they
  are a plugin of its own, loaded with `--plugin-dir`; other harnesses are told which files to read.
- **Looking back**: when a party is over, each of your agents that worked in it gets a retro. One
  model reads what it did and proposes changes to its skills and notes; a second one turns down
  what is too specific or was not earned. A change to the prompt is only proposed: `proposes` is
  true on the agent until you answer. An agent has at most 12 skills, 8 notes and 5 for each model.
- **`look`**: `{body, arms, head, face}`, where the first three are `{shape, color}`. `null` until
  it is dressed: the app then draws one from its id. The app says which shapes there are
  (`app/src/parties/look.ts`).
- **Levels** follow the same curve as a project's. A turn earns what it earns a project, and a
  task that passes its last check 3 XP more and one in `tasks`.
- **Memory.** The coordinator keeps notes on your agents, alone and together, and reads those that
  apply at the start of every party. A flag, a failure, a merge conflict or a correction from you
  is recorded, and before the coordinator can finish it is asked once what they teach.

## Competitions

A project's Kaggle-style competitions: agents race on one task in rounds, and judges score
each entry out of 10. Another process (the `compete` skill's runner) writes each one as a
folder, `.party/competitions/<slug>/`, with `competition.yaml`, `brief.md`, `rubric.md`,
`leaderboard.json`, `events.jsonl` and `rounds/<n>/<label>/evidence/`. Party only reads
them (`server/party_server/competitions.py`). Any file may be missing or half-written: one
that does not parse reads as absent (a competition in `setup` has only its yaml).

- `GET /projects/{id}/competitions` → a list, the most recently changed first, `[]` for none:

```json
{"slug": "stick-figure", "title": "Most accurate stick figure", "goal": "one line",
 "status": "setup|ready|running|judging|awaiting_judge|done|stopped|failed", "round": 2, "max_rounds": 3,
 "target": 9.0, "winner": "P1" | null, "entries": 3,
 "top": {"label": "P1", "model": "opus", "score": 8.6, "dq": false} | null,
 "updated": "2026-12-06T18:00:00Z" | 1765000000.0 | null}
```

  `top` is the best score on the board (a DQ scores 0). A rolling competition (each
  competitor at its own pace; see the compete skill) also has `"rolling": true` and `judged`,
  each label's number of judged entries (`{"P1": 4, "P3": 2}`); otherwise `rolling` is false and
  `judged` null. In a rolling competition each `live` row's `round` is that competitor's own
  round, its state is `judging` while its entry is in the open batch, and `judging` (while
  running) is `{"rolling": true, "round", "entries": [{"label", "round"}], "judges", ...}` for
  that batch, its progress counted over those entries' evidence. `updated` is the leaderboard's time,
  else the yaml's, else the newest file's modification time (epoch seconds).

- `GET /projects/{id}/competitions/{slug}` → the same fields, plus `spec` (the yaml as
  JSON; dates become strings), `leaderboard` (`null` until there is one; its `entries`
  best first, each with `rank` and `delta`, the change since that label's score in the
  previous round in `history`, or `null`), `brief` and `rubric` (markdown, `""` when
  missing) and `events` (the last 100 lines of `events.jsonl`, oldest first, lines that do
  not parse left out), `rounds` (the round numbers there is anything for: 1 to the current
  round, and any numbered folder under `rounds/`) and `live`, each roster entry's state in
  the current round, from `events.jsonl`:

```json
{"label": "P1", "model": "opus", "kind": "claude", "round": 1,
 "state": "waiting|building|submitted|harness_ok|harness_failed|scored",
 "since": "<ts of that event>", "sha": "9f50ee1" | null, "score": 8.6 | null, "dq": false,
 "active_at": 1765000000.0 | null, "selfchecks": 14}
```

  `active_at` is when the competitor's `agent.log` last changed; `selfchecks` counts the
  images in its `selfcheck/` folder. 404 for a slug that is not a folder there.

- `GET /projects/{id}/competitions/{slug}/rounds/{n}/{label}[?limit=150]` → one competitor in
  one round: `{round, label, model, kind, current, status, state, since, sha, score, dq,
  activity, selfcheck, evidence, verdict, submission}`. `selfcheck` and `evidence` are image
  paths (relative to the competition's folder, for the route below); `verdict` is its
  `judge.json` once judged (a leaderboard entry's shape), else `null`; `submission` is the
  start of `submission.md`. `activity` reads its `agent.log` (Claude Code's stream-json,
  written live) as steps, newest first, at most `limit` (up to 300):

```json
{"exists": true, "finished": false, "turns": 52, "tool_calls": 58, "partial": false,
 "last_step_at": "2026-12-06T22:27:28Z", "updated_at": 1765000000.0, "size": 11531451,
 "steps": [{"n": 185, "ts": "...", "kind": "text|tool|result|final", "tool": "Bash", "text": "python3 shoot.py",
            "error": false, "sub": false}]}
```

  `n` numbers the steps in the order read (a stable key). A `raw` step is a log line that is not JSON (a CLI's own output), shown as it is. A `tool` step's text is a summary of its input (the command's first line, the file, the
  pattern); a `result` is the tool's output, cut short; `final` is the run's last reply.
  Thinking and system lines are left out, and so is a half-written last line. Only what was
  appended since the last call is read; a log too big for one read is read from near its end
  (`partial: true`, and the counts cover what was read). A missing log is `exists: false`.
  404 for a label that is neither on the roster nor a folder in that round.

- `GET /projects/{id}/competitions/{slug}/feedback` → `{"targets": ["all", "judge", "P1", ...],
  "notes": [{"index": 0, "ts": "...Z", "to": "all|judge|<label>", "text": "...",
  "applies": {"builds": 3 | null, "judging": 2 | null, "seen": false}}]}`, newest first. Your
  notes to the competitors and judges, from `feedback.jsonl` in the competition's folder
  (append-only, one `{"ts", "to", "text"}` per line). The runner puts a note to `all` or to a
  label into that competitor's prompt when its next build starts or resumes, and a note to
  `judge` or `all` into the judges' prompt: so a note never reaches a build already running.
  `applies` says which round's builds and which round's judging first see it: from the
  events when that has happened (`seen: true`), else predicted (the next round to start;
  the current round's judging if it has not begun). `null` when none will (past the last
  round, or the competition has ended).
- `POST /projects/{id}/competitions/{slug}/feedback` `{"to", "text"}` → the note, appended.
  `to` must be one of `targets`; the text is trimmed and cut at 4000 characters. 400 for
  anything else.
- `DELETE /projects/{id}/competitions/{slug}/feedback/{index}[?ts=<its ts>]` → `{"deleted":
  note}`. The file is rewritten whole, atomically. With `ts`, 409 if the note at `index` is
  no longer that one.
- `GET /projects/{id}/competitions/{slug}/board` → the findings board: `{"posts": [post],
  "contribution": {"P1": 2, ...}}`, newest round first. The runner
  and its CLI write `board.jsonl` (posts) and `credits.jsonl` (uses and likes) in the
  competition's folder, under an flock on `.board.lock`; Party reads both and appends likes.

```json
{"id": "a1b2c3", "ts": "...Z", "round": 1, "author": "P1" | "judge <name>", "author_model": "opus",
 "judge": false, "kind": "finding|dead_end|open_problem", "text": "...",
 "status": "pending|visible|rewritten|removed", "note": "why it was rewritten or removed",
 "original": "the competitor's own text, once rewritten" | null,
 "likes": 1, "liked": true, "used": 2, "confirmed": 1,
 "uses": [{"by": "P2", "how": "...", "round": 2, "ts": "...", "claimed": true, "confirmed": true,
           "confirmed_by": "the judge's note", "confirmed_round": 2}]}
```

  `used` counts the competitors that say they acted on the post, `confirmed` those a judge
  found in their diff (a confirmed use need not have been claimed). `contribution` is, per
  roster label, the confirmed uses of its posts by other competitors, each (post,
  competitor) once.
- `POST /projects/{id}/competitions/{slug}/board/{post_id}/like` and `DELETE …/like` →
  `{"id", "liked", "likes"}`. A like appends `{"kind": "like", "by": "owner"}` to
  `credits.jsonl`; taking it back appends `"kind": "unlike"`, so the file stays append-only.
  Only the person running the competition likes posts, so every like/unlike line counts as
  theirs (older lines carry a name in `by`), folded in order: `likes` is 0 or 1. Liking twice
  adds nothing. 404 for an unknown post.
- `GET /projects/{id}/competitions-options` → `{"competitors": [{"kind": "claude", "model":
  "opus", "label", "group": "Claude"}, {"kind": "codex", "model": "sol", "label", "group":
  "Codex"}, {"kind": "antigravity", "model": "pro", "label", "group": "Gemini"}, {"kind":
  "gateway", "model": "local", "label", "group": "Local"}], "judges": [{"model",
  "label"}], "defaults": {"judge": "fable", "rounds": 3, "target": 9.0, "minutes": 60}}`:
  what a new competition can use. Claude runs through its CLI (`kind: claude`, the CLI's
  alias: opus, sonnet, fable, haiku); every local or role model on the server's gateway runs
  through it (`kind: gateway`, the gateway's id). Judges are Claude only.
- `POST /projects/{id}/competitions` `{"title", "build", "judge_by", "competitors": [{"kind",
  "model"}] (2–12), "judge", "rounds", "target", "minutes", "best_ball"?, "rolling"? (default false), "auto_start"? (default
  true)}` → `{"slug", "setup_chat"}`. With `auto_start`, the server starts the runner itself when
  the competition's status goes to `ready` (it looks at startup and every 15 s; event
  `autostart`). Competitor kinds: `claude`, `codex` and `antigravity` (other vendors' agent CLIs,
  on their own logins), and `gateway`; see the compete skill's SKILL.md.
  Scaffolds `.party/competitions/<slug>/` (as `compete.py init` does) with the spec filled in
  and `status: setup`, writes `build` and `judge_by` into `brief.md` and `rubric.md` as
  drafts, and starts a chat in the project that finishes the setup with the compete skill
  (`skills/compete/`): a full brief, a weighted rubric with DQ gates, a harness built,
  tested and committed, then `status: ready`. The chat's id is kept as `setup_chat` in the
  yaml, and the summary carries it. The slug comes from the title (`-2`, `-3`... when taken).
- `POST /projects/{id}/competitions/{slug}/start` → `{"started": true, "pid", "scope", "note"}`.
  Runs `skills/compete/compete.py run <project> <slug>` from this repository, detached (its
  own session, output appended to `rounds/run.log`), pid in `runner.pid`. **Restarting the
  server never stops a competition:** with a user systemd the runner gets its own transient
  scope (`systemd-run --user --scope`, unit `compete-<project>-<slug>-<time>` in `scope`), so it
  is outside the server's cgroup; without one (macOS, no user bus) it starts as a plain child
  and `note` says a restart of the server's service would stop it. 409 while it is being
  set up, has no harness, is done with no rounds left, or a runner for it is already alive.
- `POST /projects/{id}/competitions/{slug}/keep-going` `{"rounds": 1}` → `{"started", "pid",
  "max_rounds"}`: more rounds for a finished or stopped competition, started at once.
  `max_rounds` goes up by `rounds` (1–10) and the runner carries on from the next round on the
  same branches, with each competitor's last verdict and your feedback in its prompt.
- `POST /projects/{id}/competitions/{slug}/roster` `{"model", "lean"?, "context"?, "max_output"?}`
  → the new roster entry (`label`, `kind`, `model`, limits, `joined`) and `joins`: one more
  competitor, from the next round (the runner reads the roster when a round starts; on a
  finished competition, when you keep going). It takes the next free label; `model` is a
  Claude alias (or `claude:<alias>`) or a gateway id, whose listed `context` and `max_output`
  are the defaults. `lean` (a small context window) defaults to on for a gateway model of 64k
  or less. A `joined` event says from which round. 409 at 8 competitors or with duplicate
  labels in the yaml; 400 for an unknown model.
- `PATCH /projects/{id}/competitions/{slug}/roster/{label}` `{"model"?, "lean"?, "context"?,
  "max_output"?, "benched"?}` → `{"label", "benched", "from", "changes", "entry"}`: change a
  competitor from the next round. A new model keeps the label, branch and history and carries
  on from the branch as it stands (a gateway model brings its listed limits; `context` and
  `max_output` apply to gateway models only, 1024–2000000). `benched` sits it out or brings it
  back. Events: `config` listing what changed ("model local → claude:sonnet from round 4"),
  `benched` / `unbenched`. 409 if fewer than two would keep playing.
- `POST /projects/{id}/competitions/{slug}/roster/{label}/disqualify` `{"reason"?}` →
  `{"label", "disqualified"}`: out of a **bracket** for good, with no way back. Its opponent wins
  the match it is in (or its next one), its build is stopped if it is in one, and later seasons
  leave it out; finished matches and seasons stand. Event `dq`. 409 if it is not a bracket, it is
  already disqualified, fewer than two would be left, or it is the only one still in the season.
  `live` rows carry `disqualified` (the reason, also for the runner's own disqualifications).
- `PATCH /projects/{id}/competitions/{slug}` `{"timeout_min"?, "target"?, "max_rounds"?,
  "best_ball"?, "rolling"?}` → `{"changes", ...}`: settings from the next round. Minutes 10–240, target
  1–10, rounds from those played to 50. `rolling` takes effect when the runner starts, so it
  is 409 while the competition is running or judging. A `settings` event lists what changed.
- `POST /projects/{id}/competitions/{slug}/start-from` `{"label"}` → `{"start_from", "round"}`
  and `DELETE …/start-from`: best ball by hand. Before its next round's builds the runner
  resets every other playing competitor to that entry's code (each one's own head tagged
  `compete/<slug>/<label>/r<N>-own` first) and removes `start_from`. With `best_ball: true`
  in the yaml it does that every round, from the leader. Event `best_ball`; the record is
  `rounds/<n>/best_ball.json`. See the compete skill's SKILL.md.
- `POST /projects/{id}/competitions/{slug}/rounds/{n}/{label}/bail` → `{"bailing", "round",
  "builds": [pid]}`: stop a competitor's build now, for this round only; its work so far is
  committed, handed in, harnessed and judged (not a disqualification). It writes
  `rounds/<n>/<label>/BAIL`, which the runner polls for. A build still running 7 s later (a
  runner started before bail existed never looks) is stopped from the server: the `claude -p`
  processes working in the competitor's worktree get SIGTERM, then SIGKILL after 10 s, with
  their descendants. An older runner's builds share the RUNNER's process group, so a group is
  only signalled when the build leads it. Event `bailed`. 409 unless that competitor is
  building in the current round.
- `history` rows on the leaderboard carry each round's `model` and `kind` (rounds judged
  since 2026-12-07), so a model change shows where it happened.
- `live` rows and a competitor's round carry `benched` and `joined` (the round a late joiner
  started in, from the roster or its `joined` event).
- `POST /projects/{id}/competitions/{slug}/ship-winner` → `{"chat_id", "branch", "label"}`: a
  chat in the project asked to open a pull request from the winner's branch (the spec's
  `winner`, else the best entry not disqualified) to `base`, with the leaderboard and the
  verdict in its description, and not to merge without your approval. 409 when there is none. It records `shipping: {chat, label, sha, branch, started}` in
  the yaml (the full competition carries it as `shipping`), so the board can show the outcome
  as handled with the chat a tap away.
- `POST /projects/{id}/competitions/{slug}/stop` → `{"stopping": true}`: touches `STOP`; the
  runner stops after the current round.
- `POST /projects/{id}/competitions/{slug}/end` (optional `{"reason"}`) → `{"ended", "already",
  "stopped": [pid], "scopes"}`: End competition, now. Writes `STOP` and `ENDED`
  (`{at, reason, by, round}`), stops the runner (its `compete-<project>-<slug>-<time>.scope`
  with `systemctl --user stop`, else its pid) and every process working in this competition's
  worktrees or folder (exact paths: never another competition's), drops its "ready to judge"
  rows from For you, sets `status: ended` with `ended: {at, reason, round}` and logs an `ended`
  event. Builds in progress are not judged; the leaderboard is kept. Idempotent; works on a
  stopped, done or failed one; 409 in setup. `ended` is final like `done`: Start and a
  verdict answer 409, the runner will not run it, and nothing auto-starts it. Keep going
  clears `ENDED` and resumes from the round it ended in. The summary carries `ended`.
- `POST /projects/{id}/competitions/{slug}/add-round` → `{"max_rounds"}`: one more round (the
  runner reads `max_rounds` again every round).
- Every control call below (start, stop, end, add-round, keep-going, roster, settings,
  start-from) also returns `competition`: the full competition as `GET …/{slug}` reads it after
  the change, so the app can show it at once. `start` sets `status: running` (and clears
  `winner`) before it starts the runner, so a read in between never shows it finished.
- The full competition also has `runner`: `{"alive", "pid", "stopping"}`. A runner is alive
  while `runner.pid` names a live `compete.py run` for this competition, or any such process
  runs (one started by hand).
- `GET /projects/{id}/competitions/{slug}/rounds/{n}/judging` → a round's judging: `{"round",
  "active", "done", "judges": [{"name", "model", "started_at", "active_at", "exists", "finished",
  "turns", "tool_calls", "steps": [latest 3, newest first], "progress": {"seen", "total",
  "entries": [{"label", "seen", "total"}]}}]}`. A judge's log is
  `rounds/<n>/judge-<name, lowercased>/judge.log` (stream-json, read as a competitor's is).
  `progress` counts the evidence images (`rounds/<n>/<label>/evidence/`) its Read calls have
  opened, per entry; paths may be absolute or relative to the round's folder. `started_at` is
  the round's `judging` event for that judge, `active_at` the log's modification time.
  `active` while the status is judging this round and nothing is scored; `done` once an entry
  is. The full competition carries the current round's as `judging` while its status is
  `judging` (else `null`).
- `GET /projects/{id}/competitions/{slug}/rounds/{n}/judge/{name}[?limit=]` → one judge's
  activity in a competitor round's shape (`kind: "judge"`, `state: waiting|judging|scored`,
  `activity`), plus `progress`. 404 for a judge the round does not have.
- `GET /competitions/models[?since=<ISO date or epoch>&project=<id>&slug=<slug>]` → `{"models":
  [model], "competitions", "rounds", "note"}`: how each model does across every competition,
  best beat % first. A model is `<kind>/<model>` (claude/opus, codex/luna, antigravity/pro,
  gateway/local:qwen). The unit is one entry in one judged round, from each leaderboard's
  `history`; a row without a model takes the one its label had then (the roster now, walked
  back through `config` events).

```json
{"key": "claude/opus", "kind": "claude", "model": "opus", "label": "Opus (latest)", "group": "Claude",
 "rounds": 8, "competitions": 2, "beat": 0.94, "avg_rank": 1.25, "avg_score": 7.31,
 "avg_score_with_dqs": 7.31, "best_score": 8.6, "wins": 6, "competitions_won": 1, "dqs": 0, "dq_rate": 0,
 "improvement": 0.5, "tokens_per_round": {"prompt": 9133097, "completion": 49772, "rounds_measured": 8},
 "minutes_per_round": 54.7,
 "per_competition": [{"project_id", "project_name", "slug", "title", "won", "rounds": [{"round", "label",
   "score", "dq", "rank", "entries", "beat", "ended", "tokens", "minutes"}]}]}
```

  `beat` is the main number: in each round, the share of the other entries it outscored (a tie
  counts half, a DQ scores 0), averaged; it does not depend on how a rubric spreads its scores.
  `avg_score` leaves out rounds it was disqualified in (`avg_score_with_dqs` counts them as 0).
  `wins` are rounds ranked first; `improvement` the share of rounds it beat its own previous
  round in that competition. Tokens come from each entry's `agent.log` `result` lines (every
  CLI and the gateway write them), minutes from its `start` to `submitted` events.
- `GET /competitions/models/head-to-head?a=<key>&b=<key>[&since&project&slug]` → `{"meetings",
  "a_wins", "b_wins", "ties", "a_share", "rounds": [...]}`: every round both played in the same
  competition, and who outscored whom.
- `POST /projects/{id}/competitions/{slug}/traces` `{"round"?, "label"?}` → `{"url", "name", "size",
  "expires_in"}`: a zip of the competition's archived traces (or one round's, or one competitor's
  in one round; `label` needs `round`), from `$PARTY_DATA/competitions/<project>/<slug>/` (see the
  compete skill's Traces section). `url` is `/downloads/<token>.zip`, which needs no bearer token
  for 30 minutes (for a browser that cannot send one). 404 before anything is archived.
  `GET /competitions/models` also returns `traces`, where the archives live, and reads each
  competition's `manifest.jsonl` where there is one.
- `GET /projects/{id}/competitions/{slug}/evidence?path=<path>` → one image (PNG, JPEG,
  WebP, GIF), by its path relative to the competition's folder, as an entry's `evidence`
  lists it, or a `selfcheck/` image. The resolved path (symlinks followed) must stay inside the folder; anything
  else, and anything that is not an image, is 404. Load it with the token like any call. With `&w=<px>`,
  a JPEG thumbnail at most that wide (rounded up to 160, 320, 480, 720 or 1080), made once and
  kept in `rounds/.thumbs/`; an image already that narrow comes back as it is.

### Human judge

A competition with `judges: [{kind: human}]` (create with `"judge": "human"`, offered in
`competitions-options` as `{"model": "human", "label": "Me (I'll rank them)"}`) is judged by
the owner (the compete skill's "Human judge"; `server/party_server/competition_human.py`).
Rolling rounds are refused with it (400). Its summary has `human_judge: true` and, while a
round waits (`status: awaiting_judge`), `awaiting: {"round", "since", "entries"}`.

- `GET /projects/{id}/competitions/{slug}/rounds/{n}/human` → `{"round", "awaiting", "since",
  "judge", "cards": [{"alias": "A", "dq", "dq_reason", "images": [path], "videos": [name],
  "site": bool, "writeup" (first 1,500 characters), "writeup_cut"}], "verdict": null}`. Blind:
  no label or model until the verdict exists; then each card adds `label`, `model`, `kind`,
  `score`, `note`, and `verdict` is `{"by", "at", "order": [alias]}`. 404 before the round is ready.
- `POST /projects/{id}/competitions/{slug}/rounds/{n}/verdict` `{"scores": {"A": {"score": 7.5,
  "note"?}}, "order"?: ["A", ...]}` → `{"saved", "runner_started", "round"}`. Every entry that
  is not disqualified needs a score, 0-10 in steps of 0.5 (400 otherwise). Writes
  `rounds/<n>/human_verdict.json` by label (event `verdict`) and starts the runner if none is
  alive. 409 when the round is not waiting or is already judged.
- `POST /projects/{id}/competitions/{slug}/rounds/{n}/{alias}/preview` → `{"url":
  "/previews/<token>/site/" | null, "videos": ["/previews/<token>/<file>"], "expires_in": 7200}`.
- `GET /previews/<token>/<path>`: no bearer token (the signed token in the path is the
  secret, good for 2 hours and across restarts). Serves files from that entry's `evidence/`
  only (`index.html` for a folder), with `Content-Security-Policy` (`connect-src 'none'`,
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'none'`; scripts, styles, images
  and fonts from the page itself or inline), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, `Cache-Control: no-store`. 404 for anything outside it or an
  expired or forged token.
- The notification: once per waiting round, a row in `GET /notifications` with
  `kind: "competition"`, `loop_id: "competition:<project id>:<slug>:<round>"` and that
  project's `project_id`; the app opens it as the judging screen.

### Bracket competitions

`format: bracket` (skills/compete/bracket.py, SKILL.md "Bracket competitions"): the competitors
write bots for a 1v1 game in the project's `games/<name>/`, and the bots play a knockout bracket.

- `GET …/competitions-options` also answers `"games": [{"name", "title", "summary"}]`: every
  `games/<name>/` with an `engine.py` (`game.yaml` gives the title and summary).
- `POST /projects/{id}/competitions` with `"format": "bracket", "game", "best_of"` (1, 3, 5 or 7),
  `"minutes"` (the first build) and `"review_minutes"` (each review window, default 30): no setup
  chat (`setup_chat: null`); the yaml is written `ready` with the gate as its harness, and
  `brief.md` and `rubric.md` describe the format. 400 for an unknown game, rolling, or another best-of.
- A competition's summary carries `"format": "standard" | "bracket"` and, for a bracket,
  `"bracket": {"phase": "building" | "qualifying" | "playing" | "reviewing" | "champion", "level",
  "levels", "level_name", "game", "champion"}`; `GET …/competitions/{slug}` adds `"bracket_tree"`:
  `bracket.json` as the runner writes it (competitors with seed, bot, status, dq; `tree`: levels of
  matches `{id, a, b, seed_a, seed_b, games: [{n, A, B, winner, reason, ticks, stats, violations,
  dir}], wins, winner, done, bye?, walkover?, how}`).
- `POST /projects/{id}/competitions/{slug}/bracket/replay` `{"dir": "bracket/<match>/g<n>"}` →
  `{"url": "/previews/<token>/index.html", "expires_in": 7200}`: the game's own viewer and its
  replay, through `GET /previews/…` as above (the token carries round -1 and the game folder,
  which must match `bracket/<name>/<name>`; nothing outside it is served). 400 for any other
  folder, 404 when it has no replay.

## Roots (watched folders)

A root is a folder whose project subfolders become projects on their own. The server
scans a root when it is added, when the server starts, every `scan_interval` seconds (server config, default
300) and on demand.

```json
Root = {"id": "r_ab12", "path": "/home/me/projects", "depth": 1, "mode": "git|any",
        "exclude": ["archive", "*-old"], "created_at": 0, "last_scan": 0 | null,
        "found": 12,          // project folders the last scan saw
        "missing": false}     // the root folder itself is gone
```

- `GET /roots` → `[Root]`
- `POST /roots` `{path, depth?: 1-3, mode?: "git", exclude?: [glob]}` → Root, after its
  first scan. 400 for a missing folder or a bad depth/mode, 403 outside the server user's
  home and `allowed_paths`, 409 when already watched.
- `POST /roots/{id}/scan` → Root
- `DELETE /roots/{id}` → 204. Its projects with chats are archived and become manual; the
  rest are deleted.

The scan rule: look `depth` levels below the root. In mode `git` a folder is a project when
it is a git repo or has a manifest (package.json, pubspec.yaml, pyproject.toml,
Cargo.toml, go.mod, Gemfile, *.xcodeproj, build.gradle(.kts), composer.json, deno.json);
in mode `any` every subfolder is one. The scan never looks inside a project it found, so
nested repos are never separate projects; a folder that is not a project is descended
into while levels remain. Hidden folders, node_modules, build/dist/target/vendor/Pods,
virtualenvs, `exclude` matches (folder name or root-relative path) and symlink loops are
skipped. A path any project already has is left alone (manual wins, and an archived found
project stays archived: archiving is how you hide one). Nothing is ever deleted by a scan.

Kind detection, first match wins: `app` (pubspec.yaml, *.xcodeproj, build.gradle, or
react-native/expo in package.json), `site` (next, astro, vite, svelte, nuxt, gatsby or
remix in package.json, or a top-level index.html), `service` (a Dockerfile, or a server
framework: fastapi/flask/django... in pyproject.toml or requirements.txt, gin/echo/fiber/chi
in go.mod, axum/actix-web/rocket/warp in Cargo.toml, express/fastify/koa/hono/nestjs in
package.json), else `files`.

## Folders (the picker)

`GET /fs/dirs?path=&hidden=0` → `{"path": "/home/me/projects", "parent": "/home/me" | null,
"dirs": [{"name", "path", "is_project": bool, "is_git": bool, "registered": "p_ab12" | null}]}`.
`path` defaults to the server user's home. Only folders under the home and the server's
`allowed_paths` are listed (checked on the real path, so symlinks out are refused): 403
outside, 404 for a missing folder. `parent` is null at the top of an allowed area. Hidden
folders are left out unless `hidden=1`. At most 2000 entries, sorted by name.

## Suggestions

`GET /projects/suggestions` → `[{"path", "name", "kind", "is_git": bool, "sessions": 3,
"last_seen": 0}]`, newest first: folders where Claude Code sessions on this machine ran
in the last 14 days that no project (archived included) covers. Each is the git toplevel
of the session's cwd, or the cwd itself outside git; the home folder is never suggested.
Add one with `POST /projects {path}`.

`POST /projects/suggestions/dismiss` `{path}` → 204: never suggest that path again.

## Icons

A project shows its own app icon, found in its folder: an iOS `AppIcon`, an Android
`ic_launcher`, a web app's `apple-touch-icon` or `icon.png`, a favicon last (the list, best
first, is `PLACES` in `server/party_server/icons.py`). The server looks in the project's
folder and its subfolders two levels down, for PNG, WebP, JPEG and GIF only, and passes
over the icon a new Flutter app is generated with. Nothing is uploaded or copied.

- `GET /projects/{id}/icon` → the image, with the token like any other call. 404 when the
  project has none. Fetch it again when the project's `icon` changes
  (`/icon?v=<icon>` makes a cache key). `?size=144` scales a larger one down to that many
  pixels a side, as a PNG (at most 1024); older servers ignore it.
- `GET /projects/{id}/icon?path=<path>` → one of the icons found, for a chooser. 404 for a
  path the scan did not find.
- `GET /projects/{id}/icons` → `{"icons": [{"path": "ios/Runner/.../Icon-App-1024x1024@1x.png"}],
  "icon_path": "", "shown": "<path>" | null}`, best first. Looks again each time.

## Looks (no longer drawn)

Until 2026-12-03 the app drew each project as a pixel character. `look` is still stored and
returned, and nothing draws it.


`look` held only what the user changed:
`{"job": "machinist|archer|knight|chemist|mage|whiteMage|squire", "skin": "#rrggbb",
  "hair": "#rrggbb", "hair_style": "short|long|spiky|tied", "outfit": "#rrggbb",
  "trim": "#rrggbb", "cape": true}` (any subset). Stored as JSON on the project row,
max 4 KB.

## Settings

- `GET /settings` → `{"default_project": "", "chat_model": "", "dictation_url": ""}`.
  `dictation_url` is the realtime transcriber the app streams the microphone to
  (`dictation` in `server.toml`); '' hides the mic.
- `PATCH /settings` `{default_project?, chat_model?}` → the same. `chat_model` is '' for
  Claude Code's default, a model's id (below), or any other string, passed to
  `claude --model` as it is. 400 for a model id that does not exist.

## Models

What a chat can run on. Claude Code talks to anything that speaks the Anthropic Messages
API (`POST <base_url>/v1/messages`: vLLM, SGLang, LiteLLM, OpenRouter, a gateway), so a
model the user adds is their own server (with a `base_url`) or, without one, a name for
`claude --model` on the plan Claude Code is logged in to.

```
Model: {"id": "m_1a2b3c4d", "label": "Local Qwen", "base_url": "http://box:8000|''",
        "name": "qwen3-coder", "has_key": false, "context": 120000|null,
        "max_output": 8000|null, "builtin": false}
```

**An LLM gateway (optional).** With `gateway` set in the server's config (`PARTY_GATEWAY`),
the gateway's local models are listed too, after the built-in ones, as `builtin: true,
gateway: true` with ids `gw:<the gateway's id>`; a turn on one runs through the gateway
(`<gateway>/anthropic/party/<id>`), and a turn on the plan or on a server added here is
reported to it when it ends (`POST <gateway>/usage/report`). With the gateway down they are
not listed, and a chat set to one fails its turn. See `server/party_server/gateway.py`.

- `GET /models` → `{"models": [Model]}`: the built-in ones first (`builtin: true`, ids
  `''`, `opus`, `sonnet`, `haiku`), then the user's, oldest first.
- `POST /models` `{label, name, base_url?, api_key?, context?, max_output?}` → Model.
  A trailing `/v1` or `/v1/messages` on `base_url` is dropped.
- `PATCH /models/{id}` any of those → Model. `api_key` not sent keeps the key, `''`
  removes it. `context` / `max_output` sent as null go back to Claude Code's own.
- `DELETE /models/{id}` → 204. A `chat_model` setting on it goes back to `''`. A chat
  still set to it fails its next turn with an error saying so: it never falls back to
  the plan.
- `POST /models/test` `{base_url, name, api_key?}` or `{id}` (fields not given come from
  the saved model, key included) → `{"ok": true, "detail": "qwen3-coder answered"}`. One
  tiny message to the server; a server that refuses is `ok: false` with its words, still
  200.

The key is write-only: no route returns it. A turn on a model with a `base_url` runs with
`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` (the key, or `none`) and `ANTHROPIC_MODEL`
set, and `CLAUDE_CODE_MAX_CONTEXT_TOKENS` / `CLAUDE_CODE_MAX_OUTPUT_TOKENS` when given;
every other turn has those removed, whatever the server's own environment holds.

## Chats

A chat IS a Claude Code session: `claude -p --output-format stream-json --verbose
--resume <session_id>` run in the project's folder on the server's machine. The prompt goes
in on stdin, never argv. ONE worker per chat; messages sent during a turn queue and are
answered in order.

```json
Chat = {"id": "c_x", "project_id": "p_ab12", "title": "...", "session_id": "uuid|null",
        "model": "", "busy": false, "archived": false, "created_at": 0, "updated_at": 0,
        "last_text": "one line of the last reply", "error": ""}
Message = {"id": 1, "chat_id": "c_x", "role": "user|assistant", "text": "...",
           "pending": false,   // a user message still queued or being answered
           "created_at": 0}
Step = {"id": 1, "chat_id": "c_x", "turn": 3, "kind": "tool|thinking|text|error",
        "name": "Bash", "summary": "ls -la", "created_at": 0}
```

- `GET /chats?project_id=&archived=0` → `[Chat]` sorted `updated_at` desc
- `POST /chats` `{project_id, text?, model?}` → Chat. With `text`, the first turn starts.
  `model` as `chat_model` above; `''` follows the setting.
- `GET /chats/{id}` → `{"chat": Chat, "messages": [Message], "steps": [Step]}`;
  `?after=<message id>` returns only newer messages and steps of the running turn (none
  when no turn is running). A turn that fails leaves no assistant message: `chat.error`
  says why and the turn ends with an `error` step. A stopped turn ends with an `error`
  step `Stopped`.
- `POST /chats/{id}/messages` `{text}` → Message (202 semantics: queued)
- `POST /chats/{id}/stop` → Chat (kills the running turn; queued messages stay)
- `PATCH /chats/{id}` `{title?, archived?, model?, effort?}` → Chat. `model` and `effort`
  apply from the next turn.

**Open in the Claude app.** A chat is headless `claude -p` turns, which the Claude app does
not list. `POST /chats/{id}/open-in-claude` resumes the chat's session as a live
`claude --resume <id> --remote-control` in tmux, in the project's folder, and answers
`{"chat": Chat, "url": "https://claude.ai/code/session_…", "tmux": "party-chat-…",
"attach": "tmux attach -t …", "already": false}`. While it is open (`claude_open: true`,
`claude_url` on the Chat) Party runs nothing on it and a message is refused with 409.
`POST /chats/{id}/close-claude` ends that session and copies what was said there into the
chat (`imported`: how many messages); a `/clear` typed there moves the chat to the new
session. A session that ended by itself (`/exit`, a restart) is brought back the next time
the chat is read. 409 while a turn runs or before the first one.

**Questions.** `claude -p` has AskUserQuestion switched off, so every turn gets Party's own
`ask_user` tool (`party_server/ask_mcp.py`, passed with `--mcp-config` and allowed with
`--allowedTools`). Calling it ends the turn. The reply (an assistant Message) then carries
`"questions": [{question, header?, options: [{label, description?}], multiSelect?}]`, and
its `text` may be empty. To answer, `POST /chats/{id}/messages` with `answer_to: <that
message's id>` and `answers: {"<question>": "<answer>"}` (several answers joined with ", ")
besides the `text` to send; the reply then carries `"answers"` too. 404 for a message that
asked nothing, 409 when it is already answered.

**Thinking.** A chat's `effort` is how hard Claude Code thinks: `low`, `medium`, `high`,
`xhigh`, `max`, or `''` for Claude Code's own default. It is passed as `claude --effort`.
`POST /chats` takes it too.

**Pictures and files.** Upload each first, then name the uploads in the message:

- `POST /uploads` multipart, the field `file` (25 MB at most) →
  `{"id": "u_…", "name": "shot.png", "mime": "image/png", "size": 1234, "kind": "image|file"}`.
  A file with no extension is named by what its bytes are (PNG, JPEG, GIF, WebP, PDF).
- `GET /uploads/{id}` → the file, with the token.
- `POST /chats` and `POST /chats/{id}/messages` take `attachments: ["u_…"]` (10 at most).
  With any, `text` may be empty. A Message carries `"attachments": [Upload]`.

The file is kept beside the server's database, and the turn's prompt ends with its path,
so Claude Code opens it with its own Read tool. An upload no message names is removed a
day later; a chat's uploads go when the chat is deleted.
- `DELETE /chats/{id}` → 204
- `POST /chats/{id}/rewind` and `POST /chats/{id}/fork` `{message_id}` → `{"chat": Chat,
  "draft": str|null}`. Both make a new chat with the conversation up to the cut, and a
  copy of the Claude Code session cut at the same place (new session id). The cut is
  just before one of your messages (its words come back as `draft`, for the box) or just
  after a reply. A rewind archives the old chat; a fork leaves it. 409 while a turn runs,
  while the chat is open in the Claude app, or when the message is not in the session;
  400 for a loop's chat or a harness other than Claude Code.

## Agents

Every Claude Code session on the user's machines, registered by `party-hook` (Claude Code
hooks: SessionStart, UserPromptSubmit, Stop, Notification, SessionEnd). The app shows them
on each project's page (`GET /projects/{id}` → `agents`); `GET /agents` stays for
compatibility.

```json
Agent = {"session_id": "uuid", "machine": "chonky", "cwd": "/home/me/projects/gus",
         "project_id": "p_ab12|null",   // deepest project whose path contains cwd
         "branch": "main", "title": "...", "status": "working|idle|needs_you|ended",
         "status_text": "one line", "links": [{"url", "label"}],
         "url": "https://claude.ai/code/session_…|''",   // Remote Control link
         "name": "Claude Code's own name for it", "entrypoint": "cli|sdk-cli|...",
         "started_at": 0, "seen_at": 0, "ended_at": null, "cards": [Card]}
Card = {"id": 7, "session_id": "uuid", "project_id": "p_ab12", "kind": "secret",
        "title": "...", "body": {"names": [str], "note": "", "expires_at": 0},
        "status": "open|done|dismissed", "reply": {},
        "created_at": 0, "updated_at": 0, "done_at": null}
```

- `POST /agents/hook` (from party-hook) `{session_id, hook_event_name, cwd, machine,
  branch?, message?, notification_type?, last_text?, links?, name?, name_source?,
  attended?, bridge?, entrypoint?}` → Agent. `title` is the session's own title, else
  `name`, else the folder. A `derived` name never replaces a `user` or `ai` one.
- `GET /agents` → `{"agents": [Agent]}`: not ended, or with open cards; sessions with an
  open card first, then status `needs_you`, then `seen_at` desc. `?project_id=` filters.
  Also left out unless they have a card open: headless `claude -p` runs (Party's own chats
  among them: `entrypoint` sdk-… and no Remote Control link) and sessions not heard from
  in 3 days. `?all=1` lists everything.
- `PATCH /agents/{session_id}` `{title?, links?}` → Agent (`party-ask title` / `links`;
  links are added, not replaced)
- `DELETE /agents/{session_id}` → 204 (forget it and its cards)
- Cards. Only `secret` cards remain (questions are request files, above):
  - `POST /cards` `{kind: "secret", title, body, ttl?, cwd | project_id, session_id?, machine?}`
    → Card. The card belongs to `project_id`, else to the deepest project containing
    `cwd` on `machine` (default the server's); 400 when no project contains `cwd`, 404
    for an unknown `project_id`. `kind: "ask"` is a 400 ("use a request file: party-ask
    ask"). With no `session_id` the card goes to a stand-in agent `<machine>:<cwd>`.
    Body: `{"values": {"Name": "value"}, "note"?}` (1 to 10 values). Secret values are
    held in memory only, never written to the database, and dropped on done/dismiss, after
    `ttl` (default 3600 s, 60 s to 7 days; top level or in the body) or when the server
    restarts (the card is then closed as done). The card's `body` as returned is
    `{"names": [str], "note", "expires_at"}`.
  - `GET /cards/{id}` → Card (secret values are never returned here)
  - `GET /cards/{id}/secret` → `{"values": {...}}` (the app's Reveal / Copy); 410 once
    the card is closed or expired
  - `POST /cards/{id}/done` → Card; `POST /cards/{id}/dismiss` → Card (409 when already
    closed)
  - Ask cards created before 2026-12-02 were dismissed when the server upgraded.

## App releases (self-update)

The server hosts the app's own Android builds, so every Party server updates its own
users. Builds are stored in `releases/android/` beside the database (default
`~/.local/share/party/releases/android/`); the last 3 are kept.

```json
Release = {"build": 1796226098, "version": "0.1.0", "size": 52428800,
           "sha256": "hex", "patches": {"1796220000": 262115}, "notes": "", "published_at": 0}
```

- `GET /releases/android/latest` → Release; 404 when none has been published. The app
  offers an update when `build` is greater than its own versionCode.
- `GET /releases/android/{build}.apk` → the APK (`application/vnd.android.package-archive`,
  with Content-Length); 404 for an unknown or pruned build. Auth: the bearer header OR
  `?token=<token>` (this path only; the token is redacted from the access log). Download
  by build number and check the file against `sha256` before installing.
- `GET /releases/android/{from}-{build}.patch` → what changed between two builds
  (`application/octet-stream`; the format is in `server/party_server/apkpatch.py`); 404 when
  there is none. `patches` in Release lists the builds the latest one has a patch from, with
  its size in bytes. The app applies it to its installed APK and checks the result against
  `sha256`. Bearer header only.
- `POST /releases/android`, multipart: `file` (the APK), `build` (int, greater than the
  latest), `version`, `notes?`, `sha256?` → Release. The server computes the sha256 itself
  and refuses a mismatch with the given one (400). 400 for a file that is not a zip/APK
  or is empty, 409 when `build` is not greater than the latest, 413 over 512 MB. The APK
  is written to a temp file and renamed into place before `latest.json` is swapped in, so
  `latest` never names a build whose file is incomplete.

From the command line: `party-server publish app-release.apk --version 0.1.0 [--build N]
[--notes TEXT] [--url URL --token TOKEN]`. It reads the server's own config for the URL
and token. Pass `--build` equal to the APK's versionCode; it defaults to the current Unix
time.
