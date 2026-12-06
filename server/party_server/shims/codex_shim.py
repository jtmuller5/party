# Party's copy of the LLM gateway's shim (~/projects/gateway/gateway/shims), the same file:
# a Party chat on a Codex or Gemini plan runs it in place of `claude` (models.py, cli_for).
#!/usr/bin/env python3
"""`claude -p --output-format stream-json`, answered by OpenAI's Codex CLI.

Asked 2026-09-30: his Codex plan in the model selector, the same way Antigravity is.
Codex runs on a ChatGPT login, not an API key, so pointing `claude` at OpenAI through a
proxy would mean using that login outside its own client. This drives `codex exec`, the
way OpenAI intends, and prints Claude Code's stream -- the same contract as
`agy_shim.py`, whose argv parsing and CLAUDE.md inlining it shares.

    codex event                                  what Claude Code would have printed
    thread.started {thread_id}                -> system/init {session_id}
    item.completed agent_message              -> assistant [text]
    item.completed reasoning                  -> assistant [thinking]
    item.started  command_execution etc.      -> assistant [tool_use]
    item.completed command_execution etc.     -> user [tool_result]
    turn.completed {usage}                    -> result {usage}, text = last agent_message
    turn.failed / error                       -> result {is_error}

Codex reads AGENTS.md, not CLAUDE.md, so a fresh session gets the CLAUDE.md chain inlined
(agy_shim.claude_md_context). Resumes use `codex exec resume <id>`.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from agy_shim import claude_md_context, emit, parse_args

CODEX = (os.environ.get("PARTY_CODEX_BIN") or os.environ.get("GUS_CODEX_BIN")) or str(Path.home() / ".local/bin/codex")
MODELS_CACHE = Path.home() / ".codex/models_cache.json"

# Families to the newest listed slug, read from Codex's own model cache (no process, no
# network). The fallbacks are what it listed on 2026-09-30.
FAMILIES = {
    "astra": "gpt-6-astra",
    "sol": "gpt-6.1-sol",
    "luna": "gpt-6-luna",
    "terra": "gpt-6.1-terra",
}
# Claude Code's --effort levels to Codex's reasoning efforts ('' leaves Codex's default).
EFFORTS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "max"}


def resolve_model(family: str | None) -> str | None:
    """A family to the newest `gpt-<version>-<family>` slug; None = the CLI's default."""
    if not family:
        return None
    if family not in FAMILIES:
        return family
    best, best_v = None, ()
    try:
        data = json.loads(MODELS_CACHE.read_text())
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
    return best or FAMILIES[family]


def tool_of(item: dict) -> tuple[str, dict]:
    """A Codex item as a Claude Code tool name and input, for the step list's titles."""
    kind = item.get("type") or "tool"
    if kind == "command_execution":
        cmd = item.get("command") or ""
        # Codex wraps every command in `/bin/bash -lc '...'`; the inner command is what
        # a person wants to read.
        m = re.match(r"^/bin/(?:ba)?sh -lc (?:'(.*)'|(.*))$", cmd, re.S)
        return "Bash", {"command": (m.group(1) or m.group(2)) if m else cmd}
    if kind == "file_change":
        changes = item.get("changes") or []
        first = changes[0].get("path") if changes and isinstance(changes[0], dict) else ""
        return "Edit", {"file_path": first or "", "changes": changes}
    if kind == "web_search":
        return "WebSearch", {"query": item.get("query") or ""}
    if kind == "mcp_tool_call":
        return ("mcp__%s__%s" % (item.get("server") or "mcp", item.get("tool") or "tool"),
                item.get("arguments") or {})
    return kind, {k: v for k, v in item.items() if k not in ("id", "type", "status")}


def result_of(item: dict) -> tuple[str, bool]:
    kind = item.get("type")
    if kind == "command_execution":
        code = item.get("exit_code")
        return item.get("aggregated_output") or "", code not in (0, None)
    if kind == "mcp_tool_call":
        return json.dumps(item.get("result") or item.get("error") or "", default=str), \
            bool(item.get("error"))
    return "", item.get("status") == "failed"


def usage_of(u: dict | None) -> dict:
    u = u or {}
    cached = int(u.get("cached_input_tokens") or 0)
    return {"input_tokens": max(int(u.get("input_tokens") or 0) - cached, 0),
            "cache_read_input_tokens": cached,
            "output_tokens": int(u.get("output_tokens") or 0)}


def main() -> int:
    args = parse_args(sys.argv[1:])
    prompt = sys.stdin.read()
    if args["append"]:
        prompt = "<system-instructions>\n%s\n</system-instructions>\n\n%s" % (
            args["append"], prompt)
    if not args["resume"]:
        prompt = claude_md_context(Path.cwd()) + prompt
    slug = resolve_model(args["model"])

    cmd = [CODEX, "exec"]
    if args["resume"]:
        cmd += ["resume"]
    # Tools unrestricted and no sandbox, the same choice every Claude turn in Gus makes.
    cmd += ["--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox"]
    if slug:
        cmd += ["-m", slug]
    if EFFORTS.get(args.get("effort") or ""):
        cmd += ["-c", 'model_reasoning_effort="%s"' % EFFORTS[args["effort"]]]
    if args["resume"]:
        cmd += [args["resume"]]
    cmd += ["-"]
    stderr_file = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=stderr_file, text=True, bufsize=1)
    except FileNotFoundError:
        stderr_file.close()
        emit({"type": "result", "subtype": "error", "is_error": True,
              "result": "codex is not installed at %s" % CODEX, "session_id": ""})
        return 1
    proc.stdin.write(prompt)
    proc.stdin.close()

    sid = args["resume"] or ""
    model = slug or "codex"
    last_text = ""
    error = ""
    opened: set = set()
    got_result = False
    for line in proc.stdout:
        line = line.strip()
        if not line.startswith("{"):
            if line:
                sys.stderr.write(line + "\n")
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            sys.stderr.write(line + "\n")
            continue
        kind = ev.get("type")
        if kind == "thread.started":
            sid = ev.get("thread_id") or sid
            emit({"type": "system", "subtype": "init", "session_id": sid, "model": model,
                  "cwd": os.getcwd()})
        elif kind in ("item.started", "item.completed"):
            item = ev.get("item") or {}
            itype, iid = item.get("type"), item.get("id") or ""
            if itype == "agent_message":
                if kind == "item.completed" and (item.get("text") or "").strip():
                    last_text = item["text"]
                    emit({"type": "assistant", "session_id": sid, "message": {
                        "role": "assistant", "model": model,
                        "content": [{"type": "text", "text": item["text"]}]}})
            elif itype == "reasoning":
                if kind == "item.completed" and (item.get("text") or "").strip():
                    emit({"type": "assistant", "session_id": sid, "message": {
                        "role": "assistant", "model": model,
                        "content": [{"type": "thinking", "thinking": item["text"]}]}})
            elif itype == "error":
                error = item.get("message") or error
            elif itype == "todo_list":
                continue
            else:
                tid = "codex_%s_%s" % (sid[:8], iid)
                if iid not in opened:
                    opened.add(iid)
                    name, inp = tool_of(item)
                    emit({"type": "assistant", "session_id": sid, "message": {
                        "role": "assistant", "model": model,
                        "content": [{"type": "tool_use", "id": tid, "name": name,
                                     "input": inp}]}})
                if kind == "item.completed":
                    out, bad = result_of(item)
                    emit({"type": "user", "session_id": sid, "message": {
                        "role": "user", "content": [{
                            "type": "tool_result", "tool_use_id": tid,
                            "content": out, "is_error": bad}]}})
        elif kind == "turn.completed":
            got_result = True
            u = usage_of(ev.get("usage"))
            # The context meter reads the last assistant message's usage.
            emit({"type": "assistant", "session_id": sid, "message": {
                "role": "assistant", "model": model, "content": [], "usage": u}})
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": last_text, "session_id": sid, "usage": u, "model": model})
        elif kind == "turn.failed":
            got_result = True
            msg = ((ev.get("error") or {}).get("message")) or error or "turn failed"
            emit({"type": "result", "subtype": "error", "is_error": True,
                  "result": msg, "session_id": sid})
        elif kind == "error":
            error = ev.get("message") or error
    rc = proc.wait()
    stderr_file.seek(0, os.SEEK_END)
    stderr_file.seek(max(0, stderr_file.tell() - 4096))
    stderr = stderr_file.read().decode("utf-8", errors="replace").strip()
    stderr_file.close()
    if stderr:
        sys.stderr.write(stderr + "\n")
    if not got_result:
        emit({"type": "result", "subtype": "error", "is_error": True,
              "result": error or (stderr.splitlines()[-1] if stderr else "")
                        or "codex exited %s without a result" % rc,
              "session_id": sid})
        return rc or 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
