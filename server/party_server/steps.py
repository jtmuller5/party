"""Reading `claude -p --output-format stream-json --verbose` output.

STDOUT IS NOT ONLY JSON. Claude Code prints notices on stdout too, before and after the
stream (a connectors warning, `[claude-code:unrecognized_model] {...}`), and one of them is
itself a JSON object. So: read line by line, ignore every line that does not parse as a
JSON object, and take the reply only from a `{"type": "result"}` line.

`steps_of` turns one event into the trail a person watches: a row per tool call, thinking
block and text block. It never raises; a missing step is cosmetic, a lost turn is not.
"""
from __future__ import annotations

import json
from typing import Optional

SUMMARY_MAX = 200
SAID_MAX = 4000   # what was said on the way is read whole, between the tool calls

# The argument that says what a tool call is ABOUT.
HEADLINE = {
    "Bash": ("command",), "Read": ("file_path",), "Write": ("file_path",),
    "Edit": ("file_path",), "MultiEdit": ("file_path",), "NotebookEdit": ("notebook_path",),
    "Glob": ("pattern",), "Grep": ("pattern",), "WebFetch": ("url",), "WebSearch": ("query",),
    "Task": ("description",), "Agent": ("description",), "Skill": ("skill",), "TodoWrite": (),
}


def one_line(s: str, n: int = SUMMARY_MAX) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def parse_line(line: str) -> Optional[dict]:
    """A JSON object, or None for a notice, a blank line or anything else."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def headline(name: str, inp) -> str:
    if name == ASK_TOOL:
        qs = questions_of(inp)
        return one_line(qs[0]["question"]) if qs else "A question"
    if not isinstance(inp, dict):
        return one_line(str(inp))
    for key in HEADLINE.get(name, ()):
        if inp.get(key):
            return one_line(str(inp[key]))
    for v in inp.values():  # an unknown tool (an MCP server's): its first short string
        if isinstance(v, str) and 0 < len(v) <= 120:
            return one_line(v)
    return ""


ASK_TOOL = "mcp__party__ask_user"


def questions_of(inp) -> list[dict]:
    """The questions in an ask_user call's input, cleaned; [] when there are none. The model
    sometimes sends the list as a JSON string inside the input (seen 2026-12-03)."""
    qs = inp.get("questions") if isinstance(inp, dict) else None
    if isinstance(qs, str):
        try:
            qs = json.loads(qs)
        except ValueError:
            return []
    out = []
    for q in qs if isinstance(qs, list) else []:
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            continue
        opts = [{"label": str(o["label"])[:100],
                 **({"description": str(o["description"])[:300]} if o.get("description") else {})}
                for o in q.get("options") or [] if isinstance(o, dict) and o.get("label")]
        if not opts:
            continue
        out.append({"question": q["question"][:500],
                    **({"header": str(q["header"])[:30]} if q.get("header") else {}),
                    "options": opts[:6],
                    **({"multiSelect": True} if q.get("multiSelect") else {})})
    return out[:4]


def steps_of(event: dict) -> list[dict]:
    """[{kind, name, summary, tool_id}] for an assistant event; [] for anything else."""
    try:
        if event.get("type") != "assistant":
            return []
        content = (event.get("message") or {}).get("content")
        if not isinstance(content, list):
            return []
        out = []
        for b in content:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text" and (b.get("text") or "").strip():
                out.append({"kind": "text", "name": "", "summary": b["text"].strip()[:SAID_MAX], "tool_id": ""})
            elif t == "thinking" and (b.get("thinking") or "").strip():
                out.append({"kind": "thinking", "name": "", "summary": one_line(b["thinking"]),
                            "tool_id": ""})
            elif t == "tool_use":
                name = b.get("name") or "tool"
                out.append({"kind": "tool", "name": name,
                            "summary": headline(name, b.get("input") or {}),
                            "tool_id": b.get("id") or ""})
        return out
    except Exception:  # noqa: BLE001
        return []
