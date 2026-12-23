"""Bearer-token auth. Every path but `/health` and the Mac app's updates needs
`Authorization: Bearer <token>`.

The APK download (`GET /releases/android/{build}.apk`) also takes `?token=`, since
Android's DownloadManager and install intents cannot always set a header. Only there.

A loop's webhook, `POST /hooks/<its secret token>`, is open too (`HOOK_OPEN`).

The Mac app's update feed and its disk images are open (`MAC_OPEN`): Sparkle,
which installs them, sends no token. They hold the app and nothing of yours, and every
build is signed with the update key, which Sparkle checks before installing.
"""
from __future__ import annotations

import hmac
import re

from fastapi import HTTPException, Request

OPEN_PATHS = {"/health"}
QUERY_TOKEN_PATH = re.compile(r"^/releases/android/\d+\.apk$")
MAC_OPEN = re.compile(r"^/releases/mac/(appcast\.xml|Party-\d+\.dmg)$")
# A loop's webhook (loops/loop_hooks.py): the secret is the token in its own path.
HOOK_OPEN = re.compile(r"^/hooks/[A-Za-z0-9_-]{16,}$")
# A competition's traces zip (competition_traces.py): a one-time link, its token in the path,
# for a browser that cannot send the bearer token. It lives 30 minutes.
DOWNLOAD_OPEN = re.compile(r"^/downloads/[A-Za-z0-9_-]{24,}\.zip$")
# A human-judged entry's live page (competition_human.py): a signed, time-limited token in the
# path, served under a Content-Security-Policy that stops the page reaching this API.
PREVIEW_OPEN = re.compile(r"^/previews/[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}/")
# A screenshot report from an app (reports.py): it carries the reports token, not the owner's,
# which an app built for a phone should never hold. The route checks that token itself.
REPORTS_OPEN = "/reports"
# A tool call by an agent of a party (parties/routes.py): it carries that agent's own key,
# which opens its party's forum and nothing else. The route checks it.
PARTY_AGENT_OPEN = re.compile(r"^/party-agent/[a-z_]{1,40}$")


def _same(given: str, token: str) -> bool:
    return bool(given) and hmac.compare_digest(given.strip().encode(), token.encode())


def _local_addresses(bound: str) -> set:
    """This machine's own addresses: loopback and the one the server listens on."""
    return {"127.0.0.1", "::1", bound}


def require_token(request: Request) -> None:
    if request.url.path in OPEN_PATHS:
        return
    if request.method in ("GET", "HEAD") and MAC_OPEN.match(request.url.path):
        return
    if request.method == "POST" and HOOK_OPEN.match(request.url.path):
        return
    if request.method in ("GET", "HEAD") and DOWNLOAD_OPEN.match(request.url.path):
        return
    if request.method in ("GET", "HEAD") and PREVIEW_OPEN.match(request.url.path):
        return
    if request.method == "POST" and request.url.path == REPORTS_OPEN:
        return
    if request.method == "POST" and PARTY_AGENT_OPEN.match(request.url.path):
        return
    cfg = request.app.state.config
    if cfg.trust_local and request.client and request.client.host in _local_addresses(cfg.host):
        return
    token = cfg.token
    header = request.headers.get("authorization", "")
    scheme, _, given = header.partition(" ")
    if scheme.lower() == "bearer" and _same(given, token):
        return
    if (request.method in ("GET", "HEAD") and QUERY_TOKEN_PATH.match(request.url.path)
            and _same(request.query_params.get("token", ""), token)):
        return
    raise HTTPException(401, "missing or wrong token: send Authorization: Bearer <token>",
                        headers={"WWW-Authenticate": "Bearer"})
