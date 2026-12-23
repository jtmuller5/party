# The connector: Party from a Claude chat

`connector/` is a remote MCP server. Added to Claude as a custom connector, it lets a
normal chat pass work to the agents in your projects: "tell Lantern to fix the keyboard
lag", then later "how is Lantern doing?".

| Tool | What it does |
|---|---|
| `list_projects` | Names, what is working, what needs you |
| `list_models` | The models an agent can run on, and the default |
| `send_instruction` | Starts a chat in one project, or continues one by `chat_id`, on the `model` you name |
| `create_project` | Makes a project for a new app from a description and starts building it, on the `model` you name |
| `check_status` | Recent work, one project's work, or one chat's last reply |
| `answer_question` | Passes on your answer to a question an agent asked |
| `stop_work` | Stops the run in one chat |

**Routing.** The connector matches the project by name, ignoring case, spaces and
punctuation. When a name is unknown or could mean several projects it sends nothing and
returns the names, so Claude picks the plain match or asks you.

**Models.** Say one ("have Sonnet fix the keyboard lag in Lantern") and that chat runs on it, and
stays on it. Say none and it is the server's default. The list is the app's own picker: the
gateway's models, less its roles, and any added in Party. A name that is unknown, unclear or
not being served sends nothing and says so; it never falls back to the default. Plan models
are always the latest of their kind, so "Opus 4" is refused rather than run on another.

**New apps.** `create_project` calls `POST /new-app`, the same route as the home screen's
New app widget, so it needs `new_app_skill` set on the server ([api.md](api.md)). Put a name
in the request ("a stopwatch called Lap Dog") or Party picks one.

**Replies.** `send_instruction` and `create_project` return at once. A connector cannot make Claude speak up
later, so ask for the status when you want it.

## Security

Whoever holds the connector's token can create projects and start agents that act on your machine with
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
