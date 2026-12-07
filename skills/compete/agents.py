#!/usr/bin/env python3
"""Competitors on other vendors' agent CLIs, speaking Claude Code's stream-json.

    agents.py codex       --model <family|slug> --prompt-file <f> [--resume <id>] [--app <name>]
    agents.py antigravity --model <family|slug> --prompt-file <f> [--resume <id>] [--app <name>]

Runs that vendor's own headless agent in the current directory (the competitor's worktree),
on whatever plan its CLI is logged in with, and prints what `claude -p --output-format
stream-json --verbose` would have: a `system`/init line with the session id, `assistant`
messages with text and tool_use blocks, `user` messages with tool_result blocks, and a final
`result`. So the runner's log reading (final reply, errors, resume) and Party's live feed
work for these competitors unchanged.

- `codex` drives `codex exec --json` (the Codex CLI, ChatGPT plan login). Families `sol`,
  `astra`, `terra`, `luna` resolve to the newest `gpt-<version>-<family>` in Codex's model
  cache. Tools unrestricted, no sandbox: the worktree is the competitor's own. Resume is
  `codex exec resume <thread id>`.
- `antigravity` drives `agy` (Antigravity CLI, Google plan login) with stream-json on stdin
  and stdout. `pro` is the newest Gemini at high effort and `flash` the newest at low, from
  `agy models`. Resume is `--conversation <id>`.

Each run's tokens are reported to an LLM gateway's `POST /usage/report` (COMPETE_GATEWAY,
default http://127.0.0.1:8180) under `--app`, since these CLIs never pass through its door.
The prompt comes from a file (deleted once read): prompts run past what argv should carry.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

GATEWAY = os.environ.get("COMPETE_GATEWAY", "http://127.0.0.1:8180").rstrip("/")
RAW = None   # --raw-log: every line the CLI printed, as it printed it


def binary(name: str, env: str) -> str:
    return os.environ.get(env) or shutil.which(name) or str(Path.home() / ".local/bin" / name)


def emit(o: dict) -> None:
    sys.stdout.write(json.dumps(o) + "\n")
    sys.stdout.flush()


def report(app: str, model: str, usage: dict, secs: float, ok: bool, error: str = "") -> None:
    if not app:
        return
    body = {"app": app, "model": model, "prompt_tokens": int(usage.get("input_tokens", 0)) + int(usage.get("cache_read_input_tokens", 0)),
            "completion_tokens": int(usage.get("output_tokens", 0)), "cached_tokens": int(usage.get("cache_read_input_tokens", 0)),
            "secs": round(secs, 1)}
    if not ok:
        body.update(status="error", error=(error or "failed")[:300])
    try:
        req = urllib.request.Request(GATEWAY + "/usage/report", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:  # noqa: BLE001 -- no gateway: the run still counts
        pass


# --- Codex ---------------------------------------------------------------------------------------

CODEX_FAMILIES = {"astra": "gpt-6-astra", "sol": "gpt-6.1-sol", "luna": "gpt-6-luna", "terra": "gpt-6.1-terra"}


def codex_model(family: str) -> str:
    if family not in CODEX_FAMILIES:
        return family
    best, best_v = None, ()
    try:
        data = json.loads((Path.home() / ".codex/models_cache.json").read_text())
        models = data.get("models") if isinstance(data, dict) else data
    except (OSError, ValueError):
        models = []
    for m in models or []:
        slug = (m or {}).get("slug") or ""
        if (m or {}).get("visibility") == "hide":
            continue
        hit = re.match(r"^gpt-(\d+(?:\.\d+)*)-%s$" % re.escape(family), slug)
        if hit:
            v = tuple(int(x) for x in hit.group(1).split("."))
            if v > best_v:
                best, best_v = slug, v
    return best or CODEX_FAMILIES[family]


def codex_tool(item: dict) -> tuple[str, dict]:
    kind = item.get("type") or "tool"
    if kind == "command_execution":
        cmd = item.get("command") or ""
        m = re.match(r"^/bin/(?:ba)?sh -lc (?:'(.*)'|(.*))$", cmd, re.S)   # Codex wraps every command
        return "Bash", {"command": (m.group(1) or m.group(2)) if m else cmd}
    if kind == "file_change":
        changes = item.get("changes") or []
        first = changes[0].get("path") if changes and isinstance(changes[0], dict) else ""
        return "Edit", {"file_path": first or ""}
    if kind == "web_search":
        return "WebSearch", {"query": item.get("query") or ""}
    if kind == "mcp_tool_call":
        return f"mcp__{item.get('server') or 'mcp'}__{item.get('tool') or 'tool'}", item.get("arguments") or {}
    return kind, {k: v for k, v in item.items() if k not in ("id", "type", "status")}


def codex_result(item: dict) -> tuple[str, bool]:
    if item.get("type") == "command_execution":
        return item.get("aggregated_output") or "", item.get("exit_code") not in (0, None)
    if item.get("type") == "mcp_tool_call":
        return json.dumps(item.get("result") or item.get("error") or "", default=str), bool(item.get("error"))
    return "", item.get("status") == "failed"


def run_codex(model: str, prompt: str, resume: str, app: str) -> int:
    slug = codex_model(model)
    cmd = [binary("codex", "COMPETE_CODEX_BIN"), "exec"] + (["resume"] if resume else [])
    cmd += ["--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", "-m", slug]
    cmd += ([resume] if resume else []) + ["-"]
    started = time.time()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        emit({"type": "result", "subtype": "error", "is_error": True, "result": f"codex is not installed ({cmd[0]})", "session_id": ""})
        return 1
    proc.stdin.write(prompt)
    proc.stdin.close()
    sid, last_text, error, opened, done = resume or "", "", "", set(), False
    usage: dict = {}
    for line in proc.stdout:
        if RAW:
            RAW.write(line)
        line = line.strip()
        try:
            ev = json.loads(line) if line.startswith("{") else None
        except ValueError:
            ev = None
        if ev is None:
            if line:
                sys.stdout.write(line + "\n")   # the raw line, for the log
            continue
        kind = ev.get("type")
        if kind == "thread.started":
            sid = ev.get("thread_id") or sid
            emit({"type": "system", "subtype": "init", "session_id": sid, "model": slug, "cwd": os.getcwd()})
        elif kind in ("item.started", "item.completed"):
            item = ev.get("item") or {}
            itype, iid = item.get("type"), item.get("id") or ""
            stamp = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            if itype == "agent_message":
                if kind == "item.completed" and (item.get("text") or "").strip():
                    last_text = item["text"]
                    emit({"type": "assistant", "session_id": sid, **stamp, "message": {
                        "id": f"codex-{iid}", "role": "assistant", "model": slug, "content": [{"type": "text", "text": item["text"]}]}})
            elif itype == "reasoning" or itype == "todo_list":
                continue
            elif itype == "error":
                error = item.get("message") or error
            else:
                tid = f"codex_{sid[:8]}_{iid}"
                if iid not in opened:
                    opened.add(iid)
                    name, inp = codex_tool(item)
                    emit({"type": "assistant", "session_id": sid, **stamp, "message": {
                        "id": f"codex-{iid}", "role": "assistant", "model": slug,
                        "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
                if kind == "item.completed":
                    out, bad = codex_result(item)
                    emit({"type": "user", "session_id": sid, **stamp, "message": {"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": tid, "content": out, "is_error": bad}]}})
        elif kind == "turn.completed":
            u = ev.get("usage") or {}
            cached = int(u.get("cached_input_tokens") or 0)
            usage = {"input_tokens": max(int(u.get("input_tokens") or 0) - cached, 0),
                     "cache_read_input_tokens": cached, "output_tokens": int(u.get("output_tokens") or 0)}
            done = True
            emit({"type": "result", "subtype": "success", "is_error": False, "result": last_text,
                  "session_id": sid, "usage": usage, "model": slug})
        elif kind == "turn.failed":
            done = True
            msg = ((ev.get("error") or {}).get("message")) or error or "turn failed"
            emit({"type": "result", "subtype": "error", "is_error": True, "result": msg, "session_id": sid})
            error = msg
        elif kind == "error":
            error = ev.get("message") or error
    rc = proc.wait()
    if not done:
        error = error or f"codex exited {rc} without a result"
        emit({"type": "result", "subtype": "error", "is_error": True, "result": error, "session_id": sid})
    report(app, f"codex:{model}", usage, time.time() - started, done and not error, error)
    return 0 if done and not error else (rc or 1)


# --- Antigravity ---------------------------------------------------------------------------------

AGY_FAMILIES = {
    "pro": ((r"^gemini-(\d+(?:\.\d+)*)-pro-high$", r"^gemini-(\d+(?:\.\d+)*)-[a-z]+-high$"), "gemini-4-hydrogen-high"),
    "flash": ((r"^gemini-(\d+(?:\.\d+)*)-flash-high$", r"^gemini-(\d+(?:\.\d+)*)-[a-z]+-low$"), "gemini-4-hydrogen-low"),
}
AGY_TOOLS = {
    "run_command": ("Bash", {"CommandLine": "command"}),
    "view_file": ("Read", {"AbsolutePath": "file_path"}),
    "write_to_file": ("Write", {"TargetFile": "file_path"}),
    "write_file": ("Write", {"TargetFile": "file_path", "path": "file_path"}),
    "replace_file_content": ("Edit", {"TargetFile": "file_path"}),
    "multi_replace_file_content": ("Edit", {"TargetFile": "file_path"}),
    "list_dir": ("Glob", {"DirectoryPath": "path"}),
    "grep_search": ("Grep", {"Query": "pattern"}),
}


def agy_listed(agy: str) -> list[str]:
    cache = Path.home() / ".cache/compete/agy-models.txt"
    try:
        if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
            return cache.read_text().split()
    except OSError:
        pass
    try:
        out = subprocess.run([agy, "models"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL).stdout
    except Exception:  # noqa: BLE001
        return []
    slugs = [ln.split("\t")[0].strip() for ln in out.splitlines() if "\t" in ln]
    if slugs:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text("\n".join(slugs))
        except OSError:
            pass
    return slugs


def agy_model(agy: str, family: str) -> str:
    if family not in AGY_FAMILIES:
        return family
    patterns, fallback = AGY_FAMILIES[family]
    listed = agy_listed(agy)
    for pattern in patterns:
        best, best_v = None, ()
        for slug in listed:
            m = re.match(pattern, slug)
            if m:
                v = tuple(int(x) for x in re.split(r"[.-]", m.group(1)))
                if v > best_v:
                    best, best_v = slug, v
        if best:
            return best
    return fallback


def run_antigravity(model: str, prompt: str, resume: str, app: str, dirs: list[str] = ()) -> int:
    agy = binary("agy", "COMPETE_AGY_BIN")
    slug = agy_model(agy, model)
    cmd = [agy, "--input-format", "stream-json", "--output-format", "stream-json",
           "--dangerously-skip-permissions", "--model", slug, "--print-timeout", "0"]
    if resume:
        cmd += ["--conversation", resume]
    for d in dirs:
        cmd += ["--add-dir", d]
    started = time.time()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        emit({"type": "result", "subtype": "error", "is_error": True, "result": f"agy is not installed ({agy})", "session_id": ""})
        return 1
    proc.stdin.write(json.dumps({"event": "user", "message": {"content": prompt}}) + "\n")
    proc.stdin.close()
    sid, texts, opened, done, ok, error = resume or "", {}, set(), False, False, ""
    usage: dict = {}
    for line in proc.stdout:
        if RAW:
            RAW.write(line)
        line = line.strip()
        try:
            ev = json.loads(line) if line.startswith("{") else None
        except ValueError:
            ev = None
        if ev is None:
            if line:
                sys.stdout.write(line + "\n")
            continue
        kind = ev.get("event")
        stamp = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if kind == "init":
            sid = ev.get("conversation_id") or sid
            emit({"type": "system", "subtype": "init", "session_id": sid, "model": slug, "cwd": os.getcwd()})
        elif kind == "step_update":
            su = ev.get("step_update") or {}
            sid = su.get("conversation_id") or sid
            idx, stype, state = su.get("step_index"), su.get("step_type"), su.get("state")
            if stype == "agent_response":
                texts[idx] = texts.get(idx, "") + (su.get("text_delta") or "")
                if state != "ACTIVE":
                    text = texts.pop(idx, "")
                    if text.strip():
                        emit({"type": "assistant", "session_id": sid, **stamp, "message": {
                            "id": f"agy-{idx}", "role": "assistant", "model": slug, "content": [{"type": "text", "text": text}]}})
            elif stype == "tool":
                info = su.get("tool_info") or {}
                tid = f"agy_{sid[:8]}_{idx}"
                if idx not in opened:
                    opened.add(idx)
                    name, keys = AGY_TOOLS.get(info.get("name") or "tool", (info.get("name") or "tool", {}))
                    inp = dict(info.get("parameters") or {})
                    for src, dst in keys.items():
                        if src in inp:
                            inp[dst] = inp[src]
                    emit({"type": "assistant", "session_id": sid, **stamp, "message": {
                        "id": f"agy-{idx}", "role": "assistant", "model": slug,
                        "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
                if state != "ACTIVE":
                    out = info.get("output")
                    emit({"type": "user", "session_id": sid, **stamp, "message": {"role": "user", "content": [{
                        "type": "tool_result", "tool_use_id": tid,
                        "content": out if isinstance(out, str) else "" if out is None else json.dumps(out, default=str),
                        "is_error": state not in ("DONE", None)}]}})
        elif kind == "result":
            r = ev.get("result") or {}
            sid = r.get("conversation_id") or sid
            ok = r.get("status") == "SUCCESS"
            done = True
            u = r.get("usage") or {}
            usage = {"input_tokens": int(u.get("input_tokens") or 0), "cache_read_input_tokens": int(u.get("cache_read_tokens") or 0),
                     "output_tokens": int(u.get("output_tokens") or 0)}
            error = "" if ok else (r.get("error") or r.get("response") or r.get("status") or "failed")
            emit({"type": "result", "subtype": "success" if ok else "error", "is_error": not ok,
                  "result": r.get("response") if ok else error, "session_id": sid, "usage": usage, "model": slug})
    rc = proc.wait()
    if not done:
        error = f"agy exited {rc} without a result"
        emit({"type": "result", "subtype": "error", "is_error": True, "result": error, "session_id": sid})
    report(app, f"gemini:{model}", usage, time.time() - started, done and ok, error)
    return 0 if done and ok else (rc or 1)


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("codex", "antigravity"):
        sys.exit(__doc__)
    opts = {"--model": "", "--prompt-file": "", "--resume": "", "--app": "", "--raw-log": ""}
    dirs: list[str] = []
    i = 1
    while i < len(argv):
        if argv[i] == "--add-dir" and i + 1 < len(argv):
            dirs.append(argv[i + 1])
            i += 2
        elif argv[i] in opts and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            i += 1
    prompt = ""
    if opts["--prompt-file"]:
        p = Path(opts["--prompt-file"])
        prompt = p.read_text()
        try:
            p.unlink()
        except OSError:
            pass
    else:
        prompt = sys.stdin.read()
    global RAW
    if opts["--raw-log"]:
        RAW = open(opts["--raw-log"], "a", buffering=1)
    model = opts["--model"] or ("sol" if argv[0] == "codex" else "pro")
    if argv[0] == "codex":
        return run_codex(model, prompt, opts["--resume"], opts["--app"])
    return run_antigravity(model, prompt, opts["--resume"], opts["--app"], dirs)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
