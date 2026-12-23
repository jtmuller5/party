"""What every router shares: the config, the database, the chat runner and the secrets."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

from fastapi import Request

from . import db
from .config import Config

if TYPE_CHECKING:
    from .agents import SecretStore
    from .chats import ChatRunner
    from .parties.engine import Engine


class Party:
    def __init__(self, config: Config):
        self.config = config
        db.init(config.db)
        from .agents import SecretStore
        from .chats import ChatRunner
        self.secrets: "SecretStore" = SecretStore()
        self.runner: "ChatRunner" = ChatRunner(self)
        from .roots import Scanner
        self.scanner = Scanner(self)
        from .requests_files import RequestStore
        self.requests = RequestStore(self)
        from .drops import DropStore
        self.drops = DropStore()   # memory only: lost on restart
        from . import loops
        loops.setup(self)
        from .parties.engine import Engine
        self.parties: "Engine" = Engine(self)
        from .drops import attach
        attach(self)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = db.connect(self.config.db)
        try:
            yield c
        finally:
            c.close()


def party(request: Request) -> Party:
    return request.app.state.party
