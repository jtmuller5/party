"""`party-server`: load the config and serve the API.

    party-server                       serve
    party-server --print-token         print the API token
    party-server publish APK --version V [--build N] [--notes TEXT]   publish an app build
"""
from __future__ import annotations

import argparse
import logging
import re
import sys

from . import __version__, config as configmod


class _RedactToken(logging.Filter):
    """The APK download may carry `?token=`: keep it out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(re.sub(r"token=[^&\s]+", "token=***", a) if isinstance(a, str) else a
                                for a in record.args)
        return True


def main() -> None:
    if sys.argv[1:2] == ["publish"]:
        from .publish import main as publish
        sys.exit(publish(sys.argv[2:]))
    p = argparse.ArgumentParser(prog="party-server", description="Run the Party server.")
    p.add_argument("--host", help="bind address (PARTY_HOST, default 127.0.0.1)")
    p.add_argument("--port", type=int, help="port (PARTY_PORT, default 8140)")
    p.add_argument("--print-token", action="store_true", help="print the API token and exit")
    p.add_argument("--version", action="version", version=__version__)
    args = p.parse_args()

    cfg = configmod.load()
    if args.print_token:
        print(cfg.token)
        return
    if args.host:
        cfg.host = args.host
    if args.port:
        cfg.port = args.port
    import uvicorn

    from .app import create_app
    mode = ("--dangerously-skip-permissions" if cfg.skip_permissions
            else f"--permission-mode {cfg.permission_mode}")
    print(f"party-server {__version__} '{cfg.name}' on http://{cfg.host}:{cfg.port}"
          f" (db {cfg.db}; chats run claude with {mode};"
          " party-server --print-token shows the token)", file=sys.stderr)
    logging.getLogger("uvicorn.access").addFilter(_RedactToken())
    # A phone holds GET /notifications/stream open for as long as it is there: without a limit
    # a stop waits for it until systemd kills the server (90 s, 2026-12-27).
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
