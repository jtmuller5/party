---
name: todo
description: Leave the user a todo on this project, something only they can do that should not hold up this session, and work through the todos they left for the agent. Use when a task needs the user later rather than now (a credential to rotate, an account or console step, a payment, a purchase, a decision that can wait, anything outward-facing), when you would otherwise end with "you'll also need to…" or "when you get a chance…", when the user says "add a todo", "put it on my list", "remind me to", or types /todo, and at the start of work in a project to see what the user left for you. Not for a question this session needs answered now (that is `party`), and not for a heads-up, result or FYI (that goes in your reply and .party/NOTES.md).
---

# Todos

A todo is something **only the user can do**, on **this project**, that does **not** block you.
It is a file, `.party/todos/<id>.json` in the project's folder, and Party shows each
project's open ones on that project (a teal count on its icon), so filing one is all it
takes for the user to see it. Todos are temporary and few: closing one deletes its file. They closes a task with a tick and answers a decision by tapping an option; a
loop run reads the answer on its next run.

Everything goes through one script. It works on the files directly (no server needed)
and finds the project from the folder you are in: the nearest one with a `.party/`, else
the git repo's top.

```bash
T=~/.claude/skills/todo/todo.py
python3 $T list                                   # always first
python3 $T add "Rotate the Stripe test key" --why "It leaked into a log on 12-04"
python3 $T ask "Ship 1.3.2 to Play production?" --option "Yes" --option "Not yet" \
  --recommend "Yes" --why "Crash-free 99.8% over 3 days" --detail "everything else"
python3 $T amend <id> --detail "new information"  # never a second todo about the same thing
python3 $T done <id> --note "what you did, with the commit"
```

## Which one

| Situation | Do |
|---|---|
| You need an answer to continue this session | ask in the chat (`party` skill), not a todo |
| the user must do something, and you can carry on | `add` |
| the user must choose between 2-4 options, and it can wait | `ask`, with `--recommend` |
| You learned more about one already open | `amend` it |
| A result, a correction, "no action needed", "solved" | NOT a todo: your reply and `.party/NOTES.md` |

## The ask

- One line, at most 120 characters, a question or an imperative. The user reads it on their
  phone. The script refuses anything longer.
- The reasoning goes in `--detail`; the one number or fact that decides it in `--why`.
- A decision's options are at most 60 characters each and say what happens ("Yes, ship
  it", not "Option A").
- Run `list` first. The script refuses an ask that matches an open one word for word, but
  a reworded one gets through, so read the list. If it is already there, `amend` it.

## Who wrote it

Each project's list is the user's own to-do list as well as yours (since 2026-12-05; it
replaced the Dodo app). Every todo says who added it, `by the user` or `by an agent`, and
`add`/`ask` mark yours as the agent's. The user can swipe one right in Party to hand it to an
agent: a Party chat in the project does it and closes it when done. A todo the user added for
himself is not yours to do unless he hands it over.

## Todos the user left for you

`list` also shows what the user left **for the agent**. Do those before other work unless the
project's `.party/LOOP.md` says otherwise, and close each with `done <id> --note` saying what
you did and the commit.

## Notes

- Without a shell (a restricted turn), write the file yourself:
  `.party/todos/<a-short-name>.json` holding `{"text": "<the ask>", "detail": "..."}`.
- Party only sees todos in folders that are Party projects.
