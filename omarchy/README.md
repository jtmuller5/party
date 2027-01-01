# Party for Omarchy

Party's projects, agents and parties in a native window that follows the Omarchy theme and language. It talks to the same Party server as the phone app.

- **Parties**: the ones that wait for you first. Open one to read its feed, answer its questions, write to the coordinator, comment in a thread, add to its goal, change how many agents work at once, stop or resume it, or delete it.
- **Agents**: your own agents, what each is doing, its level, skills and notes.
- **Projects**: every project with its parties, open questions and latest chats.

Crashing a party, firing a coordinator, competitions, and making or editing agents are in the phone app.

## Connect

The first start asks for the server's address and its token. They are kept in `~/.config/party/client.toml`, which only you can read and which Party's command line client uses too. `PARTY_CLIENT_CONFIG` names another file. Projects' app icons are kept in `~/.cache/party/icons/`.

## Shortcuts

| Keys | |
| --- | --- |
| `Ctrl+1` `2` `3` | Parties, Agents, Projects |
| `Ctrl+N` | Throw a party |
| `Ctrl+↑` `↓` | The one above or below |
| `Enter` / `Shift+Enter` | Send / new line (`Ctrl+Enter` sends in a dialog) |
| `Esc` | Leave a thread |
| `Ctrl+.` | Stop the party, after a question |
| `Ctrl+R` | Read everything again |
| `F1` | Show the shortcuts |
| `Ctrl+Q` | Quit |

## Build

```sh
bin/build
bin/test
cmake --install build --prefix ~/.local
```

The tests and `tests/demo.json` use made-up parties and never reach a real server.
