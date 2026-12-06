# Party's copy of the LLM gateway's shim (~/projects/gateway/gateway/shims), the same file:
# a Party chat on a Codex or Gemini plan runs it in place of `claude` (models.py, cli_for).
#!/usr/bin/env python3
"""`claude -p --output-format stream-json`, answered through Antigravity CLI.

Asked 2026-09-30: Gemini on his Google AI Pro plan as one more option in the model
selector. Gemini CLI stopped serving personal plans on 2026-06-18, and `agy` is the only
CLI a Pro plan still drives (see ~/.claude/technology/antigravity-cli.md).

A SHIM, NOT A SECOND HARNESS PATH. `_run_claude` launches this in place of `claude`, with
the same argv and the prompt on stdin, and it prints the same NDJSON Claude Code prints:
a `system`/init line carrying the session id, `assistant` messages with text and tool_use
blocks, `user` messages with tool_result blocks, and a final `result`. So everything
downstream -- `_harness_json`, `_session_from_stream`, `steps.record`, the context meter,
timeouts, the memory scope, Stop -- works on a Gemini turn without knowing it is one.

    agy event                                    what Claude Code would have printed
    init {conversation_id}                    -> system/init {session_id, model}
    step_update agent_response (text_delta)   -> assistant [text], once the step is DONE
    step_update tool ACTIVE {parameters}      -> assistant [tool_use]
    step_update tool DONE {output}            -> user [tool_result]
    result {status, response, usage}          -> result {is_error, result, usage}

What does not carry over, on purpose:
- `agy` reads AGENTS.md and GEMINI.md, never CLAUDE.md, and its `contextFileName`
  setting is not honoured (tried 2026-09-30). So a FRESH session gets the CLAUDE.md chain
  inlined above the prompt, @imports expanded, the way Claude Code would have loaded it.
  A resumed one already has it.
- `--append-system-prompt` is prepended to the prompt; agy has no system-prompt flag.
- `--mcp-config` / `--strict-mcp-config` / `--fork-session` are dropped. agy has its own
  MCP config and no fork.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

AGY = (os.environ.get("PARTY_AGY_BIN") or os.environ.get("GUS_AGY_BIN")) or str(Path.home() / ".local/bin/agy")

# Flags `_run_claude` passes that take a value, so the value is skipped with them.
VALUE_FLAGS = {"--output-format", "--resume", "--model", "--append-system-prompt",
               "--mcp-config", "--effort"}

# The families Gus offers. Resolved to the NEWEST slug `agy models` lists at run time,
# so a new Gemini needs no change here -- the same reason `claude --model opus` is an
# alias. Each family has its patterns in order of preference: the first that matches
# anything listed wins.
#
# ANTIGRAVITY'S LIST CHANGED SHAPE (seen 2026-12-03): it no longer has a Pro and a Flash,
# nor Claude or GPT-OSS. It lists ONE Gemini at four efforts (`gemini-4-hydrogen-high`,
# `-xhigh`, `-medium`, `-low`). So `pro` is the newest Gemini at high effort and `flash`
# the newest at low effort (the quick one), whatever the model between is called. With
# only the old patterns every Antigravity turn failed with "invalid model selection",
# because the fallback named a model that was gone. The fallbacks are what the list said
# that day; the Claude and GPT-OSS ones name models Antigravity has stopped serving and
# fail until it serves them again.
FAMILIES = {
    "pro": ((r"^gemini-(\d+(?:\.\d+)*)-pro-high$", r"^gemini-(\d+(?:\.\d+)*)-[a-z]+-high$"),
            "gemini-4-hydrogen-high"),
    "flash": ((r"^gemini-(\d+(?:\.\d+)*)-flash-high$", r"^gemini-(\d+(?:\.\d+)*)-[a-z]+-low$"),
              "gemini-4-hydrogen-low"),
    "claude-opus": ((r"^claude-opus-(\d+(?:-\d+)*)(?:-thinking)?$",),
                    "claude-opus-4-6-thinking"),
    "claude-sonnet": ((r"^claude-sonnet-(\d+(?:-\d+)*)(?:-thinking)?$",),
                      "claude-sonnet-4-6"),
    "gpt-oss": ((r"^gpt-oss-(\d+)b-medium$",), "gpt-oss-120b-medium"),
}
MODEL_CACHE = Path.home() / ".cache/gus/agy-models.txt"
MODEL_CACHE_TTL = 24 * 3600

# Claude Code's names for the tools the step list knows how to title, and the argument
# each title is read from. Anything not here keeps agy's own name and arguments.
TOOL_MAP = {
    "run_command": ("Bash", {"CommandLine": "command", "Cwd": "cwd"}),
    "view_file": ("Read", {"AbsolutePath": "file_path"}),
    "write_to_file": ("Write", {"TargetFile": "file_path", "CodeContent": "content"}),
    "replace_file_content": ("Edit", {"TargetFile": "file_path"}),
    "multi_replace_file_content": ("MultiEdit", {"TargetFile": "file_path"}),
    "grep_search": ("Grep", {"Query": "pattern", "SearchPath": "path"}),
    "find_by_name": ("Glob", {"Pattern": "pattern", "SearchDirectory": "path"}),
    "list_dir": ("LS", {"DirectoryPath": "path"}),
    "search_web": ("WebSearch", {"query": "query", "Query": "query"}),
    "read_url_content": ("WebFetch", {"Url": "url"}),
}


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def parse_args(argv: list[str]) -> dict:
    out = {"resume": None, "model": None, "append": None, "effort": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in VALUE_FLAGS and i + 1 < len(argv):
            v = argv[i + 1]
            if a == "--resume":
                out["resume"] = v
            elif a == "--model":
                out["model"] = v
            elif a == "--append-system-prompt":
                out["append"] = v
            elif a == "--effort":
                out["effort"] = v
            i += 2
            continue
        i += 1
    return out


def _listed_models() -> list[str]:
    try:
        if MODEL_CACHE.exists() and time.time() - MODEL_CACHE.stat().st_mtime < MODEL_CACHE_TTL:
            return MODEL_CACHE.read_text().split()
    except OSError:
        pass
    try:
        out = subprocess.run([AGY, "models"], capture_output=True, text=True,
                             timeout=60, stdin=subprocess.DEVNULL).stdout
    except Exception:  # noqa: BLE001 -- a failed listing falls back, never fails the turn
        return []
    slugs = [ln.split("\t")[0].strip() for ln in out.splitlines() if "\t" in ln]
    if slugs:
        try:
            MODEL_CACHE.parent.mkdir(parents=True, exist_ok=True)
            MODEL_CACHE.write_text("\n".join(slugs))
        except OSError:
            pass
    return slugs


def resolve_model(family: str | None) -> str:
    """A family ('pro', 'flash') to the newest matching slug; a slug passes through."""
    if not family:
        family = "pro"
    if family not in FAMILIES:
        return family
    patterns, fallback = FAMILIES[family]
    listed = _listed_models()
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
    best = None
    return best or fallback


# Claude Code's --effort levels to the efforts Antigravity lists a Gemini at (the slug's
# last part: gemini-4-hydrogen-low, -medium, -high, -xhigh).
AGY_EFFORTS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh"}


def with_effort(slug: str, effort: str | None) -> str:
    """The same Gemini at the asked effort, when Antigravity lists it; else as it was."""
    want = AGY_EFFORTS.get(effort or "")
    m = re.match(r"^(gemini-.+)-(low|medium|high|xhigh)$", slug or "")
    if not want or not m:
        return slug
    other = f"{m.group(1)}-{want}"
    listed = _listed_models()
    return other if not listed or other in listed else slug


_IMPORT = re.compile(r"^@(\S+)\s*$")


def _expand(path: Path, seen: set, depth: int = 0) -> str:
    """One memory file with its `@path` import lines replaced by the files they name."""
    try:
        real = path.resolve()
    except OSError:
        return ""
    if real in seen or depth > 4 or not real.is_file():
        return ""
    seen.add(real)
    try:
        text = real.read_text(errors="replace")
    except OSError:
        return ""
    lines = []
    for ln in text.splitlines():
        m = _IMPORT.match(ln.strip())
        if m:
            target = Path(os.path.expanduser(m.group(1)))
            if not target.is_absolute():
                target = real.parent / target
            lines.append(_expand(target, seen, depth + 1))
        else:
            lines.append(ln)
    return "\n".join(lines)


def claude_md_context(cwd: Path) -> str:
    """The CLAUDE.md files Claude Code would load for this directory, @imports expanded.

    The user's global file first, then every CLAUDE.md from the filesystem root down to
    the working directory -- Claude Code's own order, most general first.
    """
    seen: set = set()
    parts = []
    files = [Path.home() / ".claude/CLAUDE.md"]
    files += [d / "CLAUDE.md" for d in reversed([cwd, *cwd.parents])]
    for f in files:
        body = _expand(f, seen).strip()
        if body:
            parts.append("Contents of %s:\n\n%s" % (f, body))
    if not parts:
        return ""
    return ("<project-instructions>\nThese are the instructions a Claude Code session in "
            "this folder would have loaded. Follow them as your own; where they name a "
            "Claude-only tool, use your equivalent.\n\n" + "\n\n---\n\n".join(parts)
            + "\n</project-instructions>\n\n")


def usage_of(u: dict | None) -> dict:
    u = u or {}
    return {"input_tokens": int(u.get("input_tokens") or 0),
            "cache_read_input_tokens": int(u.get("cache_read_tokens") or 0),
            "output_tokens": int(u.get("output_tokens") or 0)}


def map_tool(name: str, params: dict) -> tuple[str, dict]:
    claude_name, keys = TOOL_MAP.get(name, (name, {}))
    inp = dict(params or {})
    for src, dst in keys.items():
        if src in inp:
            inp[dst] = inp[src]
    return claude_name, inp


def main() -> int:
    args = parse_args(sys.argv[1:])
    prompt = sys.stdin.read()
    if args["append"]:
        prompt = "<system-instructions>\n%s\n</system-instructions>\n\n%s" % (
            args["append"], prompt)
    if not args["resume"]:
        prompt = claude_md_context(Path.cwd()) + prompt
    slug = with_effort(resolve_model(args["model"]), args.get("effort"))

    cmd = [AGY, "--input-format", "stream-json", "--output-format", "stream-json",
           "--dangerously-skip-permissions", "--model", slug]
    if args["resume"]:
        cmd += ["--conversation", args["resume"]]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True, bufsize=1)
    except FileNotFoundError:
        emit({"type": "result", "subtype": "error", "is_error": True,
              "result": "agy is not installed at %s" % AGY, "session_id": ""})
        return 1
    proc.stdin.write(json.dumps({"event": "user", "message": {"content": prompt}}) + "\n")
    proc.stdin.close()

    sid = args["resume"] or ""
    texts: dict = {}          # step_index -> accumulated text of an agent_response
    opened: set = set()       # tool step indexes already announced as tool_use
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
        kind = ev.get("event")
        if kind == "init":
            sid = ev.get("conversation_id") or sid
            emit({"type": "system", "subtype": "init", "session_id": sid,
                  "model": (ev.get("init") or {}).get("model") or slug,
                  "cwd": (ev.get("init") or {}).get("cwd")})
        elif kind == "step_update":
            su = ev.get("step_update") or {}
            sid = su.get("conversation_id") or sid
            idx = su.get("step_index")
            stype, state = su.get("step_type"), su.get("state")
            if stype == "agent_response":
                texts[idx] = texts.get(idx, "") + (su.get("text_delta") or "")
                if state != "ACTIVE":
                    text = texts.pop(idx, "")
                    emit({"type": "assistant", "session_id": sid, "message": {
                        "role": "assistant", "model": slug,
                        "content": [{"type": "text", "text": text}] if text.strip() else [],
                        "usage": usage_of(su.get("usage"))}})
            elif stype == "tool":
                info = su.get("tool_info") or {}
                tid = "agy_%s_%s" % (sid[:8], idx)
                if idx not in opened:
                    opened.add(idx)
                    name, inp = map_tool(info.get("name") or su.get("tool_name") or "tool",
                                         info.get("parameters") or {})
                    emit({"type": "assistant", "session_id": sid, "message": {
                        "role": "assistant", "model": slug,
                        "content": [{"type": "tool_use", "id": tid, "name": name,
                                     "input": inp}]}})
                if state != "ACTIVE":
                    out = info.get("output")
                    emit({"type": "user", "session_id": sid, "message": {
                        "role": "user", "content": [{
                            "type": "tool_result", "tool_use_id": tid,
                            "content": out if isinstance(out, str)
                            else "" if out is None else json.dumps(out, default=str),
                            "is_error": state not in ("DONE", None)}]}})
        elif kind == "result":
            r = ev.get("result") or {}
            sid = r.get("conversation_id") or sid
            ok = r.get("status") == "SUCCESS"
            got_result = True
            emit({"type": "result", "subtype": "success" if ok else "error",
                  "is_error": not ok,
                  "result": r.get("response") if ok else (
                      r.get("error") or r.get("response") or r.get("status") or "failed"),
                  "session_id": sid, "num_turns": r.get("num_turns"),
                  "duration_ms": int(float(r.get("duration_seconds") or 0) * 1000),
                  "usage": usage_of(r.get("usage")), "model": slug})
    rc = proc.wait()
    if not got_result:
        emit({"type": "result", "subtype": "error", "is_error": True,
              "result": "agy exited %s without a result" % rc, "session_id": sid})
        return rc or 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
