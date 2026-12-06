"""Item actions: things the user can start on any one item of a loop's database (2026-11-22).

The user: "Each action will be a self contained set of files and instructions and the user
will have the option to initiate the action on any item in their database. For the job
case this would be an apply action but users can build any action they want using the
tools from loopland." Modular on purpose: there is no job code here and no step engine.

AN ACTION IS A FOLDER, `.party/loops/<slug>/actions/<name>/`, committed with the loop:
  ACTION.md   front matter, then the instructions:
                ---
                label: Apply                 (the button; default: the folder name)
                database: jobs               (which database it is for; blank: any)
                description: Fill in the application and stop before Submit
                ---
                <what to do, in plain words>
  anything else: the scripts, templates and notes the action uses.

STARTING ONE opens a chat in the loop's run directory, on the loop's model, with the
instructions, the item, the action's folder and how to write results back to the item
(PATCH .../items). It is not one of the loop's runs: it does not count as a run, take
the inbox or write the journal. An action that needs the user (an approval before Submit, a
fact only he knows) stops and asks; he answers in that chat and it carries on. So a
"draft, wait for approval, submit" action needs nothing more than its instructions.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .goals import _ssh_argv
from . import loop_dbs
from . import loopdir
from . import loops

router = APIRouter()
_db = None
_create_chat = None
_queue = None

DIR = "actions"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_MARK = "__LOOPLAND_ACTION__"
API = loopdir.API


def configure(db, create_chat, queue_message):
    global _db, _create_chat, _queue
    _db, _create_chat, _queue = db, create_chat, queue_message
    with closing(_db()) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS action_runs (
                id         TEXT PRIMARY KEY,
                loop_id    TEXT NOT NULL,
                action     TEXT NOT NULL,
                label      TEXT NOT NULL DEFAULT '',
                database   TEXT NOT NULL,
                -- The item, by its key fields, as JSON (sorted keys).
                item_key   TEXT NOT NULL,
                title      TEXT NOT NULL DEFAULT '',
                chat_id    TEXT NOT NULL,
                created_at REAL NOT NULL
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS action_runs_item ON action_runs"
                     "(loop_id, database, item_key)")
        conn.commit()


def _place(loop_id: str):
    """(loop row, machine, run directory, the loop's folder relative to it)."""
    with closing(_db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        project = loops._project_of(conn, loop) if loop["project_id"] else None
        m, wd = loops.loop_where(conn, loop, project)
        slug = loopdir.slug_for(conn, loop)
    return loop, m, wd, loopdir.rel(slug)


def parse(text: str) -> tuple[dict, str]:
    """ACTION.md -> (front matter, instructions). Front matter is `key: value` lines
    between two `---` lines; a file without it is all instructions."""
    meta, body = {}, text
    m = re.match(r"\s*---\s*\n(.*?)\n---\s*\n?(.*)\Z", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            k, sep, v = line.partition(":")
            if sep and k.strip():
                meta[k.strip().lower()] = v.strip()
        body = m.group(2)
    return meta, body.strip()


def read_actions(loop_id: str) -> list[dict]:
    loop, m, wd, rel = _place(loop_id)
    d = shlex.quote(rel + "/" + DIR)
    script = (f"cd {shlex.quote(wd)} 2>/dev/null || exit 9; [ -d {d} ] || exit 0; "
              f"for f in {d}/*/ACTION.md; do [ -f \"$f\" ] || continue; "
              f"n=${{f%/ACTION.md}}; echo \"{_MARK} ${{n##*/}}\"; head -c 60000 \"$f\"; echo; done")
    try:
        pr = subprocess.run(_ssh_argv(m, script), capture_output=True, text=True,
                            timeout=30, errors="replace")
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "the loop's machine did not answer in time")
    if pr.returncode == 9:
        raise HTTPException(502, "the loop's run directory is missing")
    out = []
    for chunk in (pr.stdout or "").split(_MARK + " ")[1:]:
        name, _, text = chunk.partition("\n")
        name = name.strip()
        if not NAME_RE.match(name):
            continue
        meta, body = parse(text)
        out.append({"name": name, "label": meta.get("label") or name.replace("-", " ").capitalize(),
                    "database": meta.get("database") or "",
                    "description": meta.get("description") or "",
                    "folder": "%s/%s/%s" % (rel, DIR, name), "instructions": body})
    return sorted(out, key=lambda a: a["label"].casefold())


@router.get("/loops/{loop_id}/actions")
def list_actions(loop_id: str, database: str | None = None):
    """The loop's actions; with `database`, the ones that apply to it."""
    acts = read_actions(loop_id)
    if database:
        acts = [a for a in acts if a["database"] in ("", database)]
    return [{k: a[k] for k in ("name", "label", "database", "description", "folder")}
            for a in acts]


def _key_of(schema: dict, item: dict) -> dict:
    names = schema.get("key") or [f["name"] for f in schema["fields"]]
    return {n: item.get(n) for n in names}


def _title_of(schema: dict, item: dict) -> str:
    for f in schema["fields"]:
        if f["type"] == "text" and item.get(f["name"]):
            return str(item[f["name"]])[:80]
    return json.dumps(_key_of(schema, item), ensure_ascii=False)[:80]


def prompt(action: dict, loop, wd: str, database: str, schema: dict, item: dict,
           note: str = "") -> str:
    key = _key_of(schema, item)
    fields = ", ".join("%s (%s)" % (f["name"], f["type"]) for f in schema["fields"])
    lines = [
        "--- item action: %s ---" % action["label"],
        "The user started the \"%s\" action on one item of this loop's `%s` database. Do what "
        "the instructions below say, for THIS item only. You are not one of the loop's "
        "runs: do not do its regular work or write its journal." % (action["label"], database),
        "",
        "The action's folder (its instructions, scripts and files): %s/%s/" % (wd, action["folder"]),
        "The loop's folder: %s/%s/" % (wd, action["folder"].rsplit("/", 2)[0]),
        "",
        "The item:",
        "```json",
        json.dumps(item, indent=2, ensure_ascii=False, default=str),
        "```",
        "",
        "Record what the action produces on the item (a status, a link, a note) with:",
        "  curl -s -X PATCH %s/loops/%s/databases/%s/items -H 'Content-Type: "
        "application/json' -d '%s'" % (
            API, loop["id"], database,
            json.dumps({"match": key, "set": {"<field>": "<value>"}}, ensure_ascii=False)),
        "Its fields: %s. The key fields cannot change." % fields,
        "",
        "If the instructions call for the user's approval, or for something only they know, "
        "stop and ask him plainly. He answers in this chat and you carry on from there. "
        "Never guess past an approval.",
        "End with what you did and what changed on the item.",
    ]
    if note.strip():
        lines += ["", "The user's note when they started it: " + note.strip()]
    lines += ["", "--- the instructions (%s/ACTION.md) ---" % action["folder"],
              action["instructions"] or "(none: ask the user what this action should do)"]
    return "\n".join(lines)


class RunIn(BaseModel):
    database: str
    # The item, by its key fields (what the app has from the item list).
    match: dict
    note: str | None = None


@router.post("/loops/{loop_id}/actions/{name}/run")
def run_action(loop_id: str, name: str, body: RunIn):
    acts = {a["name"]: a for a in read_actions(loop_id)}
    action = acts.get(name)
    if not action:
        raise HTTPException(404, "no such action")
    if action["database"] and action["database"] != body.database:
        raise HTTPException(400, "this action is for the %s database" % action["database"])
    got = loop_dbs.get_item(loop_id, body.database, body.match)
    if not got:
        raise HTTPException(404, "no such item")
    m, wd, folder = loop_dbs._where(loop_id)
    schema = loop_dbs.run(m, wd, folder, "get", {"name": body.database,
                                                 "match": body.match})["schema"]
    loop, m, wd, _ = _place(loop_id)
    title = _title_of(schema, got)
    chat = _create_chat(loop["project_id"], m["id"], wd,
                        "%s: %s" % (action["label"], title), loop["model"] or "claude")
    key = json.dumps(_key_of(schema, got), sort_keys=True, ensure_ascii=False, default=str)
    rid = uuid.uuid4().hex
    with closing(_db()) as conn:
        conn.execute("INSERT INTO action_runs (id, loop_id, action, label, database, "
                     "item_key, title, chat_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (rid, loop_id, name, action["label"], body.database, key, title,
                      chat["id"], time.time()))
        conn.commit()
    _queue(chat["id"], prompt(action, loop, wd, body.database, schema, got, body.note or ""),
           from_joe=True)
    return {"id": rid, "chat_id": chat["id"], "title": chat.get("title")}


@router.get("/loops/{loop_id}/action-runs")
def action_runs(loop_id: str, database: str | None = None, match: str | None = None,
                limit: int = 50):
    """Actions started on this loop's items, newest first; with `database` and `match`
    (the item's key fields as JSON), one item's."""
    sql = ("SELECT r.*, c.busy FROM action_runs r LEFT JOIN chats c ON c.id = r.chat_id "
           "WHERE r.loop_id = ?")
    args: list = [loop_id]
    if database:
        sql += " AND r.database = ?"
        args.append(database)
    if match:
        try:
            key = json.dumps(json.loads(match), sort_keys=True, ensure_ascii=False, default=str)
        except ValueError:
            raise HTTPException(400, "match is the item's key fields as JSON")
        sql += " AND r.item_key = ?"
        args.append(key)
    sql += " ORDER BY r.created_at DESC LIMIT ?"
    args.append(max(1, min(limit, 200)))
    with closing(_db()) as conn:
        rows = conn.execute(sql, args).fetchall()
    return [{"id": r["id"], "action": r["action"], "label": r["label"],
             "database": r["database"], "item_key": json.loads(r["item_key"]),
             "title": r["title"], "chat_id": r["chat_id"], "busy": bool(r["busy"]),
             "created_at": r["created_at"]} for r in rows]
