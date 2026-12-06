#!/usr/bin/env python3
"""Collectors -- loops whose product is a list of items with one schema.

Asked 2026-10-28: *"a special type of Party loop called a collector loop. The idea is
to find items that conform to a consistent schema ... The findings should be added to a
list that can be viewed and searched. There should be a companion app so I can offer it
to friends and family."* a job search and a scholarship search were the first two.

WHY A TABLE AND NOT THE LOOP'S OWN LOG. Before this, a job-search loop kept a markdown table
(`log.md`) and deduped by reading it back every run, and the scholarship loop kept only a
record of the emails it sent. A run that misread the log sent a repeat; a finding that
went out in an email could not be searched, filtered or marked "not for me" by the person
it was for. Here the SERVER dedupes, on a key the schema names, so a repeat is refused
before it reaches anybody.

A COLLECTOR IS A LOOP PLUS A ROW. `collectors.loop_id` is the loop's id; the loop keeps
its schedule, model, review cadence and folder exactly as before, and a loop with no row here is
an ordinary loop. Nothing in `loops` changed.

THE SCHEMA IS DRAFTED BY A RUN AND APPROVED BY JOE (his pick, 2026-10-28). A collector
made without one tells its next run to propose one and stop; items are refused until the user
approves. After approval a schema may only GROW: a new optional field is fine, a renamed
or retyped one would orphan every item already collected.

EVERY ORDINARY RUN COLLECTS; THE REVIEW RUN IMPROVES (2026-11-04). Until then a fixed
twelve-round cycle gave rounds 4, 6, 8, 10 and 12 one improvement job each. Now a
collector is like any loop: an ordinary run, and every `review_every` runs a review run
after it (loops.py, "THE REVIEW RUN"), and for a collector that review is the five jobs
in one (`REVIEW_TASK`), with the person's feedback and the open items to recheck.
"""
import json
import re
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

_db = None

# Where a run reaches this server. Loops run on chonky and on other machines, so the
# tailnet address and not localhost.
GUS_URL = ""   # set by loops.setup: this server's address

TYPES = ("text", "longtext", "url", "date", "number", "bool", "enum", "list")
TEXT_MAX = 300
LONGTEXT_MAX = 4000
STATUSES = ("new", "saved", "dismissed", "done", "expired")
# Who moved an item. The person is the one whose feedback the review run reads.
BY = ("person", "joe", "run")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# WHAT AN ORDINARY RUN DOES, and what the review run does instead. The review merges the
# five jobs the old rounds 4, 6, 8, 10 and 12 carried (the user's 2026-10-28 picks, taken from
# what his two loops already did by hand).
COLLECT = (
    "Collect. Find new {noun}s that fit the brief and submit each one to Party (below). "
    "Vary your queries and sources from the last run; a run that repeats yesterday's "
    "searches finds yesterday's {noun}s, which Party will refuse as dupes.")
REVIEW_TASK = (
    "This is the collector's REVIEW run: do not collect this time. Improve how it "
    "collects, in this order:\n"
    "1. Feedback. Read what {person} saved, dismissed and wrote (below) and work out what "
    "they want more and less of. Update the loop folder's preferences.md (create it if "
    "there is none); their feedback outranks the original brief.\n"
    "2. Prune. Recheck the open {noun}s listed below: follow each link, and mark any that "
    "are closed, filled or gone as expired (PATCH with a note saying why). Fix any whose "
    "details are wrong.\n"
    "3. Widen the sources. Find boards, directories, organisations and newsletters the "
    "runs have not used, and write them into the loop folder's NOTES.md so later runs "
    "use them.\n"
    "4. Codify. Script anything the recent runs keep doing by hand (a board that can be "
    "fetched, a parse that is repeated). Scripts go in the loop folder.\n"
    "5. Audit the scripts. Check every script in the loop folder still works and is not "
    "silently missing {noun}s (empty results, a changed page, a parse that drops rows). "
    "Fix or delete what is broken.")


def configure(db):
    global _db
    _db = db


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS collector_people (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        email        TEXT NOT NULL DEFAULT '',
        firebase_uid TEXT NOT NULL DEFAULT '',     -- set once they sign in to the app
        created_at   REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS collectors (
        loop_id       TEXT PRIMARY KEY,            -- loops.id
        person_id     TEXT,                        -- collector_people.id; NULL = the user's own
        noun          TEXT NOT NULL DEFAULT 'item',-- "job", "scholarship": what one item is
        schema        TEXT NOT NULL DEFAULT '',    -- JSON, see validate_schema
        schema_status TEXT NOT NULL DEFAULT 'none',-- none | draft | approved
        draft_schema  TEXT NOT NULL DEFAULT '',    -- a proposal waiting on the user
        created_at    REAL NOT NULL,
        updated_at    REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS collector_items (
        id          TEXT PRIMARY KEY,
        loop_id     TEXT NOT NULL,
        dkey        TEXT NOT NULL,                 -- normalised key fields, the dedupe key
        data        TEXT NOT NULL,                 -- JSON, valid against the schema
        title       TEXT NOT NULL DEFAULT '',      -- copied out of data for lists
        subtitle    TEXT NOT NULL DEFAULT '',
        url         TEXT NOT NULL DEFAULT '',
        deadline    TEXT NOT NULL DEFAULT '',      -- YYYY-MM-DD or ''
        status      TEXT NOT NULL DEFAULT 'new',   -- see STATUSES
        note        TEXT NOT NULL DEFAULT '',      -- why, from whoever set the status
        status_by   TEXT NOT NULL DEFAULT 'run',
        found_at    REAL NOT NULL,
        found_run   INTEGER NOT NULL DEFAULT 0,    -- loops.runs when it was submitted
        found_round INTEGER NOT NULL DEFAULT 0,
        seen_at     REAL,                          -- first opened by the person
        updated_at  REAL NOT NULL,
        status_at   REAL NOT NULL,
        UNIQUE (loop_id, dkey)
    );
    CREATE INDEX IF NOT EXISTS collector_items_list
        ON collector_items(loop_id, status, found_at);
    CREATE VIRTUAL TABLE IF NOT EXISTS collector_items_fts
        USING fts5(item_id UNINDEXED, body);
    """)
    # The `sequence` column (2026-11-04, Trinkets' sequence mode) may still be there in
    # older databases. Nothing reads it: Trinkets runs on Loopwork, not on Party loops.
    conn.commit()


# ---------------------------------------------------------------- schema


def validate_schema(s) -> dict:
    """Return the schema cleaned up, or raise ValueError saying what is wrong.

    Shape: {"fields": [{"name", "type", "required"?, "label"?, "options"?}],
            "title": field, "subtitle"?: field, "link"?: field, "deadline"?: field,
            "key": [field, ...]}
    """
    if isinstance(s, str):
        try:
            s = json.loads(s)
        except ValueError as e:
            raise ValueError("schema is not JSON: %s" % e)
    if not isinstance(s, dict):
        raise ValueError("schema must be an object")
    fields = s.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("schema.fields must be a non-empty list")
    out, names = [], {}
    for f in fields:
        if not isinstance(f, dict):
            raise ValueError("each field must be an object")
        name, typ = f.get("name"), f.get("type", "text")
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("field name %r must be snake_case, under 40 chars" % name)
        if name in names:
            raise ValueError("field %r appears twice" % name)
        if typ not in TYPES:
            raise ValueError("field %r has type %r; use one of %s"
                             % (name, typ, ", ".join(TYPES)))
        clean = {"name": name, "type": typ, "required": bool(f.get("required")),
                 "label": str(f.get("label") or name.replace("_", " ").capitalize())}
        if typ == "enum":
            opts = f.get("options")
            if not isinstance(opts, list) or not opts or \
                    not all(isinstance(o, str) and o for o in opts):
                raise ValueError("enum field %r needs a list of string options" % name)
            clean["options"] = opts
        out.append(clean)
        names[name] = clean
    res = {"fields": out}
    for role in ("title", "subtitle", "link", "deadline"):
        v = s.get(role)
        if v is None:
            continue
        if v not in names:
            raise ValueError("schema.%s names %r, which is not a field" % (role, v))
        res[role] = v
    if "title" not in res:
        raise ValueError("schema.title must name the field shown as each item's title")
    if "link" in res and names[res["link"]]["type"] != "url":
        raise ValueError("schema.link must be a url field")
    if "deadline" in res and names[res["deadline"]]["type"] != "date":
        raise ValueError("schema.deadline must be a date field")
    key = s.get("key")
    if not isinstance(key, list) or not key:
        raise ValueError("schema.key must list the fields that make an item unique")
    for k in key:
        if k not in names:
            raise ValueError("schema.key names %r, which is not a field" % k)
        if not names[k]["required"]:
            raise ValueError("key field %r must be required" % k)
    res["key"] = list(key)
    return res


def check_growth(old: dict, new: dict):
    """An approved schema may only gain optional fields. Raise ValueError otherwise."""
    newf = {f["name"]: f for f in new["fields"]}
    for f in old["fields"]:
        n = newf.get(f["name"])
        if not n:
            raise ValueError("field %r cannot be removed: items already use it"
                             % f["name"])
        if n["type"] != f["type"]:
            raise ValueError("field %r cannot change type from %s to %s"
                             % (f["name"], f["type"], n["type"]))
    oldn = {f["name"] for f in old["fields"]}
    for f in new["fields"]:
        if f["name"] not in oldn and f["required"]:
            raise ValueError("new field %r must be optional: older items lack it"
                             % f["name"])
    if new["key"] != old["key"]:
        raise ValueError("the key cannot change after approval")


# ---------------------------------------------------------------- items


def validate_item(schema: dict, item) -> dict:
    """Return the item with empty values dropped, or raise ValueError."""
    if not isinstance(item, dict):
        raise ValueError("an item must be an object")
    fields = {f["name"]: f for f in schema["fields"]}
    extra = sorted(set(item) - set(fields))
    if extra:
        raise ValueError("unknown field(s) %s; the fields are %s"
                         % (", ".join(extra), ", ".join(fields)))
    out = {}
    for name, f in fields.items():
        v = item.get(name)
        if isinstance(v, str):
            v = v.strip()
        if v is None or v == "" or v == []:
            if f["required"]:
                raise ValueError("%s is required" % name)
            continue
        t = f["type"]
        if t in ("text", "longtext", "url", "date", "enum") and not isinstance(v, str):
            raise ValueError("%s must be a string" % name)
        if t == "text" and len(v) > TEXT_MAX:
            raise ValueError("%s is over %d chars; use a longtext field for detail"
                             % (name, TEXT_MAX))
        if t == "longtext" and len(v) > LONGTEXT_MAX:
            raise ValueError("%s is over %d chars" % (name, LONGTEXT_MAX))
        if t == "url" and not re.match(r"^https?://\S+$", v):
            raise ValueError("%s must be an http(s) URL" % name)
        if t == "date" and not DATE_RE.match(v):
            raise ValueError("%s must be YYYY-MM-DD (leave it out if unknown)" % name)
        if t == "number" and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ValueError("%s must be a number" % name)
        if t == "bool" and not isinstance(v, bool):
            raise ValueError("%s must be true or false" % name)
        if t == "enum" and v not in f["options"]:
            raise ValueError("%s must be one of %s" % (name, ", ".join(f["options"])))
        if t == "list" and (not isinstance(v, list)
                            or not all(isinstance(x, str) for x in v)):
            raise ValueError("%s must be a list of strings" % name)
        out[name] = v
    return out


def _norm(v, typ: str) -> str:
    s = str(v).lower().strip()
    if typ == "url":
        s = re.sub(r"^https?://(www\.)?", "", s)
        s = re.sub(r"[?#].*$", "", s).rstrip("/")
        return s
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def dedupe_key(schema: dict, item: dict) -> str:
    """The key fields, normalised. "Tufts University" and "tufts university." match."""
    types = {f["name"]: f["type"] for f in schema["fields"]}
    return "|".join(_norm(item.get(k, ""), types[k]) for k in schema["key"])


def _fts_body(item: dict) -> str:
    return " ".join(" ".join(v) if isinstance(v, list) else str(v)
                    for v in item.values())


def _fts_query(q: str) -> str:
    """Each word as a quoted prefix term, so user text cannot break FTS syntax."""
    words = re.findall(r"\w+", q.lower())
    return " ".join('"%s"*' % w for w in words)


def _item_row(r, full: bool = True) -> dict:
    d = {"id": r["id"], "loop_id": r["loop_id"], "title": r["title"],
         "subtitle": r["subtitle"], "url": r["url"], "deadline": r["deadline"],
         "status": r["status"], "note": r["note"], "status_by": r["status_by"],
         "found_at": r["found_at"], "found_run": r["found_run"],
         "found_round": r["found_round"], "seen_at": r["seen_at"],
         "updated_at": r["updated_at"], "status_at": r["status_at"]}
    if full:
        d["data"] = json.loads(r["data"])
    return d


def _display(schema: dict, item: dict) -> tuple:
    return (str(item.get(schema["title"], "")),
            str(item.get(schema.get("subtitle", ""), "") or ""),
            item.get(schema.get("link", ""), "") or "",
            item.get(schema.get("deadline", ""), "") or "")


def add_items(conn, loop_id: str, items: list, dry_run: bool = False) -> list[dict]:
    """Submit items. One result per item: new, dupe (with the existing id) or invalid."""
    c = _collector(conn, loop_id)
    if c["schema_status"] != "approved":
        raise HTTPException(409, "this collector's schema is not approved yet; "
                                 "propose one and wait for the user")
    schema = c["schema"]
    lp = conn.execute("SELECT runs, round_no FROM loops WHERE id = ?",
                      (loop_id,)).fetchone()
    # `found_round` is history (the twelve rounds ended 2026-11-04): 0 from now on.
    run_no, round_no = (lp["runs"], 0) if lp else (0, 0)
    now = time.time()
    out, seen = [], set()
    for raw in items:
        try:
            item = validate_item(schema, raw)
        except ValueError as e:
            out.append({"result": "invalid", "error": str(e), "item": raw})
            continue
        key = dedupe_key(schema, item)
        hit = conn.execute("SELECT id, status FROM collector_items "
                           "WHERE loop_id = ? AND dkey = ?", (loop_id, key)).fetchone()
        if hit or key in seen:
            out.append({"result": "dupe", "id": hit["id"] if hit else None,
                        "status": hit["status"] if hit else "new", "key": key})
            continue
        seen.add(key)
        if dry_run:
            out.append({"result": "new", "id": None, "key": key})
            continue
        iid = uuid.uuid4().hex
        # Its own clock reading, not the batch's: the mirror pages on updated_at, and
        # 200 items sharing one timestamp would straddle a page boundary.
        now = time.time()
        title, sub, url, deadline = _display(schema, item)
        conn.execute(
            "INSERT INTO collector_items (id, loop_id, dkey, data, title, subtitle, url, "
            "  deadline, status, note, status_by, found_at, found_run, found_round, "
            "  updated_at, status_at) VALUES (?,?,?,?,?,?,?,?,'new','','run',?,?,?,?,?)",
            (iid, loop_id, key, json.dumps(item), title, sub, url, deadline,
             now, run_no, round_no, now, now))
        conn.execute("INSERT INTO collector_items_fts (item_id, body) VALUES (?, ?)",
                     (iid, _fts_body(item)))
        out.append({"result": "new", "id": iid, "key": key})
    conn.commit()
    return out


def expire_past_deadline(conn, loop_id: str, today: str | None = None) -> int:
    """Items whose deadline has passed and nobody acted on. Deterministic, so the server
    does it rather than spending a run's attention on date arithmetic."""
    today = today or time.strftime("%Y-%m-%d")
    now = time.time()
    cur = conn.execute(
        "UPDATE collector_items SET status = 'expired', status_by = 'run', "
        "  note = 'deadline passed', status_at = ?, updated_at = ? "
        "WHERE loop_id = ? AND status = 'new' AND deadline != '' AND deadline < ?",
        (now, now, loop_id, today))
    conn.commit()
    return cur.rowcount


def list_items(conn, loop_id: str, q: str = "", status: str = "",
               limit: int = 100, offset: int = 0) -> list[dict]:
    sql = "SELECT i.* FROM collector_items i"
    args: list = []
    where = ["i.loop_id = ?"]
    if q.strip() and _fts_query(q):
        sql += " JOIN collector_items_fts f ON f.item_id = i.id"
        where.append("collector_items_fts MATCH ?")
        args.append(_fts_query(q))
    if status:
        sts = [s for s in status.split(",") if s in STATUSES]
        if sts:
            where.append("i.status IN (%s)" % ",".join("?" * len(sts)))
            args += sts
    sql += " WHERE " + " AND ".join(where) + " ORDER BY i.found_at DESC LIMIT ? OFFSET ?"
    return [_item_row(r) for r in
            conn.execute(sql, [loop_id, *args, min(limit, 500), offset]).fetchall()]


# ---------------------------------------------------------------- collectors


def _collector(conn, loop_id: str) -> dict:
    r = conn.execute("SELECT * FROM collectors WHERE loop_id = ?", (loop_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such collector")
    return _collector_row(conn, r)


def _collector_row(conn, r) -> dict:
    lp = conn.execute("SELECT name, enabled, runs, round_no, last_run FROM loops "
                      "WHERE id = ?", (r["loop_id"],)).fetchone()
    person = None
    if r["person_id"]:
        p = conn.execute("SELECT * FROM collector_people WHERE id = ?",
                         (r["person_id"],)).fetchone()
        if p:
            person = _person_row(p)
    counts = {s: 0 for s in STATUSES}
    for s, n in conn.execute("SELECT status, COUNT(*) FROM collector_items "
                             "WHERE loop_id = ? GROUP BY status", (r["loop_id"],)):
        counts[s] = n
    last = conn.execute("SELECT MAX(found_at) FROM collector_items WHERE loop_id = ?",
                        (r["loop_id"],)).fetchone()[0]
    return {"loop_id": r["loop_id"], "name": lp["name"] if lp else "",
            "enabled": bool(lp["enabled"]) if lp else False,
            "noun": r["noun"], "person": person,
            "schema": json.loads(r["schema"]) if r["schema"] else None,
            "schema_status": r["schema_status"],
            "draft_schema": json.loads(r["draft_schema"]) if r["draft_schema"] else None,
            "counts": counts, "total": sum(counts.values()), "last_found_at": last,
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _person_row(p) -> dict:
    return {"id": p["id"], "name": p["name"], "email": p["email"],
            "signed_in": bool(p["firebase_uid"]), "created_at": p["created_at"]}


def _person_name(c: dict) -> str:
    return c["person"]["name"] if c.get("person") else "The user"


def prompt_block(conn, loop, review: bool = False) -> str:
    """What a collector's run reads: the schema, how to submit, and this run's job --
    collect, or on the loop's review run the combined review (`REVIEW_TASK`).

    Empty for a loop that is not a collector, so `loops.build_prompt` can call it
    unconditionally.
    """
    r = conn.execute("SELECT * FROM collectors WHERE loop_id = ?",
                     (loop["id"],)).fetchone()
    if not r:
        return ""
    c = _collector_row(conn, r)
    noun, person, lid = c["noun"], _person_name(c), c["loop_id"]
    base = "%s/collectors/%s" % (GUS_URL, lid)
    lines = ["--- collector: %ss for %s ---" % (noun, person),
             "This loop is a COLLECTOR. Its product is %ss stored in Party, which %s "
             "browses and searches on sapidlabs.com. Party is the log: do not keep a separate "
             "markdown log of what you found, and do not decide what is a repeat by "
             "reading old emails." % (noun, person)]
    if c["schema_status"] != "approved" and c["draft_schema"]:
        # WAITING ON JOE. The run carries on the way it always has; stopping a daily
        # search for days because nobody has tapped Approve would be the worse failure.
        return "\n".join(lines[:1] + [
            "This loop is becoming a collector. Its schema is drafted and waiting for "
            "The user's approval, so Party does not take items yet: carry on exactly as the "
            "loop always has this run. Draft: %s" % json.dumps(c["draft_schema"])])
    if c["schema_status"] != "approved":
        lines += ["",
                  "THIS COLLECTOR HAS NO APPROVED SCHEMA YET, so items are refused. This "
                  "run's only job: propose one from the brief above, then stop.",
                  "  curl -s -X PUT %s/schema -H 'content-type: application/json' "
                  "-d '{\"schema\": {...}}'" % base,
                  "Shape: {\"fields\": [{\"name\": \"snake_case\", \"type\": one of %s, "
                  "\"required\": bool, \"label\": \"Shown name\", \"options\": [...] "
                  "for enum}], \"title\": field, \"subtitle\": field, \"link\": url "
                  "field, \"deadline\": date field, \"key\": [required fields that make "
                  "one %s unique]}." % ("/".join(TYPES), noun),
                  "Keep it to the 5-10 fields %s would actually filter or decide on. "
                  "The user approves it." % person]
        return "\n".join(lines)

    expired = expire_past_deadline(conn, lid)
    schema = c["schema"]
    lines += ["", "Schema (fields; * = required): " + ", ".join(
        "%s%s:%s%s" % (f["name"], "*" if f["required"] else "", f["type"],
                       "(%s)" % "|".join(f["options"]) if f["type"] == "enum" else "")
        for f in schema["fields"]),
        "Unique by: %s. Party normalises case and punctuation, so the same %s from a "
        "second source is a dupe." % (" + ".join(schema["key"]), noun),
        "",
        "Submit (a batch is fine; each item comes back new, dupe or invalid with the "
        "reason -- fix invalid ones and resend):",
        "  curl -s -X POST %s/items -H 'content-type: application/json' "
        "-d '{\"items\": [{...}]}'" % base,
        "Check before you spend time verifying a lead: the same call with "
        "\"dry_run\": true. Search what is already there: "
        "curl -s '%s/items?q=words&status=new,saved'" % base,
        "Correct or retire one: curl -s -X PATCH %s/collector-items/<id> "
        "-H 'content-type: application/json' -d '{\"status\": \"expired\", "
        "\"note\": \"why\", \"by\": \"run\"}' (or \"data\": {...} to fix fields)."
        % GUS_URL,
        "",
        "So far: %d %ss (%s)." % (c["total"], noun, ", ".join(
            "%d %s" % (n, s) for s, n in c["counts"].items() if n))]
    if expired:
        lines.append("Party just expired %d whose deadline passed." % expired)
    recent = conn.execute("SELECT title, subtitle FROM collector_items WHERE loop_id = ? "
                          "ORDER BY found_at DESC LIMIT 12", (lid,)).fetchall()
    if recent:
        lines.append("Most recent: " + "; ".join(
            t["title"] + (" (%s)" % t["subtitle"] if t["subtitle"] else "")
            for t in recent))
    if not review:
        lines += ["", "--- collector: this run ---", COLLECT.format(noun=noun,
                                                                     person=person)]
        return "\n".join(lines)
    lines += ["", "--- collector: review run ---",
              REVIEW_TASK.format(noun=noun, person=person),
              ""] + _feedback_lines(conn, lid, person) + [""] + _prune_lines(conn, lid, noun)
    return "\n".join(lines)


def _feedback_lines(conn, loop_id: str, person: str) -> list[str]:
    rows = conn.execute(
        "SELECT title, subtitle, status, note FROM collector_items WHERE loop_id = ? "
        "AND status_by IN ('person', 'joe') AND status_at > ? "
        "ORDER BY status_at DESC LIMIT 40",
        (loop_id, time.time() - 30 * 86400)).fetchall()
    if not rows:
        return ["%s has not marked anything in the last 30 days. Say so in your "
                "reply, and work from the brief." % person]
    return ["What %s marked in the last 30 days:" % person] + [
        "- %s: %s%s%s" % (r["status"], r["title"],
                          " (%s)" % r["subtitle"] if r["subtitle"] else "",
                          " -- \"%s\"" % r["note"] if r["note"] else "")
        for r in rows]


def _prune_lines(conn, loop_id: str, noun: str) -> list[str]:
    rows = conn.execute(
        "SELECT id, title, url FROM collector_items WHERE loop_id = ? "
        "AND status IN ('new', 'saved') ORDER BY found_at LIMIT 40",
        (loop_id,)).fetchall()
    if not rows:
        return ["No open %ss to recheck." % noun]
    return ["Open %ss, oldest first (id, title, link):" % noun] + [
        "- %s  %s  %s" % (r["id"], r["title"], r["url"] or "(no link)") for r in rows]


# ---------------------------------------------------------------- HTTP


class PersonIn(BaseModel):
    name: str
    email: str = ""


class PersonPatch(BaseModel):
    name: str | None = None
    email: str | None = None


class CollectorIn(BaseModel):
    loop_id: str
    noun: str = "item"
    person_id: str | None = None
    # Given = approved at once (the user wrote it themselves). Aliased: `schema` is a BaseModel name.
    schema_: dict | None = Field(None, alias="schema")


class CollectorPatch(BaseModel):
    noun: str | None = None
    person_id: str | None = None   # "" clears it: back to the user's own


class SchemaIn(BaseModel):
    schema_: dict = Field(alias="schema")


class ItemsIn(BaseModel):
    items: list
    dry_run: bool = False


class ItemPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    data: dict | None = None       # merged over the item's data, then revalidated
    by: str = "joe"
    seen: bool | None = None


@router.get("/collector-people")
def list_people():
    with closing(_db()) as conn:
        return [_person_row(p) for p in
                conn.execute("SELECT * FROM collector_people ORDER BY name")]


@router.post("/collector-people")
def add_person(body: PersonIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "a person needs a name")
    pid = uuid.uuid4().hex
    with closing(_db()) as conn:
        conn.execute("INSERT INTO collector_people (id, name, email, created_at) "
                     "VALUES (?,?,?,?)", (pid, name, body.email.strip().lower(),
                                          time.time()))
        conn.commit()
        return _person_row(conn.execute("SELECT * FROM collector_people WHERE id = ?",
                                        (pid,)).fetchone())


@router.patch("/collector-people/{pid}")
def update_person(pid: str, body: PersonPatch):
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM collector_people WHERE id = ?",
                            (pid,)).fetchone():
            raise HTTPException(404, "no such person")
        if body.name is not None and body.name.strip():
            conn.execute("UPDATE collector_people SET name = ? WHERE id = ?",
                         (body.name.strip(), pid))
        if body.email is not None:
            conn.execute("UPDATE collector_people SET email = ? WHERE id = ?",
                         (body.email.strip().lower(), pid))
        conn.commit()
        return _person_row(conn.execute("SELECT * FROM collector_people WHERE id = ?",
                                        (pid,)).fetchone())


@router.get("/collectors")
def list_collectors(person_id: str = ""):
    with closing(_db()) as conn:
        sql, args = "SELECT * FROM collectors", []
        if person_id:
            sql, args = sql + " WHERE person_id = ?", [person_id]
        return [_collector_row(conn, r) for r in conn.execute(sql, args).fetchall()]


@router.post("/collectors")
def make_collector(body: CollectorIn):
    now = time.time()
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM loops WHERE id = ?", (body.loop_id,)).fetchone():
            raise HTTPException(404, "no such loop")
        if conn.execute("SELECT 1 FROM collectors WHERE loop_id = ?",
                        (body.loop_id,)).fetchone():
            raise HTTPException(409, "that loop is already a collector")
        _check_person(conn, body.person_id)
        schema, status = "", "none"
        if body.schema_ is not None:
            try:
                schema, status = json.dumps(validate_schema(body.schema_)), "approved"
            except ValueError as e:
                raise HTTPException(400, str(e))
        conn.execute("INSERT INTO collectors (loop_id, person_id, noun, schema, "
                     "  schema_status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                     (body.loop_id, body.person_id or None,
                      body.noun.strip().lower() or "item", schema, status, now, now))
        conn.commit()
        return _collector(conn, body.loop_id)


def _check_person(conn, pid):
    if pid and not conn.execute("SELECT 1 FROM collector_people WHERE id = ?",
                                (pid,)).fetchone():
        raise HTTPException(404, "no such person")


@router.get("/collectors/{loop_id}")
def get_collector(loop_id: str):
    with closing(_db()) as conn:
        return _collector(conn, loop_id)


@router.patch("/collectors/{loop_id}")
def update_collector(loop_id: str, body: CollectorPatch):
    with closing(_db()) as conn:
        _collector(conn, loop_id)
        if body.noun is not None and body.noun.strip():
            conn.execute("UPDATE collectors SET noun = ? WHERE loop_id = ?",
                         (body.noun.strip().lower(), loop_id))
        if body.person_id is not None:
            _check_person(conn, body.person_id or None)
            conn.execute("UPDATE collectors SET person_id = ? WHERE loop_id = ?",
                         (body.person_id or None, loop_id))
        conn.execute("UPDATE collectors SET updated_at = ? WHERE loop_id = ?",
                     (time.time(), loop_id))
        conn.commit()
        return _collector(conn, loop_id)


@router.delete("/collectors/{loop_id}")
def drop_collector(loop_id: str):
    """Turn it back into an ordinary loop. Its items are deleted with it."""
    with closing(_db()) as conn:
        _collector(conn, loop_id)
        conn.execute("DELETE FROM collector_items_fts WHERE item_id IN "
                     "(SELECT id FROM collector_items WHERE loop_id = ?)", (loop_id,))
        conn.execute("DELETE FROM collector_items WHERE loop_id = ?", (loop_id,))
        conn.execute("DELETE FROM collectors WHERE loop_id = ?", (loop_id,))
        conn.commit()
        return {"ok": True}


@router.put("/collectors/{loop_id}/schema")
def propose_schema(loop_id: str, body: SchemaIn):
    """A run proposes; it lands as a draft. On an approved collector it must only grow."""
    with closing(_db()) as conn:
        c = _collector(conn, loop_id)
        try:
            s = validate_schema(body.schema_)
            if c["schema"]:
                check_growth(c["schema"], s)
        except ValueError as e:
            raise HTTPException(400, str(e))
        conn.execute("UPDATE collectors SET draft_schema = ?, updated_at = ?, "
                     "schema_status = CASE schema_status WHEN 'approved' THEN 'approved' "
                     "ELSE 'draft' END WHERE loop_id = ?",
                     (json.dumps(s), time.time(), loop_id))
        conn.commit()
        return _collector(conn, loop_id)


@router.post("/collectors/{loop_id}/schema/approve")
def approve_schema(loop_id: str):
    with closing(_db()) as conn:
        c = _collector(conn, loop_id)
        if not c["draft_schema"]:
            raise HTTPException(409, "there is no draft to approve")
        conn.execute("UPDATE collectors SET schema = draft_schema, draft_schema = '', "
                     "schema_status = 'approved', updated_at = ? WHERE loop_id = ?",
                     (time.time(), loop_id))
        conn.commit()
        return _collector(conn, loop_id)


@router.post("/collectors/{loop_id}/schema/reject")
def reject_schema(loop_id: str):
    with closing(_db()) as conn:
        c = _collector(conn, loop_id)
        conn.execute("UPDATE collectors SET draft_schema = '', updated_at = ?, "
                     "schema_status = ? WHERE loop_id = ?",
                     (time.time(), "approved" if c["schema"] else "none", loop_id))
        conn.commit()
        return _collector(conn, loop_id)


@router.post("/collectors/{loop_id}/items")
def submit_items(loop_id: str, body: ItemsIn):
    if len(body.items) > 200:
        raise HTTPException(400, "send at most 200 items per call")
    with closing(_db()) as conn:
        res = add_items(conn, loop_id, body.items, body.dry_run)
    return {"results": res,
            "new": sum(1 for r in res if r["result"] == "new"),
            "dupe": sum(1 for r in res if r["result"] == "dupe"),
            "invalid": sum(1 for r in res if r["result"] == "invalid")}


@router.get("/collectors/{loop_id}/items")
def get_items(loop_id: str, q: str = "", status: str = "", limit: int = 100,
              offset: int = 0):
    with closing(_db()) as conn:
        _collector(conn, loop_id)
        return list_items(conn, loop_id, q, status, limit, offset)


@router.get("/collector-items")
def changed_items(since: float = 0, limit: int = 500):
    """Items changed after `since` (their `updated_at`), across every collector, oldest
    change first. What the sapidlabs.com mirror pulls; page by passing the last
    `updated_at` back as `since`."""
    with closing(_db()) as conn:
        rows = conn.execute("SELECT * FROM collector_items WHERE updated_at > ? "
                            "ORDER BY updated_at LIMIT ?",
                            (since, max(1, min(limit, 1000)))).fetchall()
        return [_item_row(r) for r in rows]


@router.get("/collector-items/{item_id}")
def get_item(item_id: str):
    with closing(_db()) as conn:
        r = conn.execute("SELECT * FROM collector_items WHERE id = ?",
                         (item_id,)).fetchone()
        if not r:
            raise HTTPException(404, "no such item")
        return _item_row(r)


@router.patch("/collector-items/{item_id}")
def update_item(item_id: str, body: ItemPatch):
    if body.by not in BY:
        raise HTTPException(400, "by must be one of %s" % ", ".join(BY))
    now = time.time()
    with closing(_db()) as conn:
        r = conn.execute("SELECT * FROM collector_items WHERE id = ?",
                         (item_id,)).fetchone()
        if not r:
            raise HTTPException(404, "no such item")
        if body.data is not None:
            c = _collector(conn, r["loop_id"])
            merged = {**json.loads(r["data"]), **body.data}
            try:
                item = validate_item(c["schema"], merged)
            except ValueError as e:
                raise HTTPException(400, str(e))
            key = dedupe_key(c["schema"], item)
            clash = conn.execute("SELECT id FROM collector_items WHERE loop_id = ? AND "
                                 "dkey = ? AND id != ?",
                                 (r["loop_id"], key, item_id)).fetchone()
            if clash:
                raise HTTPException(409, "that would duplicate item %s" % clash["id"])
            title, sub, url, deadline = _display(c["schema"], item)
            conn.execute("UPDATE collector_items SET data = ?, dkey = ?, title = ?, "
                         "subtitle = ?, url = ?, deadline = ?, updated_at = ? WHERE id = ?",
                         (json.dumps(item), key, title, sub, url, deadline, now, item_id))
            conn.execute("UPDATE collector_items_fts SET body = ? WHERE item_id = ?",
                         (_fts_body(item), item_id))
        if body.status is not None:
            if body.status not in STATUSES:
                raise HTTPException(400, "status must be one of %s" % ", ".join(STATUSES))
            conn.execute("UPDATE collector_items SET status = ?, status_by = ?, "
                         "status_at = ?, updated_at = ? WHERE id = ?",
                         (body.status, body.by, now, now, item_id))
        if body.note is not None:
            conn.execute("UPDATE collector_items SET note = ?, updated_at = ? WHERE id = ?",
                         (body.note.strip()[:1000], now, item_id))
        if body.seen:
            conn.execute("UPDATE collector_items SET seen_at = COALESCE(seen_at, ?) "
                         "WHERE id = ?", (now, item_id))
        conn.commit()
        return _item_row(conn.execute("SELECT * FROM collector_items WHERE id = ?",
                                      (item_id,)).fetchone())
