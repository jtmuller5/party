#!/usr/bin/env python3
"""The `ask_user` tool, a tiny MCP server (stdio, JSON-RPC 2.0) that each chat turn runs.

`claude -p` has AskUserQuestion switched off ("AskUserQuestion is disabled for this
session", seen 2026-12-03), so a model in a Party chat had no way to ask a question with
answers to tap. This tool takes the same input. It does not wait for the answer: a turn
cannot sit for hours on a phone. It says the question is shown and the turn should end.
The chat runner (chats.py) reads the call from the stream and keeps the questions on the
reply, the app draws them as a card, and the answer comes back as the next message.

Standalone on purpose: run as a script by `claude`, in the project's folder, with no
import from the server.
"""
import json
import sys

TOOL = {
    "name": "ask_user",
    "description": (
        "Ask the user one to four questions, each with two to four answers to tap, shown as a "
        "card in the Party app on their phone. Use it whenever you need them to choose between "
        "options or decide something before you go on. They can always type their own answer "
        "instead. Calling it ENDS YOUR TURN: after it write one short line at most; their "
        "answers arrive as the next message."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string", "description": "The whole question, ending in a question mark."},
                        "header": {"type": "string", "description": "A word or two shown over it, at most 12 characters."},
                        "options": {
                            "type": "array",
                            "minItems": 2,
                            "maxItems": 4,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": {"type": "string", "description": "One to five words."},
                                    "description": {"type": "string", "description": "What choosing it means."},
                                },
                                "required": ["label"],
                            },
                        },
                        "multiSelect": {"type": "boolean", "description": "Several answers may be chosen."},
                    },
                    "required": ["question", "options"],
                },
            },
        },
        "required": ["questions"],
    },
}

SHOWN = ("The question is shown to the user as a card in Party. End your turn now, with one "
         "short line at most (the card already shows the questions): their answers arrive as the "
         "next message.")


def answer(req: dict):
    method = req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        return {"protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": {"name": "party", "version": "1"}}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if (req.get("params") or {}).get("name") != "ask_user":
            raise LookupError("no such tool")
        return {"content": [{"type": "text", "text": SHOWN}]}
    if method == "ping":
        return {}
    raise LookupError(f"method not found: {method}")


def main() -> None:
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if not isinstance(req, dict) or "id" not in req:
            continue  # a notification: nothing to answer
        try:
            reply = {"jsonrpc": "2.0", "id": req["id"], "result": answer(req)}
        except LookupError as e:
            reply = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": str(e)}}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
