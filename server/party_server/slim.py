"""Smaller answers for a phone on a slow line. A JSON answer to a GET goes out gzipped, with an
ETag; asked again with it (`If-None-Match`) while nothing changed, the answer is an empty 304.
The app reads the same pages every few seconds, and a party's is 300 KB (2026-12-27).

Files, pictures and streams pass through untouched."""
from __future__ import annotations

import gzip
import hashlib

import anyio.to_thread
from starlette.datastructures import Headers, MutableHeaders

SMALL = 1000            # not worth packing under this
IN_THREAD = 64 * 1024   # over this, packed beside the event loop


def _pack(body: bytes) -> bytes:
    return gzip.compress(body, 5, mtime=0)


class Slim:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET":
            return await self.app(scope, receive, send)
        asked = Headers(scope=scope)
        start = None    # the answer's head, held back until its body is known
        body = b""

        async def slim(message):
            nonlocal start, body
            if message["type"] == "http.response.start":
                h = Headers(raw=message["headers"])
                # A length means the whole body is known: not a stream.
                if (message["status"] == 200 and h.get("content-type", "").startswith("application/json")
                        and "content-length" in h and "content-encoding" not in h):
                    start = message
                    return
            elif message["type"] == "http.response.body" and start is not None:
                body += message.get("body", b"")
                if message.get("more_body"):
                    return
                head, start = start, None
                h = MutableHeaders(raw=list(head["headers"]))
                tag = 'W/"%s"' % hashlib.blake2b(body, digest_size=12).hexdigest()
                h["etag"] = tag
                h.add_vary_header("Accept-Encoding")
                if asked.get("if-none-match") == tag:
                    del h["content-length"]
                    await send({"type": "http.response.start", "status": 304, "headers": h.raw})
                    return await send({"type": "http.response.body", "body": b""})
                if len(body) >= SMALL and "gzip" in asked.get("accept-encoding", ""):
                    body = await anyio.to_thread.run_sync(_pack, body) if len(body) > IN_THREAD else _pack(body)
                    h["content-encoding"] = "gzip"
                    h["content-length"] = str(len(body))
                await send({**head, "headers": h.raw})
                return await send({"type": "http.response.body", "body": body})
            await send(message)

        await self.app(scope, receive, slim)
