"""party-ask: ask your user something through the Party app, and wait for the answer.

    party-ask ask q.json                         # prints: request <id> and its file
    party-ask ask --question "Which bucket?" --choice prod --choice staging
    party-ask ask --question "Paste the OAuth client ID" --help-text "Console > Clients" \\
                  --link https://console.example.com/clients --wait 3600
    party-ask wait <id> --timeout 1800
    party-ask revise <id> q.json                 # replace the questions; reopens it
    party-ask show <id>
    party-ask list [--all]                       # open requests in this project
    party-ask close <id> --answers '{"q1": "prod"}'   # they answered in the chat instead
    party-ask secret "Admin password" pw.txt --note "save it in your password manager"
    party-ask title "Fix the login redirect"     # how this session is named in the app
    party-ask links https://github.com/o/r/pull/9 --label "PR #9"
    party-ask drop "OpenAI API key" --dest ~/.config/foo/key --hint "starts with sk-" --wait
    party-ask drop "App Store key" --dest ~/keys/AuthKey.p8 --file --note "Users > Keys"
    party-ask wait-drop <id> --timeout 3600

A REQUEST IS A FILE in the project: `<project>/.party/requests/<id>.json`. The project is
`--project`, else the git toplevel of the current folder, else the current folder. The
Party server watches that folder and shows the request on the project's page; `ask`,
`wait`, `revise`, `show` and `list` work with the server down.

A question file is JSON: {"title", "intro"?, "questions": [{"id", "label", "type"?,
"options"?, "placeholder"?, "default"?, "optional"?, "help"?, "link"?}]}. `type` is text
(the default), long, choice, multi, yes_no or number; choice and multi need `options`. A
plain string is a text question with only a label. `-` reads stdin.

`wait` exits 0 when answered and prints {"answers": {id: value}, "note"?} as JSON (an
optional question left blank is null); 3 when dismissed; 2 when the time ran out (wait
again).

NEVER PUT A SECRET IN A REQUEST: it is a file on disk. To SHOW your user a secret, use
`secret` (needs the server): the value is read from a file or stdin, never argv, held in
the server's memory only, and dropped when the card is closed or after --ttl seconds.

A DROP GETS A SECRET OR A FILE FROM YOUR USER onto this machine (needs the server, on this
machine): `drop` asks, the drop shows as a todo on this project (or the default project,
when this folder is in none), the user pastes the text (or picks a file with --file) in
the app, and the server writes it to --dest with mode 600. An existing file is refused unless
--overwrite (the old one is kept as <dest>.bak). The drop expires after --ttl seconds
(default 24 h). `wait-drop` (or `drop --wait`) exits 0 when it is written and prints only
the path and the size, 3 when the user dismissed it, 2 when the time ran out (wait again),
4 when it is gone (expired: ask again).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import client
from . import requests as rq
from .client import ServerError, die

POLL = float(os.environ.get("PARTY_POLL_SECONDS", "2"))


def _read(path: str) -> str:
    return sys.stdin.read() if path == "-" else open(os.path.expanduser(path)).read()


def wait(project, rid: str, timeout: float) -> int:
    deadline = time.time() + timeout
    while True:
        r = rq.read(project, rid)
        if r.get("status") == "answered":
            reply = {"answers": r.get("answers") or {}}
            if r.get("note"):
                reply["note"] = r["note"]
            print(json.dumps(reply, indent=1))
            return 0
        if r.get("status") == "dismissed":
            print("dismissed: the request was closed without an answer")
            return 3
        left = deadline - time.time()
        if left <= 0:
            print(f"still waiting after {int(timeout)}s (request {rid}): wait again")
            return 2
        time.sleep(min(POLL, left))


def wait_drop(drop_id: str, timeout: float) -> int:
    deadline = time.time() + timeout
    while True:
        try:
            d = client.call("GET", f"/drops/{drop_id}")
        except ServerError as e:
            if e.status == 404:
                print(f"drop {drop_id} is gone (the Party server restarted?): ask again")
                return 4
            if e.status:
                raise
            d = None   # the server is down for a moment: keep waiting
        status = (d or {}).get("status")
        if status == "delivered":
            print(f"delivered: {d['dest']} ({d.get('size') or 0} bytes)")
            return 0
        if status == "dismissed":
            print("dismissed: your user closed the drop without filling it")
            return 3
        if status == "expired":
            print(f"drop {drop_id} expired before it was filled: ask again")
            return 4
        left = deadline - time.time()
        if left <= 0:
            print(f"still waiting after {int(timeout)}s (drop {drop_id}): wait-drop again")
            return 2
        time.sleep(min(POLL, left))


def spec_from_file(text: str) -> tuple[str, dict]:
    try:
        spec = json.loads(text)
    except ValueError as e:
        die(f"the question file is not JSON: {e}")
    if isinstance(spec, list):
        spec = {"questions": spec}
    if not isinstance(spec, dict):
        die("the question file must be an object or a list of questions")
    return str(spec.pop("title", "") or ""), spec


def spec_from_flags(args) -> tuple[str, dict]:
    if not args.question:
        die("give a question file, or --question")
    q: dict = {"id": args.id or "answer", "label": args.question}
    if args.choice:
        q["type"], q["options"] = ("multi" if args.multi else "choice"), args.choice
    elif args.type:
        q["type"] = args.type
    for key in ("placeholder", "link", "default"):
        if getattr(args, key):
            q[key] = getattr(args, key)
    if args.help_text:
        q["help"] = args.help_text
    if args.optional:
        q["optional"] = True
    body: dict = {"questions": [q]}
    if args.intro:
        body["intro"] = args.intro
    return "", body


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="party-ask", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def with_project(sp):
        sp.add_argument("--project", default="", help="the project folder (default: git toplevel)")
        return sp

    a = with_project(sub.add_parser("ask", help="write a request of questions"))
    a.add_argument("file", nargs="?")
    a.add_argument("--title", default="")
    a.add_argument("--intro", default="")
    a.add_argument("--question", default="", help="one question, instead of a file")
    a.add_argument("--id", default="", help="its id in the answers (default: answer)")
    a.add_argument("--type", choices=("text", "long", "yes_no", "number"))
    a.add_argument("--choice", action="append", default=[], help="an option; repeat it")
    a.add_argument("--multi", action="store_true", help="with --choice: pick any number")
    a.add_argument("--placeholder", default="")
    a.add_argument("--help-text", default="")
    a.add_argument("--link", default="")
    a.add_argument("--default", default="")
    a.add_argument("--optional", action="store_true")
    a.add_argument("--wait", type=int, default=0, metavar="SECONDS")
    w = with_project(sub.add_parser("wait", help="wait for an answer"))
    w.add_argument("id")
    w.add_argument("--timeout", type=int, default=1800)
    r = with_project(sub.add_parser("revise", help="replace a request's questions; reopens it"))
    r.add_argument("id")
    r.add_argument("file")
    r.add_argument("--title", default="")
    c = with_project(sub.add_parser("close", help="the user answered in the chat: mark it answered"))
    c.add_argument("id")
    c.add_argument("--answers", default="", metavar="JSON", help='what they said: {"question id": value}')
    c.add_argument("--note", default="Answered in the chat")
    s = with_project(sub.add_parser("show", help="print a request"))
    s.add_argument("id")
    lst = with_project(sub.add_parser("list", help="open requests in this project"))
    lst.add_argument("--all", action="store_true", help="answered and dismissed too")
    x = sub.add_parser("secret", help="show your user a secret (needs the server)")
    x.add_argument("title")
    x.add_argument("file", help="a file holding the value, or - for stdin")
    x.add_argument("--note", default="")
    x.add_argument("--name", default="Value")
    x.add_argument("--ttl", type=int, default=3600, metavar="SECONDS")
    dr = sub.add_parser("drop", help="get a secret or a file from your user onto this machine")
    dr.add_argument("label", help="what it is, as your user reads it")
    dr.add_argument("--dest", required=True, help="where to write it (a path on this machine)")
    dr.add_argument("--file", action="store_true", help="a file, byte for byte (default: pasted text)")
    dr.add_argument("--hint", default="", help="the expected format: JSON, starts with sk-")
    dr.add_argument("--note", default="", help="where to find it, why you need it")
    dr.add_argument("--overwrite", action="store_true", help="replace an existing file (keeps .bak)")
    dr.add_argument("--ttl", type=int, default=86400, metavar="SECONDS")
    dr.add_argument("--wait", type=int, nargs="?", const=3600, default=0, metavar="SECONDS",
                    help="wait for it (default 3600 s)")
    wd = sub.add_parser("wait-drop", help="wait for a drop to be filled")
    wd.add_argument("id")
    wd.add_argument("--timeout", type=int, default=3600)
    t = sub.add_parser("title", help="name this session in the app")
    t.add_argument("title")
    k = sub.add_parser("links", help="pin links to this session")
    k.add_argument("urls", nargs="+")
    k.add_argument("--label", default="")
    return p


def run(argv=None) -> int:
    args = parser().parse_args(argv)
    session = client.current_session()
    where = {"machine": client.machine(), "cwd": os.getcwd()}
    project = rq.project_dir(args.project) if hasattr(args, "project") else None
    if args.cmd == "ask":
        title, body = spec_from_file(_read(args.file)) if args.file else spec_from_flags(args)
        title = args.title or title or (args.question if not args.file else "") or "A question"
        by = client.session_file(session).get("name", "") if session else ""
        req, path = rq.create(project, title, body.get("questions"), intro=str(body.get("intro") or ""),
                              session_id=session, by=by or project.name)
        print(f"request {req['id']}: {path}")
        if args.wait:
            return wait(project, req["id"], args.wait)
    elif args.cmd == "wait":
        return wait(project, args.id, args.timeout)
    elif args.cmd == "revise":
        title, body = spec_from_file(_read(args.file))
        rq.revise(project, args.id, body.get("questions"), title=args.title or title or None,
                  intro=body.get("intro"))
        print(f"request {args.id}: reopened")
    elif args.cmd == "close":
        try:
            answers = json.loads(args.answers) if args.answers else {}
        except ValueError as e:
            die(f"--answers is not JSON: {e}")
        if not isinstance(answers, dict):
            die("--answers must be a JSON object")
        rq.close(project, args.id, answers, args.note)
        print(f"request {args.id}: answered")
    elif args.cmd == "show":
        print(json.dumps(rq.read(project, args.id), indent=1))
    elif args.cmd == "list":
        reqs = rq.list_requests(project, include_closed=args.all)
        if not reqs:
            print(f"no {'' if args.all else 'open '}requests in {project}")
        for r in reqs:
            later = r.get("deferred_until") if r.get("status") == "open" else None
            on = time.strftime(" (the user put it off until %Y-%m-%d)", time.localtime(later)) if (
                isinstance(later, (int, float)) and later > time.time()) else ""
            print(f"{r.get('id')}  {r.get('status', '?'):<9} {r.get('title', '')}{on}")
    elif args.cmd == "secret":
        raw = _read(args.file)
        try:
            spec = json.loads(raw)
        except ValueError:
            spec = None
        if isinstance(spec, dict) and spec and all(isinstance(v, str) for v in spec.values()):
            values = spec
        else:
            values = {args.name: raw.strip()}
        c = client.call("POST", "/cards", {
            "session_id": session, "kind": "secret", "title": args.title, "ttl": args.ttl,
            "body": {"values": values, "note": args.note}, **where})
        # Never echo the value: only what the user will see around it.
        print(f"card {c['id']}: secret ({', '.join(c['body']['names'])}) on the project's page"
              f" in Party, held for {max(1, args.ttl // 60)} min")
    elif args.cmd == "drop":
        d = client.call("POST", "/drops", {
            "label": args.label, "kind": "file" if args.file else "text",
            "dest": os.path.abspath(os.path.expanduser(args.dest)), "hint": args.hint,
            "note": args.note, "overwrite": args.overwrite, "ttl": args.ttl,
            "session_id": session, "cwd": where["cwd"]})
        print(f"drop {d['id']}: a todo on its project in Party (and in For you), for {d['dest']}")
        if args.wait:
            return wait_drop(d["id"], args.wait)
    elif args.cmd == "wait-drop":
        return wait_drop(args.id, args.timeout)
    elif args.cmd in ("title", "links"):
        if not session:
            die("no Claude Code session found: run this from a Claude Code session")
        patch = ({"title": args.title} if args.cmd == "title" else
                 {"links": [{"url": u, "label": args.label} for u in args.urls]})
        a = client.call("PATCH", f"/agents/{session}", {**patch, **where})
        print(f"{a['title']}: {len(a['links'])} links")
    return 0


def main() -> None:
    try:
        sys.exit(run())
    except ServerError as e:
        die(str(e))
    except rq.RequestError as e:
        die(str(e))
    except OSError as e:
        die(str(e))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
