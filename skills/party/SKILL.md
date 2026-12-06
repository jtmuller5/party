---
name: party
description: Put a question you are asking your user in the Party app as well as in the chat, so they can answer in either place. Ask in your reply as usual; the same question is also a request file in the project's own folder, shown on the project's page in Party, and whichever answer comes first wins. Only a session nobody reads (a headless run, a loop) asks in Party alone. Use it to collect values and decisions only the user can give, such as an ID or URL they copy from a console, a choice between options, a yes or no, a number, or a short explanation. A task only the user can do (creating an OAuth client, approving something in a web UI, testing on their phone) becomes a question that collects its result, with a help line and a link, not a numbered walkthrough. Also shows the user a secret (a new password or API key) without it landing in the chat, gets a secret or a file FROM the user onto this machine (a drop: an API key, an OAuth client JSON, a .p8, a .env line, an export), and names this session. Use whenever you would otherwise end a turn with "Can you tell me...", "Which do you want...", "Now you need to: 1. ... 2. ...", or when the user says "ask me in Party".
---

# Party

Party shows each project the user works on, with the questions its sessions are waiting
on. You ask a question by writing a request file into the project:
`<project>/.party/requests/<id>.json`. The Party server watches that folder and shows the
request on the project's page, and the user's answer is written back into the same file.

`party-ask` writes and reads those files for you. The project is the git toplevel of your
current folder (or the folder itself outside git); `--project PATH` picks another.
`party-ask` also writes `<project>/.party/requests/.gitignore`, so the requests never land in git
(the rest of `.party/` is the project's committed Party files).

Requests only reach the user when the project is on the machine that runs the Party
server. If the answer never arrives and `party-ask list` shows the request still open,
ask in the chat only.

## Ask in the chat, and in Party as well

A question goes in BOTH places: in your reply, where your user would expect it, and in Party,
so they can also answer from their phone. Party is the second copy, not a replacement.
Whichever answer comes first is the answer.

1. Write the request (`party-ask ask`, below) and start `party-ask wait <id>` in the
   background.
2. End your turn with the question in the chat, in full: the same wording, and the same
   options as a numbered list. Ask it as plain text in your reply, not with a tool that
   blocks until it is answered, or an answer given in Party cannot reach you. Don't add a
   line saying it is also in Party.
3. Your user answers in the chat: run `party-ask close <id> --answers '{"<question id>": <value>}'`
   so the request leaves Party, then carry on. The background wait ends with those same
   answers; ignore it.
4. The wait ends first (exit 0): they answered in Party. Carry on with those answers.

**Party only**, with nothing to wait for in the chat: a session nobody is reading, such
as a headless `claude -p` run, a loop or a scheduled job. There the request is the only
way to reach your user.

## Writing the request

One question, from the command line:

```bash
party-ask ask --question "Which bucket should the backups go to?" --choice prod --choice staging
party-ask ask --question "Paste the OAuth client ID" --help-text "Auth Platform > Clients" \
              --link "https://console.cloud.google.com/auth/clients"
party-ask ask --question "Ship it tonight?" --type yes_no
```

Each prints `request <id>: <path of the file>`.

For several questions, write a JSON file and pass it:

```json
{"title": "OAuth client",
 "intro": "I need two things from the Google Cloud console.",
 "questions": [
  {"id": "client_id", "label": "Paste the client ID",
   "help": "Create one of type Web application",
   "link": "https://console.cloud.google.com/auth/clients",
   "placeholder": "1234-abc.apps.googleusercontent.com"},
  {"id": "project", "label": "Which project should it live in?", "type": "choice",
   "options": ["app-prod", "app-staging"], "default": "app-prod"},
  {"id": "scopes", "label": "Scopes", "type": "multi",
   "options": ["read", "write"], "optional": true},
  {"id": "published", "label": "Is the consent screen published?", "type": "yes_no"},
  {"id": "users", "label": "How many test users?", "type": "number", "optional": true},
  {"id": "notes", "label": "Anything odd in the console?", "type": "long", "optional": true}
 ]}
```

```bash
party-ask ask /tmp/q.json                     # prints: request <id>: <file>
party-ask wait <id> --timeout 3600            # run it in the background
```

| Field | Meaning |
|---|---|
| `id` | the key in the answers (default `q1`, `q2` and so on; `answer` for the one-liner) |
| `label` | the question, in plain words |
| `type` | `text` (default), `long` (multi-line), `choice` (one of `options`), `multi` (any of `options`), `yes_no`, `number` |
| `options` | required for `choice` and `multi`; at most 20 |
| `placeholder`, `default` | an example in the box; a starting answer |
| `optional` | the user may submit without it (its answer is `null`) |
| `help` | one line under the question: where to find the value |
| `link` | an Open button beside the question |

`intro` is short markdown above the questions: why you are asking, in a sentence or two.

`wait` reads the file and exits with:

| Code | Meaning | Do |
|---|---|---|
| 0 | answered; prints `{"answers": {id: value}, "note"?}` | carry on, and read `note` if there is one |
| 3 | dismissed in Party | the question still stands in the chat: wait for the reply there. In a session nobody reads, stop and say what you can't do without the answer |
| 2 | still waiting when the timeout ran out | wait again |

To change the questions, `party-ask revise <id> /tmp/q.json` rewrites the request and
reopens it with its answers cleared. Then wait again. `party-ask show <id>` prints the
request, and `party-ask list` lists the open requests in this project.

`party-ask close <id>` marks a request answered when the user answered in the chat
(`--answers` records what they said; `--note` replaces "Answered in the chat").

## Things only the user can do

Ask for what the task produces, and let `help` and `link` say where it is:

- Creating an OAuth client: "Paste the client ID", with `link` to the console page.
- Approving a PR or a deploy in a web UI: "Approved?" as `yes_no`, with `link` to the page.
- Testing on their phone: "Did the reminder arrive?" as `yes_no`, plus an optional `long`
  question for what they saw.

If something needs a long explanation first, put the explanation in your chat reply and
ask the question in the request.

## Show the user a secret

A request is a file on disk, so never ask for or put a secret in one. To show the user a
password, a new API key, or anything they must copy but should not find lying around:

```bash
party-ask secret "Admin key" ./admin_key.txt --note "Save it in your password manager"
openssl rand -base64 24 | party-ask secret "Router admin password" - --ttl 600
party-ask secret "Postgres login" /tmp/login.json   # {"User": "...", "Password": "..."}
```

- The value comes from a file or stdin (`-`), never an argument, so it stays out of the
  command line and your transcript. Don't `cat` it first.
- `secret` needs the Party server. The server holds the value in memory only, shows it on
  the project's page, and drops it when the user closes it, after `--ttl` seconds
  (default 3600), or when the server restarts.
- A secret needs no `wait`.

## Get a secret or a file from the user (drops)

When you need something only the user has, on this machine's disk (an API key, a token,
an OAuth client JSON, a `.p8` or `.pem`, a `.env` line, request headers from their
browser, an export), never ask them to paste it in the chat or to save it to a path
themselves. Ask with a drop: a card shows on the project's page in Party (or, when your
folder is in no project, in the drops sheet on the Units screen), they paste the text or
pick a file on their phone, and the server writes it to the path you named.

```bash
party-ask drop "OpenAI API key" --dest ~/.config/myapp/openai_key \
    --hint "starts with sk-" --note "platform.openai.com > API keys > Create" --wait
party-ask drop "App Store Connect key" --dest ~/keys/AuthKey.p8 --file \
    --note "App Store Connect > Users and Access > Integrations > Keys"
party-ask wait-drop d_1a2b3c4d5e6f --timeout 3600     # run_in_background: true
```

| Need | Add |
|---|---|
| One pasted value (a key, a token, a JSON blob) | nothing: the paste is trimmed and written as the whole file |
| A file, byte for byte (`.p8`, `.zip`, an image), up to 25 MB | `--file` |
| An expected format the app checks as they paste | `--hint "JSON"`, `--hint "starts with sk-"` |
| Where to find it, click by click | `--note` |
| Replace a file that exists | `--overwrite` (the old one is kept as `<dest>.bak`); without it the drop is refused |
| Longer than a day | `--ttl SECONDS` (default 86400, at most 7 days) |

- The file is written with mode 600 (new folders 700), atomically. `--dest` must be under
  the server user's home (or the server's `allowed_paths`).
- `wait-drop` (and `drop --wait`) exits 0 when the file is written and prints only its path
  and size; 3 when the user dismissed the drop (stop asking, say what you can't do without
  it); 2 when the wait ran out (wait again); 4 when the drop is gone (it expired, or the
  server restarted and lost it: ask again).
- Drops need the Party server on THIS machine: it is what writes the file. A session on
  another machine asks the user in the chat how they would like to get the value there.
- Never print the value. Not with `cat`, not in a log line, not in your reply. To check
  it, print its shape: the keys, the length, whether it parses.
- Delete a drop that was only a stepping stone (raw headers you turned into a config).
- One drop per file. For a `.env` that already has other lines, drop into a scratch path
  and merge the line yourself; `--overwrite` replaces the whole file.

## Name this session

Party names a session after Claude Code's own title, or its folder. Set a title when the
work has a name, such as a ticket or a feature:

```bash
party-ask title "Fix the login redirect"
party-ask links https://github.com/acme/app/pull/412 --label "PR #412"
```

The Stop hook picks up PR and issue links in your replies and tool output. Pin a link by
hand only when the hook would miss it. Both need the server.

## Rules

- Never put a secret in a request. To show one, use `secret`; to get one, use `drop`.
- Write one request per task, with every question you need now. Revise that request
  instead of writing a second one beside it.
- Keep it short: a handful of questions, plain labels, and choices where the answers are
  known in advance.
- Ask only what the user alone knows or decides. Answer everything else yourself by
  reading the code or the docs.
- A finding, a milestone or "done" that needs nothing from the user goes in your reply,
  not in a request.
