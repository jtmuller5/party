"""The half of loop databases that runs ON THE LOOP'S MACHINE (see loop_dbs.py).

Sent over ssh (or local bash) as the program text on stdin, `python3 - <op> <b64 json>`,
standing in the run directory, so it reads and writes the files where the loop's runs
will. Standard library only: it runs on chonky, the Sparks and the Mac alike. Prints one
JSON object; exits 0 even for a refusal ({"error": ...}), non-zero only when Python
itself failed.

A database is two files in .party/loops/<slug>/db/:
  <name>.schema.json   {"name", "format", "description", "key": [fields],
                        "fields": [{"name", "type", "required", "description",
                                    "options"}]}
  <name>.<ext>         the items: .csv, .json (an array), .jsonl or .sqlite (table items)
Every item also gets `added_at` (UTC ISO time), which is not part of the schema.
"""
import base64
import csv
import datetime as dt
import io
import json
import os
import re
import sqlite3
import sys

FORMATS = {"csv": ".csv", "json": ".json", "jsonl": ".jsonl", "sqlite": ".sqlite"}
TYPES = ("text", "number", "integer", "boolean", "date", "datetime", "url", "list",
         "choice")
ADDED = "added_at"
LIST_SEP = " | "


def die(msg):
    print(json.dumps({"error": msg}))
    sys.exit(0)


def paths(folder, name):
    schema = os.path.join(folder, name + ".schema.json")
    return schema


def load_schema(folder, name):
    p = paths(folder, name)
    if not os.path.isfile(p):
        die("no database called %s" % name)
    with open(p) as f:
        return json.load(f)


def data_path(folder, schema):
    return os.path.join(folder, schema["name"] + FORMATS[schema["format"]])


def columns(schema):
    return [f["name"] for f in schema["fields"]] + [ADDED]


# ---------------------------------------------------------------- values

def coerce(field, value):
    """The value as its type, or raise ValueError with a reason."""
    t = field.get("type", "text")
    if value is None or value == "":
        return None
    if t == "text":
        return str(value)
    if t == "number":
        return float(value)
    if t == "integer":
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("not a whole number")
        return int(value)
    if t == "boolean":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("true", "yes", "1", "y"):
            return True
        if s in ("false", "no", "0", "n"):
            return False
        raise ValueError("not true or false")
    if t == "date":
        return dt.date.fromisoformat(str(value)[:10]).isoformat()
    if t == "datetime":
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).isoformat()
    if t == "url":
        s = str(value).strip()
        if not re.match(r"^https?://\S+$", s):
            raise ValueError("not a web address")
        return s
    if t == "list":
        if isinstance(value, str):
            value = [v.strip() for v in re.split(r"\s*\|\s*|\n", value) if v.strip()]
        if not isinstance(value, list):
            raise ValueError("not a list")
        return [str(v) for v in value]
    if t == "choice":
        s = str(value)
        options = field.get("options") or []
        if options and s not in options:
            raise ValueError("not one of %s" % ", ".join(options))
        return s
    return value


def dkey(schema, item):
    parts = []
    for k in schema.get("key") or []:
        v = item.get(k)
        v = " ".join(v) if isinstance(v, list) else str(v if v is not None else "")
        parts.append(re.sub(r"[\W_]+", " ", v.lower()).strip())
    return "\x1f".join(parts)


# ---------------------------------------------------------------- read and write

def read_items(folder, schema):
    p = data_path(folder, schema)
    if not os.path.exists(p):
        return []
    fmt = schema["format"]
    types = {f["name"]: f.get("type") for f in schema["fields"]}
    if fmt == "csv":
        with open(p, newline="") as f:
            rows = list(csv.DictReader(f))
        out = []
        for r in rows:
            item = {}
            for k, v in r.items():
                if k is None:
                    continue
                if v == "":
                    item[k] = None
                elif types.get(k) == "list":
                    item[k] = [x for x in v.split(LIST_SEP) if x]
                elif types.get(k) in ("number", "integer", "boolean"):
                    try:
                        item[k] = coerce({"type": types[k]}, v)
                    except ValueError:
                        item[k] = v
                else:
                    item[k] = v
            out.append(item)
        return out
    if fmt == "json":
        with open(p) as f:
            text = f.read().strip()
        return json.loads(text) if text else []
    if fmt == "jsonl":
        with open(p) as f:
            return [json.loads(line) for line in f if line.strip()]
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM items ORDER BY rowid").fetchall()
    except sqlite3.OperationalError:
        rows = []
    conn.close()
    out = []
    for r in rows:
        item = dict(r)
        for k, t in types.items():
            if t == "list" and isinstance(item.get(k), str):
                try:
                    item[k] = json.loads(item[k])
                except ValueError:
                    pass
            if t == "boolean" and item.get(k) is not None:
                item[k] = bool(item[k])
        out.append(item)
    return out


_SQL = {"number": "REAL", "integer": "INTEGER", "boolean": "INTEGER"}


def write_items(folder, schema, items):
    """Write the whole database in its format (used for create, schema changes and
    every add except JSON Lines, which appends)."""
    p = data_path(folder, schema)
    fmt = schema["format"]
    cols = columns(schema)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow({k: (LIST_SEP.join(v) if isinstance(v, list) else
                            "" if v is None else v) for k, v in it.items()})
        data = buf.getvalue()
    elif fmt == "json":
        data = json.dumps(items, indent=2, ensure_ascii=False) + "\n"
    elif fmt == "jsonl":
        data = "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items)
    else:
        tmp = p + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        conn = sqlite3.connect(tmp)
        types = {f["name"]: f.get("type") for f in schema["fields"]}
        conn.execute("CREATE TABLE items (%s)" % ", ".join(
            '"%s" %s' % (c, _SQL.get(types.get(c), "TEXT")) for c in cols))
        conn.executemany(
            "INSERT INTO items (%s) VALUES (%s)" % (
                ", ".join('"%s"' % c for c in cols), ", ".join("?" for _ in cols)),
            [[json.dumps(it.get(c)) if isinstance(it.get(c), list) else it.get(c)
              for c in cols] for it in items])
        conn.commit()
        conn.close()
        os.replace(tmp, p)
        return
    tmp = p + ".tmp"
    with open(tmp, "w", newline="") as f:
        f.write(data)
    os.replace(tmp, p)


def summary(folder, schema):
    p = data_path(folder, schema)
    return {**schema, "file": os.path.relpath(p),
            "schema_file": os.path.relpath(paths(folder, schema["name"])),
            "count": len(read_items(folder, schema)),
            "size": os.path.getsize(p) if os.path.exists(p) else 0}


# ---------------------------------------------------------------- operations

def op_list(folder, arg):
    out = []
    if os.path.isdir(folder):
        for fn in sorted(os.listdir(folder)):
            if fn.endswith(".schema.json"):
                try:
                    with open(os.path.join(folder, fn)) as f:
                        out.append(summary(folder, json.load(f)))
                except (OSError, ValueError) as exc:
                    out.append({"name": fn[:-12], "error": str(exc)})
    return {"databases": out}


def op_save(folder, arg):
    """Create a database, or change its schema (the server has validated the shape).
    An existing one is rewritten in the new shape: new fields empty, removed ones gone
    (from CSV and SQLite; JSON keeps what it held)."""
    schema = arg["schema"]
    os.makedirs(folder, exist_ok=True)
    p = paths(folder, schema["name"])
    existing = None
    if os.path.isfile(p):
        if arg.get("create"):
            die("there is already a database called %s" % schema["name"])
        with open(p) as f:
            existing = json.load(f)
        if existing["format"] != schema["format"]:
            die("a database cannot change format; make a new one")
    elif not arg.get("create"):
        die("no database called %s" % schema["name"])
    items = read_items(folder, existing) if existing else []
    if existing and items and existing.get("key") != schema.get("key"):
        die("the key cannot change once there are items")
    with open(p + ".tmp", "w") as f:
        json.dump(schema, f, indent=2)
        f.write("\n")
    os.replace(p + ".tmp", p)
    write_items(folder, schema, items)
    return summary(folder, schema)


def op_drop(folder, arg):
    schema = load_schema(folder, arg["name"])
    for p in (data_path(folder, schema), paths(folder, schema["name"])):
        if os.path.exists(p):
            os.remove(p)
    return {"ok": True}


def op_items(folder, arg):
    schema = load_schema(folder, arg["name"])
    items = read_items(folder, schema)
    q = (arg.get("q") or "").lower().strip()
    if q:
        items = [it for it in items
                 if q in json.dumps(it, ensure_ascii=False).lower()]
    total = len(items)
    items = list(reversed(items))  # newest first
    off, lim = int(arg.get("offset") or 0), int(arg.get("limit") or 100)
    return {"schema": schema, "total": total, "items": items[off:off + lim]}


def op_add(folder, arg):
    """Validate each item against the schema, skip duplicates by key, and save the new
    ones. Answers per item: added, duplicate or invalid (with why)."""
    schema = load_schema(folder, arg["name"])
    fields = {f["name"]: f for f in schema["fields"]}
    items = read_items(folder, schema)
    seen = {dkey(schema, it) for it in items} if schema.get("key") else set()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    results, new = [], []
    for raw in arg.get("items") or []:
        if not isinstance(raw, dict):
            results.append({"status": "invalid", "why": "not an object"})
            continue
        item, problems = {}, []
        for name, field in fields.items():
            try:
                item[name] = coerce(field, raw.get(name))
            except (ValueError, TypeError) as exc:
                problems.append("%s: %s" % (name, exc))
                continue
            if field.get("required") and item[name] in (None, [], ""):
                problems.append("%s is required" % name)
        extra = sorted(set(raw) - set(fields) - {ADDED})
        if problems:
            results.append({"status": "invalid", "why": "; ".join(problems)})
            continue
        k = dkey(schema, item) if schema.get("key") else None
        if k is not None and k in seen:
            results.append({"status": "duplicate", "key": k.replace("\x1f", " / ")})
            continue
        item[ADDED] = now
        if k is not None:
            seen.add(k)
        new.append(item)
        r = {"status": "added"}
        if extra:
            r["ignored_fields"] = extra
        results.append(r)
    if new and not arg.get("dry_run"):
        if schema["format"] == "jsonl":
            with open(data_path(folder, schema), "a") as f:
                for it in new:
                    f.write(json.dumps(it, ensure_ascii=False) + "\n")
        else:
            write_items(folder, schema, items + new)
    return {"added": len(new), "results": results,
            "count": len(items) + (0 if arg.get("dry_run") else len(new))}


def _find(schema, items, match):
    """Index of the item whose `match` fields equal (as text) the given values: the key
    fields where the schema has a key, else whichever fields the caller sends."""
    names = schema.get("key") or list(match)
    if not names or any(n not in match for n in names):
        raise ValueError("name the item by %s" % ", ".join(names or ["its fields"]))
    want = {n: str(match[n]).strip().casefold() for n in names}
    for i, it in enumerate(items):
        if all(str(it.get(n) if it.get(n) is not None else "").strip().casefold() == v
               for n, v in want.items()):
            return i
    return -1


def op_get(folder, arg):
    """One item, by its key (item actions start from one)."""
    schema = load_schema(folder, arg["name"])
    items = read_items(folder, schema)
    i = _find(schema, items, arg.get("match") or {})
    return {"schema": schema, "item": items[i] if i >= 0 else None}


def op_update(folder, arg):
    """Change fields of one item, found by its key. The key fields cannot change; each
    new value is checked like an added one. Answers the item as saved."""
    schema = load_schema(folder, arg["name"])
    fields = {f["name"]: f for f in schema["fields"]}
    items = read_items(folder, schema)
    i = _find(schema, items, arg.get("match") or {})
    if i < 0:
        return {"error": "no such item"}
    changes = arg.get("set") or {}
    unknown = sorted(set(changes) - set(fields))
    if unknown:
        return {"error": "no such field: %s" % ", ".join(unknown)}
    if set(changes) & set(schema.get("key") or []):
        return {"error": "the key fields cannot change"}
    item, problems = dict(items[i]), []
    for name, value in changes.items():
        try:
            item[name] = coerce(fields[name], value)
        except (ValueError, TypeError) as exc:
            problems.append("%s: %s" % (name, exc))
        else:
            if fields[name].get("required") and item[name] in (None, [], ""):
                problems.append("%s is required" % name)
    if problems:
        return {"error": "; ".join(problems)}
    items[i] = item
    write_items(folder, schema, items)
    return {"item": item}


def op_export(folder, arg):
    """The database as a file: `original` is the data file itself (base64, since SQLite
    is binary); csv, json and jsonl are written from its items, oldest first, with
    `added_at` last."""
    schema = load_schema(folder, arg["name"])
    as_ = arg.get("as") or "original"
    if as_ == "original" or as_ == schema["format"]:
        p = data_path(folder, schema)
        data = open(p, "rb").read() if os.path.exists(p) else b""
        if not data and schema["format"] != "sqlite":
            # A database never written to: write its empty form so the file opens.
            write_items(folder, schema, [])
            data = open(p, "rb").read() if os.path.exists(p) else b""
        return {"filename": os.path.basename(p), "format": schema["format"],
                "b64": base64.b64encode(data).decode()}
    if as_ not in ("csv", "json", "jsonl"):
        die("export as csv, json, jsonl or original")
    items = read_items(folder, schema)
    cols = columns(schema)
    if as_ == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow({k: (LIST_SEP.join(map(str, v)) if isinstance(v, list) else
                            "" if v is None else v) for k, v in it.items()})
        text = buf.getvalue()
    elif as_ == "json":
        text = json.dumps([{c: it.get(c) for c in cols} for it in items],
                          indent=2, ensure_ascii=False) + "\n"
    else:
        text = "".join(json.dumps({c: it.get(c) for c in cols}, ensure_ascii=False)
                       + "\n" for it in items)
    return {"filename": schema["name"] + FORMATS[as_], "format": as_,
            "b64": base64.b64encode(text.encode()).decode()}


OPS = {"list": op_list, "save": op_save, "drop": op_drop, "items": op_items,
       "add": op_add, "export": op_export, "get": op_get, "update": op_update}


def main():
    op = sys.argv[1]
    arg = json.loads(base64.b64decode(sys.argv[2]).decode()) if len(sys.argv) > 2 else {}
    try:
        out = OPS[op](arg["folder"], arg)
    except ValueError as exc:  # a caller's mistake (_find), said plainly
        out = {"error": str(exc)}
    print(json.dumps(out, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
