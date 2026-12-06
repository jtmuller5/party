"""Databases in a loop: named collections with a schema, kept in the loop's folder.

2026-11-20: "first class support for databases in loops. Users can add a database
and define if it's a CSV, a JSON file, or another common mini storage variant. Then they
should be able to define the schema for items in that database. Many loops are used to
collect things so this would be used by the loop to build a collection."

WHERE: .party/loops/<slug>/db/<name>.schema.json and <name>.csv|.json|.jsonl|.sqlite, in
the run directory on the loop's machine, beside its LOOP.md. Plain files, committed with
the folder, readable by the run and by anything else (a spreadsheet opens the CSV).

WHO WRITES: The user makes a database and its schema in the app. A run ADDS ITEMS through
`POST /loops/{id}/databases/{name}/items`, which checks each one against the schema
(types, required fields, choices) and skips one whose key fields match an item already
there, so a run that finds the same job twice records it once. Each run is told its
databases, their schemas and item counts, and that call (`prompt_block`).

HOW: the work on the files runs on the loop's machine, as `loopdb_helper.py` sent to
`python3 -` over the same ssh (or local bash) everything else in the folder uses.

Not to be confused with collectors (collectors.py): one schema per loop, items in Party's
own database, shown in the Sapid portal and Trinkets. These are files in the loop.
"""
from __future__ import annotations

import base64
import json
import re
import shlex
import subprocess
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from .goals import _ssh_argv
from . import loopdir
from . import loops

router = APIRouter()

HELPER = Path(__file__).resolve().parent / "loopdb_helper.py"
DIR = "db"
TIMEOUT = 60
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,47}$")
FORMATS = ("csv", "json", "jsonl", "sqlite")
TYPES = ("text", "number", "integer", "boolean", "date", "datetime", "url", "list",
         "choice")
FORMAT_WORDS = {"csv": "CSV", "json": "JSON array", "jsonl": "JSON Lines",
                "sqlite": "SQLite (table items)"}
API = loopdir.API


class FieldIn(BaseModel):
    name: str
    type: str = "text"
    required: bool = False
    description: str = ""
    options: list[str] = []


class DatabaseIn(BaseModel):
    name: str | None = None
    format: str = "csv"
    description: str = ""
    key: list[str] = []
    fields: list[FieldIn] = []


class ItemsIn(BaseModel):
    items: list[dict]
    dry_run: bool = False


def _where(loop_id: str) -> tuple[dict, str, str]:
    with closing(loops._db()) as conn:
        loop = loops.loop_or_404(conn, loop_id)
        project = loops._project_of(conn, loop) if loop["project_id"] else None
        m, wd = loops.loop_where(conn, loop, project)
        slug = loopdir.slug_for(conn, loop)
    return m, wd, loopdir.rel(slug) + "/" + DIR


def run(machine, workdir: str, folder: str, op: str, arg: dict,
        timeout: int = TIMEOUT) -> dict:
    """Run one helper operation on the loop's machine. Raises HTTPException."""
    payload = base64.b64encode(json.dumps({**arg, "folder": folder}).encode()).decode()
    script = (f"cd {shlex.quote(workdir)} 2>/dev/null || exit 9; "
              "git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 8; "
              f"python3 - {op} {payload}")
    try:
        pr = subprocess.run(_ssh_argv(machine, script), input=HELPER.read_text(),
                            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "the loop's machine did not answer in time")
    if pr.returncode == 8:
        raise HTTPException(409, "this loop has no folder: its run directory is not a "
                                 "git repo")
    if pr.returncode == 9:
        raise HTTPException(502, "the loop's run directory is missing")
    try:
        out = json.loads((pr.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise HTTPException(502, (pr.stderr or pr.stdout or "the helper failed")[-300:])
    if isinstance(out, dict) and out.get("error"):
        raise HTTPException(409 if "already" in out["error"] or "cannot" in out["error"]
                            else 404 if out["error"].startswith(("no database", "no such item"))
                            else 400, out["error"])
    return out


def _schema(name: str, body: DatabaseIn) -> dict:
    """Check the shape and return the schema file's contents."""
    if not NAME_RE.match(name or ""):
        raise HTTPException(400, "a database name is lower-case letters, digits, - and _")
    if body.format not in FORMATS:
        raise HTTPException(400, "format must be one of %s" % ", ".join(FORMATS))
    if not body.fields:
        raise HTTPException(400, "a database needs at least one field")
    names, fields = set(), []
    for f in body.fields:
        if not FIELD_RE.match(f.name) or f.name == "added_at":
            raise HTTPException(400, "field name %r: letters, digits and _, not starting "
                                     "with a digit (added_at is Party's)" % f.name)
        if f.name in names:
            raise HTTPException(400, "two fields are called %s" % f.name)
        if f.type not in TYPES:
            raise HTTPException(400, "field %s: type must be one of %s"
                                % (f.name, ", ".join(TYPES)))
        if f.type == "choice" and not [o for o in f.options if o.strip()]:
            raise HTTPException(400, "field %s is a choice, so it needs options" % f.name)
        names.add(f.name)
        field = {"name": f.name, "type": f.type, "required": f.required,
                 "description": f.description.strip()}
        if f.type == "choice":
            field["options"] = [o.strip() for o in f.options if o.strip()]
        fields.append(field)
    for k in body.key:
        if k not in names:
            raise HTTPException(400, "the key field %s is not a field" % k)
    return {"name": name, "format": body.format, "description": body.description.strip(),
            "key": list(body.key), "fields": fields}


@router.get("/loops/{loop_id}/databases")
def list_dbs(loop_id: str):
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "list", {})["databases"]


@router.post("/loops/{loop_id}/databases")
def create_db(loop_id: str, body: DatabaseIn):
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "save", {"schema": _schema(body.name or "", body),
                                       "create": True})


@router.put("/loops/{loop_id}/databases/{name}")
def save_db(loop_id: str, name: str, body: DatabaseIn):
    """Change a database's schema. Its items are rewritten in the new shape."""
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "save", {"schema": _schema(name, body)})


@router.delete("/loops/{loop_id}/databases/{name}")
def drop_db(loop_id: str, name: str):
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "drop", {"name": name})


@router.get("/loops/{loop_id}/databases/{name}/items")
def get_items(loop_id: str, name: str, q: str = "", limit: int = 100, offset: int = 0):
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "items", {"name": name, "q": q,
                                        "limit": max(1, min(limit, 1000)),
                                        "offset": max(0, offset)})


@router.post("/loops/{loop_id}/databases/{name}/items")
def add_items(loop_id: str, name: str, body: ItemsIn):
    """Add items: each is checked against the schema and skipped when its key matches
    one already there. Answers per item: added, duplicate or invalid (with why)."""
    if len(body.items) > 500:
        raise HTTPException(400, "at most 500 items at a time")
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "add", {"name": name, "items": body.items,
                                      "dry_run": body.dry_run}, timeout=120)


_MEDIA = {"csv": "text/csv; charset=utf-8", "json": "application/json",
          "jsonl": "application/x-ndjson", "sqlite": "application/vnd.sqlite3"}


class ItemPatch(BaseModel):
    # The item, by its key fields (or by the fields given, for a database with no key).
    match: dict
    # The fields to change; the key fields cannot change.
    set: dict


@router.patch("/loops/{loop_id}/databases/{name}/items")
def update_item(loop_id: str, name: str, body: ItemPatch):
    """Change one item's fields (2026-11-22: what an item action writes back, and how a
    run corrects an item it found earlier). Checked like an add."""
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "update", {"name": name, "match": body.match,
                                         "set": body.set})


def get_item(loop_id: str, name: str, match: dict) -> dict | None:
    m, wd, folder = _where(loop_id)
    return run(m, wd, folder, "get", {"name": name, "match": match})["item"]


@router.get("/loops/{loop_id}/databases/{name}/export")
def export_db(loop_id: str, name: str, as_: str = Query("original", alias="as")):
    """Download a database: the file as stored (`original`), or its items as csv, json
    or jsonl. An attachment, named for the database."""
    m, wd, folder = _where(loop_id)
    out = run(m, wd, folder, "export", {"name": name, "as": as_}, timeout=120)
    return Response(base64.b64decode(out["b64"]),
                    media_type=_MEDIA.get(out["format"], "application/octet-stream"),
                    headers={"Content-Disposition":
                             'attachment; filename="%s"' % out["filename"]})


def _field_line(f: dict, key: list[str]) -> str:
    t = f["type"] + (" of " + ", ".join(f.get("options") or []) if f["type"] == "choice"
                     else "")
    bits = [t, "required" if f.get("required") else "optional"]
    if f["name"] in key:
        bits.append("key")
    line = "    %s (%s)" % (f["name"], ", ".join(bits))
    return line + (": " + f["description"] if f.get("description") else "")


def prompt_block(machine, workdir: str, slug: str, loop_id: str) -> str:
    """What a run is told about its databases; "" when it has none. Never raises."""
    folder = loopdir.rel(slug) + "/" + DIR
    try:
        dbs = run(machine, workdir, folder, "list", {}, timeout=30)["databases"]
    except Exception:  # noqa: BLE001 -- the run goes ahead without the block
        return ""
    dbs = [d for d in dbs if "error" not in d]
    if not dbs:
        return ""
    lines = ["--- this loop's databases (%s/) ---" % folder,
             "The user set these up for what this loop collects. Put what you find in them; "
             "do not keep a second list elsewhere. Add items ONLY through Party, which "
             "checks each against the schema and skips duplicates by the key fields:",
             "  curl -s -X POST %s/loops/%s/databases/<name>/items "
             "-H 'Content-Type: application/json' -d '{\"items\": [{...}, ...]}'"
             % (API, loop_id),
             "To change an item already there (a correction, a status): "
             "curl -s -X PATCH %s/loops/%s/databases/<name>/items -H 'Content-Type: "
             "application/json' -d '{\"match\": {<key fields>}, \"set\": {...}}'"
             % (API, loop_id),
             "It answers per item: added, duplicate, or invalid with why. Add "
             "\"dry_run\": true to check without saving. Lists are JSON arrays; dates "
             "YYYY-MM-DD. Read a database by reading its file; never edit the data file "
             "or the schema file by hand. Commit the folder with your work.",
             "Report what you added in your reply: how many new, and how many were "
             "duplicates."]
    for d in dbs:
        lines += ["", "%s: %s, %d items, file %s%s" % (
            d["name"], FORMAT_WORDS.get(d["format"], d["format"]), d.get("count", 0),
            d.get("file", ""), (". " + d["description"]) if d.get("description") else "")]
        if d.get("key"):
            lines.append("  key (an item with the same values is a duplicate): "
                         + ", ".join(d["key"]))
        lines.append("  fields:")
        lines += [_field_line(f, d.get("key") or []) for f in d.get("fields") or []]
    return "\n".join(lines)


def for_run(machine, workdir: str, slug: str, loop) -> str:
    try:
        return prompt_block(machine, workdir, slug, loop["id"])
    except Exception:  # noqa: BLE001
        return ""
