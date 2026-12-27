#!/usr/bin/env python3
"""A stand-in for `claude -p --output-format stream-json --verbose`.

Prints notices around a stream-json turn, like the real one does. The prompt decides:
`sleep N` waits N seconds mid-turn, `fail` exits 1 with no result, `error` reports an
is_error result. Every run is logged as one JSON line to $FAKE_CLAUDE_LOG, and two runs on
one session at once are logged as "concurrent".
"""
import json
import os
import re
import sys
import time
import uuid

argv = sys.argv[1:]
resume = argv[argv.index("--resume") + 1] if "--resume" in argv else None
sid = resume or str(uuid.uuid4())

if "--remote-control" in argv:
    # The live session a chat is opened as (handoff.py): it says its link and stays up.
    # What is "typed in the Claude app" the test writes into the transcript itself.
    with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "event": "remote", "session_id": sid, "cwd": os.getcwd()}) + "\n")
    print("Remote Control: https://claude.ai/code/session_fake" + sid[:8].replace("-", ""), flush=True)
    time.sleep(600)
    sys.exit(0)
prompt = sys.stdin.read()
# A loop's prompt is long and says "fail" and "error" in passing: FAKE_CLAUDE_PLAIN
# makes only `FAKE:` words count (FAKE:fail, FAKE:error, FAKE:sleep N).
trigger = (" ".join(w[5:] for w in prompt.split() if w.startswith("FAKE:"))
           if os.environ.get("FAKE_CLAUDE_PLAIN") else prompt)
log = os.environ.get("FAKE_CLAUDE_LOG")
lock_dir = os.environ.get("FAKE_CLAUDE_LOCKS", "/tmp")
lock = os.path.join(lock_dir, f"fake-claude-{sid}.lock")
concurrent = os.path.exists(lock)
open(lock, "w").close()


def role_of_party():
    """coordinator, member or checker, for an agent of a party (parties/); else ''."""
    if "--system-prompt" in argv:
        return "checker"
    said = argv[argv.index("--append-system-prompt") + 1] if "--append-system-prompt" in argv else ""
    return "coordinator" if "You are the Coordinator of a party" in said else "member" if "in a party: a team" in said else ""


def out(obj):
    print(obj if isinstance(obj, str) else json.dumps(obj), flush=True)


def record(**kw):
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"argv": argv, "prompt": prompt, "session_id": sid,
                                "concurrent": concurrent, "cwd": os.getcwd(),
                                "env": {k: v for k, v in os.environ.items()
                                        if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_MAX"))},
                                "party": {k: v for k, v in os.environ.items() if k in ("PARTY_CHAT_ID", "PARTY_PROJECT_ID", "PARTY_LOOP_ID", "PARTY_AGENT_ID", "PARTY_AGENT_ROLE")},
                                **kw}) + "\n")


try:
    record(event="start", t=time.time())
    out("Warning: claude.ai connectors are unavailable when an API key is set")
    out('[claude-code:unrecognized_model] {"model": "fake", "session_id": "not-this-one"}')
    out({"notice": "a JSON object that is not part of the stream"})
    out({"type": "system", "subtype": "init", "session_id": sid, "cwd": os.getcwd()})
    # `script:name` prints the events of <locks>/name.json; the turn after an interruption
    # prints after.json instead, when there is one.
    script = re.search(r"script:(\w+)", trigger)
    script = script.group(1) if script else ""
    if ("Party stopped you" in prompt or "Party stopped your turn" in prompt) and os.path.exists(
            os.path.join(lock_dir, "after.json")):
        script = "after"
    special = script or any(x in trigger or x in prompt for x in
                  ("repeat", "parallel", "changing-poll", "edit-between", "context-error", "retry-error", "api-recover", "long-output",
                   "Party stopped"))
    if not special:
        out({"type": "assistant", "session_id": sid, "message": {"content": [
            {"type": "thinking", "thinking": "Let me look around."},
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls -la"}}]}})
        out({"type": "user", "session_id": sid, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "README.md"}]}})
    if script:
        for item in json.load(open(os.path.join(lock_dir, script + ".json"))):
            if "sleep" in item:
                time.sleep(item["sleep"])
            elif "gate" in item:
                while not os.path.exists(os.path.join(lock_dir, item["gate"])):
                    time.sleep(0.02)
            else:
                out(item)
    elif "repeat" in trigger or "Party stopped you because" in prompt or "Party stopped your turn" in prompt:
        for n in range(12):
            out({"type": "assistant", "session_id": sid, "message": {"content": [
                {"type": "tool_use", "id": f"repeat-{n}", "name": "Bash", "input": {"command": "printf same"}}]}})
            out({"type": "user", "session_id": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"repeat-{n}", "content": "same result"}]}})
    if "parallel" in trigger:   # two calls in one message: two events with one message id
        for n in range(int(re.search(r"parallel:(\d+)", trigger).group(1))):
            for half in "ab":
                out({"type": "assistant", "session_id": sid, "message": {"id": f"msg-{n}", "content": [
                    {"type": "tool_use", "id": f"{half}-{n}", "name": "Read", "input": {"file_path": half}}]}})
                out({"type": "user", "session_id": sid, "message": {"content": [
                    {"type": "tool_result", "tool_use_id": f"{half}-{n}", "content": half}]}})
    if "changing-poll" in trigger:
        for n in range(5):
            out({"type": "assistant", "session_id": sid, "message": {"content": [
                {"type": "tool_use", "id": f"poll-{n}", "name": "Bash", "input": {"command": "poll"}}]}})
            out({"type": "user", "session_id": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"poll-{n}", "content": f"poll result {n}"}]}})
    if "edit-between" in trigger:
        for n in range(3):
            out({"type": "assistant", "session_id": sid, "message": {"content": [
                {"type": "tool_use", "id": f"same-{n}", "name": "Bash", "input": {"command": "printf same"}}]}})
            out({"type": "user", "session_id": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"same-{n}", "content": "same result"}]}})
            out({"type": "assistant", "session_id": sid, "message": {"content": [
                {"type": "tool_use", "id": f"edit-{n}", "name": "Edit", "input": {"file_path": "a.txt", "old_string": "a", "new_string": "b"}}]}})
            out({"type": "user", "session_id": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"edit-{n}", "content": "edited"}]}})
    def retrying(n):
        out({"type": "system", "subtype": "api_retry", "attempt": n, "max_retries": 10, "retry_delay_ms": 1,
             "error_status": 502, "error": "server_error", "session_id": sid})

    if "api-recover" in trigger:   # every retry used, and the last one works
        for n in range(1, 11):
            retrying(n)
    if "context-error" in trigger or "retry-error" in trigger:
        # What claude 2.1.355 prints when its requests are refused to the end.
        context = "context-error" in trigger
        for n in range(1, 11):
            retrying(n)
        text = ("Prompt is too long \u00b7 this conversation is a single exchange" if context
                else "API Error: 502 upstream down")
        out({"type": "assistant", "session_id": sid, "message": {"model": "<synthetic>", "content": [
            {"type": "text", "text": text}]}})
        out({"type": "result", "subtype": "success", "is_error": True, "result": text, "session_id": sid,
             "terminal_reason": "prompt_too_long" if context else "api_error"})
        sys.exit(1)
    if "long-output" in trigger:
        out({"type": "assistant", "session_id": sid, "message": {"content": [
            {"type": "tool_use", "id": "long-1", "name": "Bash", "input": {"command": "long job"}}]}})
        for n in range(20):
            out({"type": "assistant", "session_id": sid, "message": {"content": [
                {"type": "text", "text": f"output {n}"}]}})
            time.sleep(0.01)
    m = re.search(r"sleep:?\s*([\d.]+)", trigger)
    if m:
        time.sleep(float(m.group(1)))
    if "fail" in trigger:
        print("boom: something broke", file=sys.stderr, flush=True)
        sys.exit(1)
    if "ask me" in prompt:
        # Party's ask_user tool (ask_mcp.py), with the list sent as a JSON string, as the
        # real model sometimes does.
        out({"type": "assistant", "session_id": sid, "message": {"content": [
            {"type": "tool_use", "id": "t2", "name": "mcp__party__ask_user", "input": {"questions": json.dumps([
                {"question": "Which colour?", "header": "Colour", "options": [
                    {"label": "Red", "description": "Warm"}, {"label": "Blue"}]}])}}]}})
    reply = "" if "ask me" in prompt else f"echo: {prompt}"
    # A party's agent holds its turn until the test lets it go: one file
    # <FAKE_CLAUDE_PARTY>/<role>-<n> is one turn's reply, taken by whoever renames it first.
    turns = os.environ.get("FAKE_CLAUDE_PARTY")
    if turns and role_of_party():
        reply = None
        while reply is None:
            for name in sorted(n for n in os.listdir(turns) if n.startswith(role_of_party() + "-")):
                taken = os.path.join(turns, f"taken-{os.getpid()}-{name}")
                try:
                    os.rename(os.path.join(turns, name), taken)
                except OSError:
                    continue
                reply = open(taken).read()
                break
            time.sleep(0.03)
    # Like the real one, keep a transcript in <claude dir>/projects/<folder>/<id>.jsonl.
    home = os.environ.get("FAKE_CLAUDE_HOME")
    if home:
        folder = os.path.join(home, "projects", re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, sid + ".jsonl"), "a") as f:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
            f.write(json.dumps({"type": "user", "timestamp": stamp, "message": {"content": prompt}}) + "\n")
            f.write(json.dumps({"type": "assistant", "timestamp": stamp,
                                "message": {"content": [{"type": "text", "text": reply}]}}) + "\n")
    out({"type": "assistant", "session_id": sid, "message": {"content": [
        {"type": "text", "text": reply}]}})
    out({"type": "result", "subtype": "error_during_execution" if "error" in trigger else "success",
         "is_error": "error" in trigger, "result": reply, "session_id": sid,
         "usage": {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 100,
                   "output_tokens": 7}})
    out("Notice: a line after the result")
    record(event="end", t=time.time())
finally:
    if not concurrent:
        try:
            os.remove(lock)
        except OSError:
            pass
