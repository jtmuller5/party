# The connector: Party from a Claude chat

`connector/` is a remote MCP server. Added to Claude as a custom connector, it lets a
normal chat pass work to the agents in your projects: "tell Lantern to fix the keyboard
lag", then later "how is Lantern doing?".

| Tool | What it does |
|---|---|
| `list_projects` | Names, what is working, what needs you |
| `list_models` | The models an agent can run on, and the default |
| `send_instruction` | Starts a chat in one project, or continues one by `chat_id`, on the `model` you name |
| `create_project` | Makes a project of any kind from a description and starts building it, on the `model` you name. `mobile_app` says whether it is a phone app |
| `check_status` | Recent work, one project's work, or one chat's last reply |
| `answer_question` | Passes on your answer to a question an agent asked |
| `defer_requests` | Hides open requests until a day you name: "next week", "Friday", a date |
| `undefer_requests` | Brings deferred requests back now |
| `stop_work` | Stops the run in one chat |
| `start_competition` | Several agents do the same task in one project, and a judge scores them |
| `start_bracket` | Agents write bots for a game, which play a 1v1 knockout |
| `start_arena` | The same, with every bot in every game, for points |
| `check_competitions` | What is going on, or one competition's standings and winner |
| `stop_competition` | Stops one after its round, or at once |
| `list_party_agents` | Your own agents and your groups of them |
| `create_party_agent` | Makes an agent you keep, written from a description |
| `throw_party` | Starts a party on a goal, in a project or a new one, with the agents and groups you name |
| `check_parties` | What is going on and what waits for you, or one party's news, agents and result |
| `answer_party_question` | Passes on your answer to a party's question |
| `add_to_party` | One more question or theme. A party that had ended starts again |
| `stop_party` | Stops a party and its agents |
| `crash_party` | Stops everyone, has critics go over the work, then starts them fresh |
| `fire_coordinator` | Puts a new coordinator in place of a party's, on the same model or another |

**Routing.** The connector matches the project by name, ignoring case, spaces and
punctuation. When a name is unknown or could mean several projects it sends nothing and
returns the names, so Claude picks the plain match or asks you.

**Models.** Say one ("have Sonnet fix the keyboard lag in Lantern") and that chat runs on it, and
stays on it. Say none and it is the server's default. The list is the app's own picker: the
gateway's models, less its roles, and any added in Party. A name that is unknown, unclear or
not being served sends nothing and says so; it never falls back to the default. Plan models
are always the latest of their kind, so "Opus 4" is refused rather than run on another.

**New projects.** `create_project` has a required input, `mobile_app`. Put a name in the
request ("a stopwatch called Lap Dog") or Party picks one.

- *True* calls `POST /new-app`, the same route as the home screen's New app widget, so it
  needs `new_app_skill` set on the server ([api.md](api.md)).
- *False* calls `POST /new-project`, for a website, a server, a script or anything else. The
  agent gets an empty git repository and the request, and none of the phone app setup.

**Deferring.** "Defer these until next week" hides those requests until then: they leave
`check_status`, `list_projects` and the app, and come back by themselves. "Next week" is its
Monday, "next month" its 1st, "Friday" the coming one and "next Friday" the one in next
week; the reply says the day it picked. Ask what is deferred and `check_status` and
`list_projects` take `include_deferred`. It covers requests only, not todos, drops or a
session waiting on a prompt, so a project can still need you for one of those.

**Competitions.** The three start tools call `POST /projects/{id}/competitions`, as the app's
New competition screen does, with `auto_start` on.

- *Models* are matched by name ("opus", "GPT Sol", "Gemini Pro", "Qwen"). A name that fits
  several, such as "Gemini", starts nothing and returns the choices. With no names you get a
  mix, one from each provider first: 4 competitors in a bracket or arena, 2 in a judged one.
- *Games* are the `games/<name>/` folders of your projects. The connector looks through them
  all, so you only name a game when there is more than one.
- *A judged competition* first gets a setup chat that writes the brief and the scoring, then
  starts by itself.
- *Stopping* one that is still being set up stops its setup chat.

**Parties.** "Throw a party with Jax and the app crew to find out why Lantern starts slowly."

- *Who comes along* are your own agents, by name, by group or "everyone". Name nobody and the
  coordinator makes its own agents. A name nobody has starts nothing.
- *Models* can be given for each role, several if the coordinator may choose. What you do not
  mention (models, how many work at once) is as in your last party.
- *Which party* goes by its title or its project. Of several in one project it takes the only
  one going on, and otherwise asks.
- *Questions* from parties are in `check_status` too, so "what needs me?" finds them.

**Replies.** `send_instruction` and `create_project` return at once. A connector cannot make Claude speak up
later, so ask for the status when you want it.

## Security

Whoever holds the connector's token can create projects, start agents, run competitions and throw parties of up to 12 agents at once that act on your machine with
whatever permissions your chats have (`skip_permissions`). So:

- It is a separate process on `127.0.0.1`. Point the public tunnel at it, only at `/mcp`,
  and never at Party.
- It has its own token, not Party's. To cut access, replace the file and restart.
- Set `allowed_ips` to Anthropic's
  [outbound ranges](https://platform.claude.com/docs/en/api/ip-addresses). The check reads
  `CF-Connecting-IP`, so it needs a Cloudflare tunnel; leave it empty behind anything else.
  All Claude users share those addresses, so the token is still the real lock.

## Set up

```bash
(umask 077; openssl rand -hex 32 > ~/.config/party/connector_token)
```

`~/.config/party/connector.toml`:

```toml
party_url = "http://127.0.0.1:8140"
port = 8142
allowed_ips = ["160.79.104.0/21", "153.61.216.0/21"]
```

Run it with `cd connector && uv run python party_connector.py`, route an HTTPS host name to
it, then in Claude open Customize > Connectors > Add custom connector. The URL is
`https://<host>/mcp`, sign-in is an API key, the header is `Authorization` and its value is
`Bearer <token>`.

Tests: `cd connector && uv run pytest`.
