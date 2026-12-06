"""Loops: a project's recurring, unattended agent runs (docs/loops.md).

Moved in from Loopland on 2026-12-06 as a whole engine: the scheduler and the prompt it
builds (loops.py), review runs, bursts, starters, persistent sessions, each loop's own
folder, check scripts, hooks, the inbox and its mail, notifications, todos, ideas, the
prompt library, loop databases, the builder chat and cron jobs. `host.py` is Party's side
of it; every other module is the engine.

`setup` wires the engine to a Party server, `init_schema` makes its tables, `routers` is
its API, and `start` runs its clocks: the scheduler, the mail poller, the check-script
clock and the file syncer. They start only with `loops = true` in the config, because two
servers running the same loops would run every loop twice.
"""
from __future__ import annotations

import os
from contextlib import closing
from typing import TYPE_CHECKING

from . import (chat_loops, collectors, cron_compose, cronjobs, host, ideas, inbox, listen,
               loaders, loop_actions, loop_builder, loop_checks, loop_dbs, loop_files,
               loop_folder, loop_hooks, loop_notify, loop_timeline, loopdir, loops,
               mail_codes, projfiles, prompts, todos)

if TYPE_CHECKING:
    from ..state import Party

routers = [inbox.router, loops.router, loop_notify.router, loop_hooks.router,
           chat_loops.router, prompts.router, todos.router, ideas.router,
           collectors.router, mail_codes.router, projfiles.router, cronjobs.router,
           cron_compose.router, loop_builder.router, loop_files.router, loop_folder.router,
           loaders.router, loop_actions.router, loop_checks.router, loop_dbs.router,
           loop_timeline.router]

_STARTED = False


def init_schema(conn) -> None:
    for mod in (inbox, prompts, loops, todos, ideas, collectors, projfiles, cronjobs,
                cron_compose, loop_builder):
        mod.init(conn)
    conn.executescript(loop_checks.SCHEMA)
    conn.execute(loop_notify.SCHEMA)
    conn.execute(loop_notify.THREADS)
    conn.execute("CREATE INDEX IF NOT EXISTS chats_loop ON chats(loop_id)")
    conn.commit()


def setup(app: "Party") -> None:
    host.APP = app
    db, q, make = host.db, host.queue_message, host.create_chat
    url = host.api_url()
    for mod in (loops, loopdir, loop_builder, loop_dbs, loop_actions):
        mod.API = url
    collectors.GUS_URL = url
    loop_hooks.BASE = url
    if app.config.gateway and not os.environ.get("GUS_NOTIFY_LLM_URL"):
        # A notification's write-up goes through the gateway, counted as Party's.
        loop_notify.MODEL_URL = app.config.gateway + "/app/party/role:fast/v1/chat/completions"
    inbox.configure(db=db, queue_message=q, create_chat=make)
    inbox.on_arrival = listen.wake
    loops.configure(db=db, queue_message=q, create_chat=make, machine=host.machine,
                    run_claude=host.run_claude, get_setting=host.get_setting,
                    run_timeout=int(app.config.turn_timeout), model_up=host.model_up)
    for mod in (prompts, todos, ideas, collectors, loop_notify, loop_hooks, cronjobs):
        mod.configure(db=db)
    mail_codes.configure(db)
    projfiles.configure(db=db, machine=host.machine)
    cron_compose.configure(db=db, create_chat=lambda project_id, title: make(
        project_id=project_id, title=title, source="cron"), queue_message=q,
        home_project_id=lambda conn: None)
    loop_builder.configure(db=db, create_chat=lambda project_id, machine_id, workdir, title: make(
        project_id=project_id, workdir=workdir, title=title, source="builder"),
        queue_message=q)
    loop_actions.configure(db=db, create_chat=lambda project_id, machine_id, workdir, title, model: make(
        project_id=project_id, workdir=workdir, title=title, model=model, source="action"),
        queue_message=q)
    loop_checks.configure(db=db, start=False)
    with closing(db()) as conn:
        inbox.seed_accounts(conn, app.config.mailboxes)


def start(app: "Party") -> None:
    """The clocks. Only on the one server that owns the loops (`loops = true`)."""
    global _STARTED
    if _STARTED or not app.config.loops:
        return
    _STARTED = True
    inbox.start_poller()
    loops.start_scheduler()
    projfiles.start_syncer()
    loop_checks.start_clock()
