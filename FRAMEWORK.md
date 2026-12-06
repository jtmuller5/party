# The project framework

Loaded into every session in this project, by hand or by a loop, through the managed
block in `CLAUDE.md`. Party (`~/projects/party`) keeps it and mirrors each project's
record into the repo's `.party/` folder. Todos are the `todo` skill; loops and Party's
loop API are the `loops` skill.

## Where things go: one question per file, under `.party/`

| File | Answers |
|---|---|
| `GOAL.md` | what this is for, what done looks like (≤40 lines) |
| `LOOP.md` | how to work it: priorities, build and verify, what not to touch (≤150) |
| `PROJECT.md` | how the code is put together: stack, commands, architecture, conventions, relevant tech docs, gotchas (≤400) |
| `PLAN.md` | what is next (≤100) |
| `NOTES.md` | what happened: findings, traps (≤300) |
| `DEPLOY.md` | how it ships: environments, release, gates, verify, rollback, secrets (≤200; may still be a template marked `<!-- gus: template, not filled in yet -->`) |

`GOAL.md`, `LOOP.md` and `PROJECT.md` are already loaded; read the others when the task
needs them. `inbox.md`, `updates.md` and `loops.md` are snapshots Party writes; `todos/` holds
the open todos, one file each (the `todo` skill); `project.yaml`, `mail.yaml` and `loops/` belong to Party and the loops.

## Rules

- **Before real work, see what Joe left you**: `python3 ~/.claude/skills/todo/todo.py list`.
  Do those first unless `LOOP.md` says otherwise. (A loop run already has them in its prompt.)
- **Write down what you learn before you finish, in the file it belongs in**: code and
  architecture in `PROJECT.md`, how to work the project in `LOOP.md`, how it ships in
  `DEPLOY.md`, what happened in `NOTES.md`, what is next in `PLAN.md`.
- **Keep to the caps.** A file over its cap gets trimmed: move out what is no longer
  current, don't only append.
- **`CLAUDE.md` is managed: never add to it.** Party rewrites its block. Anything you
  would put there goes in one of the files above.
