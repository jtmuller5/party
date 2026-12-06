#!/usr/bin/env python3
"""Leave the user a todo on this project, or work through the ones they left you.

A todo is a file in the project's own folder, `.party/todos/<id>.json`; Party reads them
from there and shows each project's open ones on that project, so filing one here is all
it takes for the user to see it. Todos are temporary and few: closing one deletes its file.
The project is the nearest folder up from here with a `.party/` in it, else the git
repo's top (or --path).

  todo.py list                          open todos: for the user, and the user's for the agent
  todo.py add "Rotate the Stripe key"   a task for the user   [--detail ..] [--why ..]
  todo.py ask "Ship 1.3.2 to production?" --option Yes --option "Not yet" [--recommend Yes]
                                        a decision for the user (2-4 options, each <= 60 chars)
  todo.py amend ID [--text ..] [--detail ..] [--why ..]   new information about one already filed
  todo.py done ID [--note "what you did, with the commit"]   close one (deletes it)

The ask is one line, at most 120 characters, a question or an imperative: The user reads it on
his phone. Before adding, the project's open todos are checked and a near-copy is refused
(amend that one instead); --new files it anyway.
"""
import argparse
import difflib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

TEXT_MAX = 120
OPTIONS_MAX = 4


def project_root(path):
    """The nearest folder up from `path` holding `.party/`, else the git top, else `path`."""
    here = Path(path).resolve()
    for d in (here, *here.parents):
        if (d / ".party").is_dir():
            return d
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here,
                             capture_output=True, text=True, check=True).stdout.strip()
        return Path(top)
    except (OSError, subprocess.CalledProcessError):
        return here


def folder(root):
    return root / ".party" / "todos"


def read_all(root):
    out = []
    d = folder(root)
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        if p.name.startswith("."):
            continue
        try:
            t = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(t, dict) and str(t.get("text") or "").strip():
            t["id"] = p.stem
            out.append(t)
    return out


def write(root, tid, t):
    d = folder(root)
    d.mkdir(parents=True, exist_ok=True)
    if not (d / ".gitignore").exists():   # temporary: never in the repo's history
        (d / ".gitignore").write_text("*\n")
    body = {k: v for k, v in t.items() if k != "id"}
    tmp = d / (".%s.%d.tmp" % (tid, os.getpid()))
    tmp.write_text(json.dumps(body, indent=2) + "\n")
    os.replace(tmp, d / (tid + ".json"))


def find(root, tid):
    p = folder(root) / (tid + ".json")
    if not p.is_file():
        sys.exit(f"No todo {tid} in {folder(root)}. `list` shows the open ones.")
    t = json.loads(p.read_text())
    t["id"] = tid
    return t, p


def show(t):
    tag = "decision" if t.get("kind") == "decision" else "task"
    by = "by the user" if t.get("added_by") == "joe" else "by an agent"
    line = f"  [{t['id']}] ({tag}, {by}) {t['text']}"
    if t.get("options"):
        line += "  options: " + " / ".join(t["options"])
    return line


def similar(a, b):
    """The same ask, reworded or cut short: close spelling, or most of the shorter one's
    words in the other."""
    a, b = a.lower().strip(), b.lower().strip()
    if a == b or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75:
        return True
    wa = {w.strip(".,:;?!()'\"") for w in a.split()} - {""}
    wb = {w.strip(".,:;?!()'\"") for w in b.split()} - {""}
    small = min(len(wa), len(wb))
    return small >= 3 and len(wa & wb) / small >= 0.7


def check_text(text):
    text = text.strip()
    if not text:
        sys.exit("A todo needs text.")
    if len(text) > TEXT_MAX:
        sys.exit(f"The ask is {len(text)} characters; it must fit in {TEXT_MAX} as a question "
                 "or an imperative. Put the reasoning in --detail and the one number that "
                 "matters in --why.")
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--path", default=os.getcwd(), help="a folder in the project (default: here)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("add", "ask"):
        s = sub.add_parser(name)
        s.add_argument("text")
        s.add_argument("--detail")
        s.add_argument("--why")
        s.add_argument("--new", action="store_true", help="file it even if it looks like an open one")
        if name == "ask":
            s.add_argument("--option", action="append", required=True)
            s.add_argument("--recommend")
    s = sub.add_parser("amend")
    s.add_argument("id")
    s.add_argument("--text")
    s.add_argument("--detail")
    s.add_argument("--why")
    s = sub.add_parser("done")
    s.add_argument("id")
    s.add_argument("--note", help="what you did, with the commit (say it in your reply too)")
    a = ap.parse_args()
    root = project_root(a.path)

    if a.cmd == "done":
        t, p = find(root, a.id)
        p.unlink()
        print(f"Closed: {t.get('text', a.id)}" + (f" ({a.note})" if a.note else ""))
        return
    if a.cmd == "amend":
        t, _ = find(root, a.id)
        changed = False
        if a.text:
            t["text"], changed = check_text(a.text), True
        for k in ("detail", "why"):
            if getattr(a, k):
                t[k], changed = getattr(a, k), True
        if not changed:
            sys.exit("Nothing to change: give --text, --detail or --why.")
        write(root, a.id, t)
        print(f"Amended: {t['text']}")
        return

    todos = [t for t in read_all(root) if not t.get("done")]
    if a.cmd == "list":
        joe = [t for t in todos if t.get("assignee", "joe") == "joe"]
        agent = [t for t in todos if t.get("assignee") == "agent"]
        print(f"{root.name}: {len(joe)} waiting on the user, {len(agent)} the user left for the agent")
        if agent:
            print("For the agent (do these; close each with `done ID --note`):")
            print("\n".join(show(t) for t in agent))
        if joe:
            print("Waiting on the user (do not file these again; `amend` one with new information):")
            print("\n".join(show(t) for t in joe))
        return

    text = check_text(a.text)
    if not a.new:
        dup = [t for t in todos if t.get("assignee", "joe") == "joe" and similar(t["text"], text)]
        if dup:
            sys.exit("Already waiting on the user; amend it instead of filing it again "
                     "(or pass --new if it really is a different ask):\n" + "\n".join(show(t) for t in dup))
    t = {"text": text, "kind": "task" if a.cmd == "add" else "decision", "assignee": "joe",
         "added_by": "agent", "created_at": time.time(), "done": False}
    for k in ("detail", "why"):
        if getattr(a, k):
            t[k] = getattr(a, k).strip()
    if a.cmd == "ask":
        opts = [o.strip() for o in a.option if o.strip()]
        if not 2 <= len(opts) <= OPTIONS_MAX or any(len(o) > 60 for o in opts):
            sys.exit(f"A decision needs 2-{OPTIONS_MAX} options, each 60 characters or under.")
        if a.recommend and a.recommend not in opts:
            sys.exit("--recommend must be one of the options.")
        t["options"], t["recommend"] = opts, a.recommend or ""
    if len(t.get("why", "")) > 300:
        sys.exit("--why must fit in 300 characters.")
    if os.environ.get("PARTY_CHAT_ID"):
        t["chat_id"] = os.environ["PARTY_CHAT_ID"]
    tid = uuid.uuid4().hex[:12]
    write(root, tid, t)
    print(f"Filed [{tid}] in {folder(root)}/{tid}.json")
    print("The user sees it on the project in Party. Carry on with what you can do.")


if __name__ == "__main__":
    main()
