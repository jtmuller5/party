#!/usr/bin/env python3
"""GOAL.md — the project's goal, kept in the project's folder rather than in the row.

Asked 2026-09-17: *"can we make sure that the goal is included somewhere in the
project files so that an agent that is working on the project can update the goal?"*

The goal used to live only in `projects.goal` and reached a run as one line of the
prompt header. A run could READ it and had no way to change it, so a project whose
direction had moved on carried a sentence written months earlier, and the only hand that
could fix it was the user's, on a phone.

**THE FILE IS THE TRUTH AND THE COLUMN IS A CACHE.** `GOAL.md` in the project's folder
is what the run reads and what the run may rewrite; the column exists so the phone can
draw a goal without an SSH round trip per row. Every sync copies the file over the
column, never the other way round -- the one exception being a project that has no
GOAL.md yet, which is SEEDED from the column it already had. That seeding is what
carries the 34 goals imported from fun-money into their folders, one per project, the
first time each is synced.

Editing the goal from the phone WRITES THE FILE FIRST and fails the save if it cannot
(503). A column saved against a machine that was unreachable would be reverted by the
next sync with no trace, which is the failure mode that makes a cache feel haunted.

Kept SHORT on purpose (`GOAL_MAX_LINES`). PLAN.md and NOTES.md already exist for what
happened and what is next; a goal that grows into a third diary is a goal nobody reads,
and it goes into the header of every single run.
"""

import shlex
import subprocess

GOAL_FILE = ".party/GOAL.md"

# What the prompt asks for, and what the size line quotes. Not enforced by truncation:
# a run that writes 80 lines is told the number next time, the same way NOTES_FILES
# works -- a cap that silently eats the second half of somebody's paragraph is worse
# than one that is over.
GOAL_MAX_LINES = 40

# Reading is a `cat` over SSH with nothing waiting on it, so both ends are short. The
# write is a little longer because it may have to make the folder's parent on a cold
# machine.
READ_TIMEOUT = 15
WRITE_TIMEOUT = 20

# Printed by the read script before the file, so an EMPTY GOAL.md is told apart from a
# folder that could not be reached. Without it both arrive as "" and an unreachable
# machine looks exactly like a project with no goal -- which would then be "fixed" by
# seeding the column back over a file that was there all along.
MARK = "__GUS_GOAL__"


class GoalUnreachable(Exception):
    """The folder could not be read or written. Carries what the shell said."""


def _ssh_argv(machine, script: str) -> list[str]:
    """The same shape `loops._shell` uses, minus the capture of stdin.

    A LOGIN SHELL on both ends: a remote non-interactive shell is missing most of the
    environment, and this runs beside git commands that need the credential helper.
    """
    if machine["target"] == "local":
        return ["bash", "-lc", script]
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
            machine["target"], "bash -lc %s" % shlex.quote(script)]


def read_goal(machine, path: str) -> str | None:
    """The contents of GOAL.md, `""` when there is no file, `None` when unreachable.

    Three answers, not two, and the difference decides whether `sync` seeds the file
    from the column or leaves everything alone.
    """
    script = (f"cd {shlex.quote(path)} 2>/dev/null || exit 9; "
              f"echo {MARK}; [ -f {GOAL_FILE} ] && cat {GOAL_FILE}; exit 0")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), capture_output=True,
                            text=True, timeout=READ_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    out = pr.stdout or ""
    if pr.returncode != 0 or MARK not in out:
        return None
    # Everything after the marker line, so a login shell's own chatter above it (a
    # motd, a version notice) never lands in the goal.
    return out.split(MARK, 1)[1].lstrip("\n").rstrip()


def write_goal(machine, path: str, text: str) -> None:
    """Write GOAL.md, or raise `GoalUnreachable`.

    THE TEXT GOES IN ON STDIN, never as an argv word -- the same rule the prompts
    follow, and for the same reason: a goal with a backtick or a `$` in it would be
    interpreted by the remote shell. Blank text REMOVES the file rather than leaving an
    empty one, so "no goal" reads the same whether it was cleared or never set.
    """
    text = (text or "").strip()
    if not text:
        script = (f"cd {shlex.quote(path)} 2>/dev/null || exit 9; "
                  f"rm -f {GOAL_FILE}")
        stdin = ""
    else:
        script = (f"cd {shlex.quote(path)} 2>/dev/null || exit 9; "
                  f"mkdir -p .party && cat > {GOAL_FILE}")
        stdin = text.rstrip() + "\n"
    try:
        pr = subprocess.run(_ssh_argv(machine, script), input=stdin,
                            capture_output=True, text=True, timeout=WRITE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise GoalUnreachable("timed out writing %s on %s"
                              % (GOAL_FILE, machine["name"]))
    if pr.returncode == 9:
        raise GoalUnreachable("no folder %s on %s" % (path, machine["name"]))
    if pr.returncode != 0:
        raise GoalUnreachable(((pr.stderr or pr.stdout or "").strip()
                               or "exit %d" % pr.returncode))


def sync(conn, project, machine, path: str | None = None) -> tuple[str, bool, bool]:
    """Bring the column into line with the file.

    Answers `(goal, the file was there, the folder was readable)`. Three values because
    every caller needs a different pair of them: the prompt says something different
    when it has just seeded the file, and the phone says something different when the
    machine is asleep.

    The FILE WINS whenever there is one. The only write in the other direction is the
    seed: a project with a goal in its row and no GOAL.md on disk gets the file written
    from the row, once, which is how a goal that predates all of this reaches the folder
    where the agent can edit it.

    An unreachable machine changes NOTHING and hands back the cached column -- a run
    cannot be standing in a folder the server cannot read, so in practice this is the
    phone asking about a machine that is asleep.
    """
    cached = (project["goal"] or "").strip()
    # WHERE THE RUN IS STANDING, which is the project's folder unless a loop overrode it
    # with a worktree. A worktree is the same repo, so its GOAL.md is the same file; the
    # run that edits the copy in front of it is the one whose edit must come back.
    path = path or project["path"]
    on_disk = read_goal(machine, path)
    if on_disk is None:
        return cached, False, False
    if not on_disk:
        # No file. Seed it from whatever the row is carrying; a row with nothing to say
        # leaves the folder alone rather than dropping an empty GOAL.md into it.
        if cached:
            try:
                write_goal(machine, path, cached)
            except GoalUnreachable:
                pass
        return cached, False, True
    if on_disk != cached:
        conn.execute("UPDATE projects SET goal = ? WHERE id = ?",
                     (on_disk, project["id"]))
        conn.commit()
    return on_disk, True, True


def prompt_block(goal: str, exists: bool, loaded: bool = False) -> str:
    """The goal, and the standing permission to rewrite it, for the run's header.

    The paragraph is the point. A run told only `Goal: ...` treats it as a fact about
    the world; a run told where the goal LIVES treats it as a file it is allowed to fix,
    which is the whole ask. It is repeated every run because every run is a fresh
    session -- there is nowhere else it could have learned this.
    """
    lines = []
    if goal:
        # `loaded`: CLAUDE.md imports the file, so the harness has already put it in
        # the session (projfiles.claude_imports). The permission below is still said.
        if loaded:
            lines.append("Goal: %s in this folder, already loaded into this session "
                         "through CLAUDE.md." % GOAL_FILE)
        else:
            lines.append("Goal (%s in this folder):" % GOAL_FILE)
            lines.append(goal)
        lines.append("")
        lines.append(
            "%s IS YOURS TO EDIT. If what this project is for has actually changed -- a "
            "direction settled, scope cut, the thing shipped -- rewrite it in this run "
            "rather than working to a goal you know is stale. Keep it under %d lines "
            "and keep it a GOAL: what this project is for and what done looks like. It "
            "is not a log, PLAN.md and NOTES.md are for that, and it is read at the top "
            "of every run on this project and shown on the phone."
            % (GOAL_FILE, GOAL_MAX_LINES))
    else:
        lines.append(
            "Goal: none set -- there is no %s in this folder. If you work out what this "
            "project is for, write it there: under %d lines, what the project is for and "
            "what done looks like. It is read at the top of every run and shown on the "
            "phone, so it is the one place worth saying it once."
            % (GOAL_FILE, GOAL_MAX_LINES))
    if goal and not exists:
        # The row had a goal and the folder did not; `sync` has just written it. Say so,
        # because a file appearing in `git status` that nobody in this session created
        # is otherwise read as somebody else's uncommitted work.
        lines.append("")
        lines.append("(%s was just written from the goal the phone was holding, so it "
                     "is new and uncommitted. Commit it.)" % GOAL_FILE)
    return "\n".join(lines)
