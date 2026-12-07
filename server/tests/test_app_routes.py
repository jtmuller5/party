"""Every route the app calls exists on the server (2026-12-06: the app's new Competitions tab
called GET /competitions on a server that did not have it yet, and showed "Not Found").

Reads each `call(...)` / `callText(...)` in app/src/api/*.ts: its method and its path (a
template string, `${...}` standing for one path segment, the query dropped), and finds a route
of the FastAPI app with that method whose path matches."""
import re
from pathlib import Path

API = Path(__file__).resolve().parents[2] / "app" / "src" / "api"
CALL = re.compile(r"""\bcall(?:Text)?\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\s*\(\s*(?:'(\w+)'|(\w+))\s*,\s*(`(?:[^`$]|\$\{(?:[^{}]|\{[^{}]*\}|`[^`]*`)*\}|\$)*`|'[^']*'|"[^"]*")""", re.S)


def template_path(raw: str) -> str:
    """A template string as a route path: `${...}` that is a whole segment is one segment
    (`{x}`); one glued to the end of a segment is a query suffix (`?archived=1`), dropped."""
    out, i = "", 0
    while i < len(raw):
        if raw.startswith("${", i):
            depth, j = 1, i + 2
            while j < len(raw) and depth:
                depth += {"{": 1, "}": -1}.get(raw[j], 0)
                j += 1
            out += "{x}" if out.endswith("/") else ""
            i = j
        else:
            out += raw[i]
            i += 1
    return out.split("?")[0]


def app_calls() -> list[tuple[str, str, str]]:
    out = []
    for f in sorted(API.glob("*.ts")):
        if f.name == "mock.ts":
            continue
        for m in CALL.finditer(f.read_text()):
            method = m.group(1) or "?"   # a variable (e.g. on ? 'POST' : 'DELETE'): check the path only
            raw = m.group(3)[1:-1]
            path = template_path(raw)
            if not path.startswith("/"):
                continue
            out.append((method.upper(), path, f.name))
    return out


def server_routes(app) -> list[tuple[set, re.Pattern]]:
    """Every route with its methods, from the OpenAPI schema (included routers are not all
    listed in app.routes in this FastAPI)."""
    out = []
    for path, ops in app.openapi()["paths"].items():
        rx = re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")
        out.append(({m.upper() for m in ops}, rx))
    return out


def test_every_route_the_app_calls_exists(client):
    calls = app_calls()
    assert len(calls) > 50                                  # the parser found the app's calls
    routes = server_routes(client.app)
    missing = []
    for method, path, where in calls:
        probe = path.replace("{x}", "x1")
        # A segment like `${a}${b}` or a trailing `{x}` that is a whole suffix: try it as one.
        ok = any(rx.match(probe) and (method == "?" or method in methods) for methods, rx in routes)
        if not ok:
            missing.append(f"{method} {path}  ({where})")
    assert missing == [], "the app calls routes the server does not have:\n" + "\n".join(missing)
