"""The FastAPI app. `create_app(config)` builds one; `party-server` (main.py) serves it."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__, agents, branch, competition_board, competition_control, competition_models, competition_traces, competition_feedback, competition_human, competition_bracket, competition_draft, competitions, loops, chats, drops, fsapi, handoff, icons, models, new_app, parties, projects, releases, reports, requests_files, roots, todos, uploads, xp
from .auth import require_token
from .config import Config
from .slim import Slim
from .state import Party


def create_app(config: Config) -> FastAPI:
    app_state = Party(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with app_state.conn() as conn:
            agents.expire_secrets(app_state, conn)  # none survive a restart
        with app_state.conn() as conn:
            uploads.prune(app_state, conn)
        app_state.runner.start()
        app_state.parties.start(tick=bool(config.scan_interval))
        loops.start(app_state)
        app_state.scanner.start()
        app_state.requests.start()
        todo_watcher = todos.Watcher(app_state)
        todo_watcher.start()
        # Competitions that finished their setup start on their own (off with scan_interval 0, as in tests).
        autostart = competition_control.AutoStarter(app_state, every=competition_control.AUTO_START_EVERY if config.scan_interval else 0)
        autostart.start()
        xp.backfill_in_background(app_state)
        yield
        autostart.shutdown()
        todo_watcher.shutdown()
        app_state.requests.shutdown()
        app_state.scanner.shutdown()
        app_state.parties.shutdown()   # first: a turn killed below is not a turn that failed
        app_state.runner.shutdown()

    app = FastAPI(title="Party", version=__version__, lifespan=lifespan,
                  dependencies=[Depends(require_token)])
    app.add_middleware(Slim)
    app.state.party = app_state
    app.state.config = config

    @app.exception_handler(RequestValidationError)
    async def flat_validation_error(request: Request, exc: RequestValidationError):
        """Errors are always {"detail": "<one string>"}, as the API promises."""
        parts = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e.get("loc", ()) if x != "body")
            parts.append(f"{loc}: {e.get('msg', 'invalid')}" if loc else e.get("msg", "invalid"))
        return JSONResponse({"detail": "; ".join(parts) or "invalid request"}, status_code=422)

    @app.get("/health")
    def health():
        return {"ok": True, "version": __version__, "name": config.name}

    app.include_router(fsapi.router)     # before projects: /projects/suggestions
    app.include_router(roots.router)
    app.include_router(projects.router)
    app.include_router(chats.router)
    app.include_router(branch.router)
    app.include_router(agents.router)
    app.include_router(releases.router)
    app.include_router(requests_files.router)
    app.include_router(drops.router)
    app.include_router(models.router)
    app.include_router(icons.router)
    app.include_router(new_app.router)
    app.include_router(parties.router)
    app.include_router(parties.roster_router)
    app.include_router(parties.groups_router)
    app.include_router(parties.memory_router)
    app.include_router(parties.learn_router)
    app.include_router(parties.pictures_router)
    app.include_router(parties.questions_router)
    app.include_router(uploads.router)
    app.include_router(reports.router)
    app.include_router(handoff.router)
    app.include_router(todos.router)
    app.include_router(competition_models.router)   # before /competitions/{...} routes
    app.include_router(competition_human.router)    # before /rounds/{n}/{label}
    app.include_router(competition_bracket.router)
    app.include_router(competition_draft.router)    # before /competitions/{slug}
    app.include_router(competitions.router)
    app.include_router(competition_feedback.router)
    app.include_router(competition_board.router)
    app.include_router(competition_traces.router)
    app.include_router(competition_control.router)
    for r in loops.routers:   # after Party's own: /todos is Party's where both have it
        app.include_router(r)
    return app
