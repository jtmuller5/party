# Party

Party shows your projects as a home screen: each one its own app icon, found in its
folder, with a level that grows as you work in it. Each project carries the Claude Code sessions working
in that project and any questions those sessions are waiting on you for. You can also chat
with Claude Code in any project from your phone.

| Path | What |
|---|---|
| `server/` | `party-server`: a small FastAPI + SQLite server that runs on the machine with your projects. Projects, chats (Claude Code sessions), agents and their question cards |
| `cli/` | `party-hook` (a Claude Code hook that registers every session) and `party-ask` (lets a session ask you questions, and ask you for a secret or a file with a drop), and `party-status` (every party and how it is going, in one text short enough for an SMS) |
| `app/` | The React Native app |
| `omarchy/` | The native desktop app for Omarchy (C++ and Qt Quick) |
| `connector/` | An MCP server that lets Claude, voice chat included, send work to your projects ([docs/connector.md](docs/connector.md)) |
| `skills/` | Claude Code skills: `party` (`party-ask`), `todo` (leave a todo on a project), `loops` (a project's loops) and `compete` (a project's competitions, with the runner Party starts) |

The HTTP API is in [docs/api.md](docs/api.md). A project can also have **loops**:
recurring, unattended Claude Code runs in its folder, each with its own schedule and focus
([docs/loop-engine.md](docs/loop-engine.md)).

## Run the server

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and Claude Code (`claude`) logged
in on the same machine.

```bash
cd server
uv run party-server
```

The first start generates an API token, saves it to `~/.config/party/token` (mode 600)
and prints that path. `uv run party-server --print-token` prints the token again. The app
asks for the server URL and this token.

By default the server listens on `127.0.0.1:8140`. To reach it from your phone, bind it to
an address only your devices can reach, such as a Tailscale or WireGuard address:

```bash
PARTY_HOST=100.64.0.5 uv run party-server
```

### Configuration

Settings come from `~/.config/party/server.toml`, and environment variables override the
file.

```toml
host = "127.0.0.1"
port = 8140
# token = "..."              # default: generated into ~/.config/party/token
# db = "~/.local/share/party/party.db"
claude_bin = "claude"
skip_permissions = false
permission_mode = "acceptEdits"
# name = "my-server"         # shown in the app; default: the hostname
turn_timeout = 21600         # seconds before a stuck chat turn is killed (6 h)
roots = ["~/projects"]       # folders to watch, added on the first start
allowed_paths = []           # folders the app may browse besides your home
scan_interval = 300          # seconds between rescans of watched folders; 0 = never
loops = false                # run the loops' clocks here (docs/loops.md); one server only
trust_local = false          # requests from this machine need no token (a loop run's curl)
```

| Env | Default |
|---|---|
| `PARTY_HOST` | `127.0.0.1` |
| `PARTY_PORT` | `8140` |
| `PARTY_TOKEN` | generated on first run |
| `PARTY_DB` | `~/.local/share/party/party.db` |
| `PARTY_CLAUDE_BIN` | `claude` |
| `PARTY_SKIP_PERMISSIONS` | `false` |
| `PARTY_PERMISSION_MODE` | `acceptEdits` |
| `PARTY_NAME` | the hostname (shown in the app) |
| `PARTY_MACHINE` | the short hostname (new projects' machine, matched against `party-hook`'s) |
| `PARTY_TURN_TIMEOUT` | `3600` |
| `PARTY_ROOTS` | none (`:`-separated paths) |
| `PARTY_ALLOWED_PATHS` | none (`:`-separated paths) |
| `PARTY_SCAN_INTERVAL` | `300` |
| `PARTY_LOOPS` | `false` |
| `PARTY_TRUST_LOCAL` | `false` |
| `PARTY_CONFIG` | `~/.config/party/server.toml` |

### Permissions in chats

A chat runs `claude -p` in the project's folder, and nobody is at a terminal to approve
tool calls. With the default `skip_permissions = false`, chats run with
`--permission-mode acceptEdits`: Claude can read and edit files in the project, and a tool
call that needs approval (most shell commands) is refused. `permission_mode` takes any of
Claude Code's modes (`default`, `acceptEdits`, `plan`, `auto`, `dontAsk`,
`bypassPermissions`).

`skip_permissions = true` runs chats with `--dangerously-skip-permissions`. Anything typed
into a chat then runs on the server as your user, with no limits. Turn it on only when the
server is bound to an address that only you can reach.

## Adding projects

A project is a folder on the server's machine. Party adds projects three ways, and you
can mix them.

Watched folders (roots). Point Party at a folder that holds your projects, such as
`~/projects`, and every project inside it becomes a project in the app. In the default
`git` mode a subfolder counts when it is a git repo or has a manifest (package.json,
pubspec.yaml, pyproject.toml, Cargo.toml, go.mod and similar). `any` mode takes every
subfolder. `depth` (1 to 3) sets how far down Party looks, and Party never looks inside
a project it found, so a monorepo stays one project. Party rescans every few minutes:
new folders appear, a deleted folder shows as missing until it comes back, and a project
you archive stays archived. List roots in `server.toml` (`roots = ["~/projects",
"~/work"]`) or add them from the app.

Standalone projects. Add any single folder on the machine from the app's folder picker
(`POST /projects`). Party fills in the name, kind and color from the folder. A standalone
project always wins over a watched folder that finds the same path.

Suggestions. When a Claude Code session runs in a folder that is not a project yet, the
app offers that folder's git repo as a one-tap "Add as project". Dismissed suggestions
don't come back.

The folder picker and roots only reach folders under your home and the `allowed_paths`
you configure.

## Install the CLI

```bash
uv tool install ./cli
```

To upgrade after pulling, run `uv tool install --force --reinstall ./cli`; without
`--reinstall`, uv reuses its cached build of the same version. The install puts
`party-hook`, `party-ask` and `party-status` on your PATH (usually `~/.local/bin`). They use
only the Python standard library.

On the server's own machine they read the token from `~/.config/party/token`. On any
other machine, create `~/.config/party/client.toml`:

```toml
url = "http://100.64.0.5:8140"
token = "the server's token"
```

`PARTY_URL` and `PARTY_TOKEN` override the file.

## Register the hooks

Add `party-hook` to `~/.claude/settings.json` on every machine where you run Claude Code.
Merge this into the file's existing `hooks` object if it has one:

```json
{
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command", "command": "party-hook", "timeout": 5}]}],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "party-hook", "timeout": 5}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "party-hook", "timeout": 5}]}],
    "Notification": [{"hooks": [{"type": "command", "command": "party-hook", "timeout": 5}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "party-hook", "timeout": 5}]}]
  }
}
```

`party-hook` prints nothing, always exits 0, and gives up on the server after 1.5
seconds, so a server that is down never slows a session.

## Parties

Give a goal to a coordinator, in a project or a new one. It starts engineers, researchers and
verifiers, each with a checker that flags work that does not make sense, and they talk in a forum
you can read and join from the app. You pick a model for the coordinator, for each kind of agent
and for the checkers. Allow several models for one kind of agent and the coordinator chooses between them, and
a party can be given more questions or themes at any time. Crash a party to stop everybody, have critics go
over the work, and start again with their notes.

You can also keep agents of your own: describe one in a sentence or fill in its name, role, prompt
and look. Pick who comes along when you throw a party, tag them there with @, and they level up
with the work they do. Agents who go together can be saved as a group. The calls are in [docs/api.md](docs/api.md#parties).

## Competitions

A project's competitions (agents racing on one task, scored by blind judges) are created,
started and stopped from its page in the app. The runner is `skills/compete/compete.py`,
which the server starts from this repository. Restarting the server never stops a competition: on Linux each runner gets its own systemd scope. To run competitions from a Claude Code
session too, copy the skill (a copy, not a symlink):

```bash
mkdir -p ~/.claude/skills && cp -r skills/compete ~/.claude/skills/
```

A local model can compete through an Anthropic-compatible gateway: set `COMPETE_GATEWAY`
(default `http://127.0.0.1:8180`; the server passes its own `gateway` on).

## Let sessions ask you questions

Copy the skill into your Claude Code skills folder:

```bash
mkdir -p ~/.claude/skills && cp -r skills/party ~/.claude/skills/
```

A session asks you something in its chat as usual, and also writes the question as a
request file into its project, so you can answer in either place:

```bash
party-ask ask --question "Which bucket should the backups go to?" --choice prod --choice staging
# request r_1796226098_a1b2c3: /home/me/projects/app/.party/requests/r_1796226098_a1b2c3.json
party-ask wait r_1796226098_a1b2c3 --timeout 3600
party-ask close r_1796226098_a1b2c3 --answers '{"answer": "prod"}'   # you answered in the chat
```

Requests live in `<project>/.party/requests/`, one JSON file each. `party-ask` also writes
`<project>/.party/.gitignore` so the folder stays out of git. The server watches that
folder in every project on its machine, and the request shows on the project's page in the
app. Your answer is written back into the same file. Asking and waiting work while the
server is down.

Sessions on other machines can't reach the server's folders, so they ask in their chat.
`party-ask secret` shows you a password or key on the project's page; the server holds the
value in memory only. `party-ask --help` lists every command.

### Drops: give a session a secret or a file

When a session needs something only you have on the server's machine (an API key, an
OAuth client JSON, a `.p8`), it asks with a drop instead of asking you to paste it in the
chat:

```bash
party-ask drop "OpenAI API key" --dest ~/.config/myapp/openai_key --hint "starts with sk-" --wait
party-ask drop "App Store Connect key" --dest ~/keys/AuthKey.p8 --file
```

The drop is a todo on the project (on your default project when the folder is in none):
it shows on the project's page and in For you. You open it, paste the text or choose a
file, and Send. The server writes it
to `--dest` with mode 600, through a temp file and a rename. The value never goes into the
database, a log or the chat. `--dest` must be under the server user's home or
`allowed_paths`; an existing file is refused unless the drop says `--overwrite` (then the
old one is kept as `.bak`). Files are limited to 25 MB. Only the server's own machine can
ask for a drop, so the token on your phone cannot choose where things are written.

A drop's todo file holds what to ask for and where it goes, never the value, so a waiting
drop survives a server restart. Drops expire after a day (`--ttl`).

## Publish app updates

The Party server hosts the Android app's builds, and the app updates itself from your
own server. The app compares a published `build` with its own `versionCode`, so publish
each APK with `--build` set to the versionCode it was built with:

```bash
cd server
uv run party-server publish ../app/android/app/build/outputs/apk/release/app-release.apk \
  --build 1796226098 --version 0.1.0 --notes "First build"
```

Use the Unix time of the build as the versionCode, as Gus does: it always grows and fits
Android's limit until 2036. Without `--build`, publish uses the current Unix time. From
another machine, add `--url http://host:8140 --token TOKEN`. The server keeps the last 3
builds in `releases/android/` next to its database.

The Mac app (`app/macos`) is built on a Mac with `app/ship-mac.sh`, and updates itself
through Sparkle from `releases/mac/` on the same server. See [docs/mac.md](docs/mac.md).

## Develop

```bash
cd server && uv run pytest        # all of it, 8 at once; -n 0 for one process
cd cli && uv run pytest
```

The server tests run chats against a fake `claude` (`server/tests/fake_claude.py`), so
they never start a real Claude Code turn.

## License

MIT. See [LICENSE](LICENSE).
