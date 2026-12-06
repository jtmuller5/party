"""party-hook: tell the Party server what this Claude Code session is doing.

Register it for SessionStart, UserPromptSubmit, Stop, Notification and SessionEnd in
`~/.claude/settings.json` (see the README). It reads the hook's JSON on stdin and posts it
to `POST /agents/hook` with what only this machine can see: its hostname, the git branch,
the session's name and Remote Control link (from Claude Code's `~/.claude/sessions/`), and
on Stop the last thing the assistant said and the PR and issue links in the turn.

IT NEVER GETS IN CLAUDE CODE'S WAY: it prints nothing, always exits 0, and gives up on the
server after 1.5 seconds.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from . import client

TIMEOUT = 1.5
TAIL = 400_000
LINK = re.compile(
    r"https://(?:github\.com/[\w.-]+/[\w.-]+/(?:pull|issues)/\d+"
    r"|gitlab\.com/[\w./-]+/-/(?:merge_requests|issues)/\d+"
    r"|[\w-]+\.atlassian\.net/browse/[A-Z][A-Z0-9]+-\d+"
    r"|linear\.app/[\w-]+/issue/[A-Z][A-Z0-9]+-\d+)")


def branch(cwd: str) -> str:
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
                             capture_output=True, text=True, timeout=0.5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def label(url: str) -> str:
    m = re.search(r"/(?:pull|merge_requests)/(\d+)$", url)
    if m:
        return f"PR #{m.group(1)} {url.split('/')[4] if 'github.com' in url else ''}".strip()
    m = re.search(r"/issues/(\d+)$", url)
    if m:
        return f"issue #{m.group(1)}"
    return url.rsplit("/", 1)[-1]


def _tail(path: str) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - TAIL))
            return f.read().decode("utf-8", "replace").splitlines()[1:]
    except OSError:
        return []


def last_turn(path: str) -> tuple[str, list[dict]]:
    """The last assistant text, one line, and the links in the turn since the last prompt."""
    entries = []
    for line in _tail(path):
        try:
            e = json.loads(line)
            if isinstance(e, dict):
                entries.append(e)
        except ValueError:
            pass
    start = 0
    for i, e in enumerate(entries):
        content = (e.get("message") or {}).get("content")
        typed = isinstance(content, str) or (isinstance(content, list) and any(
            isinstance(c, dict) and c.get("type") == "text" for c in content))
        if e.get("type") == "user" and typed and not e.get("isMeta"):
            start = i
    text, links = "", []
    for e in entries[start:]:
        msg = e.get("message") or {}
        links += [u for u in LINK.findall(json.dumps(msg)) if u not in links]
        if e.get("type") == "assistant" and isinstance(msg.get("content"), list):
            said = " ".join(c.get("text", "") for c in msg["content"]
                            if isinstance(c, dict) and c.get("type") == "text").strip()
            if said:
                text = said
    text = re.sub(r"\s+", " ", re.sub(r"[*`#>|]", "", text)).strip()
    return text[:300], [{"url": u, "label": label(u)} for u in links]


def first_prompt(path: str, limit: int = 60) -> str:
    """What the person first asked, cut to a title: what the Claude app shows for a session
    until it is renamed. Read from the top of the transcript, a few hundred lines at most."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(400), f):
                if '"user"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                content = (e.get("message") or {}).get("content")
                if isinstance(content, list):
                    content = " ".join(c.get("text", "") for c in content
                                       if isinstance(c, dict) and c.get("type") == "text")
                if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain") or not isinstance(content, str):
                    continue
                text = re.sub(r"\s+", " ", content).strip()
                if not text or text.startswith("<"):  # a command wrapper or a reminder, not a prompt
                    continue
                return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
    except OSError:
        pass
    return ""


def identity(session_id: str, transcript: str = "") -> dict:
    """The session's name in Claude Code and where it came from (user, ai, derived), and
    its Remote Control link (`bridge`), which a headless `claude -p` run never has."""
    s = client.session_file(session_id)
    out = {"name": s.get("name") or "", "name_source": s.get("nameSource") or "",
           "attended": bool(s.get("bridgeSessionId")), "bridge": s.get("bridgeSessionId") or ""}
    if out["name_source"] != "user" and transcript:
        for line in reversed(_tail(transcript)):
            if '"ai-title"' in line[:80]:
                try:
                    title = json.loads(line).get("aiTitle")
                except ValueError:
                    continue
                if title:
                    out["name"], out["name_source"] = title, "ai"
                    break
        if out["name_source"] != "ai":
            # Claude Code's own name for an unnamed session is the user and two letters
            # ("joemuller-8c"), which says nothing in a list (2026-12-03). The first
            # prompt does, and is what the Claude app shows. Still "derived": a name the
            # person or Claude gives later replaces it.
            asked = first_prompt(transcript)
            if asked:
                out["name"], out["name_source"] = asked, "derived"
    return out


def build(event: dict) -> dict:
    cwd = event.get("cwd") or os.getcwd()
    name = event.get("hook_event_name") or ""
    body = {"session_id": event.get("session_id") or "", "hook_event_name": name, "cwd": cwd,
            "machine": client.machine(), "message": event.get("message") or "",
            "notification_type": event.get("notification_type") or "",
            "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "cli"}
    if name in ("SessionStart", "Stop"):
        body["branch"] = branch(cwd)
    transcript = event.get("transcript_path") or ""
    if name == "Stop" and transcript:
        body["last_text"], body["links"] = last_turn(transcript)
    body.update(identity(body["session_id"], transcript))
    return body


def run(stdin) -> None:
    try:
        event = json.load(stdin)
    except ValueError:
        return
    if not isinstance(event, dict) or not event.get("session_id"):
        return
    body = build(event)
    try:
        client.remember(body["session_id"], body["cwd"])
    except OSError:
        pass
    client.call("POST", "/agents/hook", body, timeout=TIMEOUT)


def main() -> None:
    try:
        sys.stdout = open(os.devnull, "w")  # nothing this prints may reach Claude Code
        run(sys.stdin)
    except BaseException:  # noqa: BLE001 -- never fail the session
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
