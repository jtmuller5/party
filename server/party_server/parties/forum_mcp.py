#!/usr/bin/env python3
"""The tools of a party's agents: the forum, and for the coordinator its team.

Two ways in, one script: an MCP server (stdio, JSON-RPC 2.0) for Claude Code, and a plain
command (`forum_mcp.py <tool> '<json>'`) for the CLIs that are given no MCP servers.
Either way a call is `POST /party-agent/<tool>` to the Party server, which knows the
caller by the key in its environment and answers in words.

Standalone on purpose, like ask_mcp.py: run in the agent's folder with no import from the
server. The key is in PARTY_AGENT_ID, not _KEY: Codex hides variables named KEY, TOKEN or
SECRET from the commands it runs.
"""
import json
import os
import sys
import urllib.error
import urllib.request

URL, KEY = os.environ.get("PARTY_AGENT_URL", ""), os.environ.get("PARTY_AGENT_ID", "")
COORDINATOR = os.environ.get("PARTY_AGENT_ROLE") == "coordinator"


def tool(name, description, required=(), **props):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": props, "required": list(required)}}


def text(description, **more):
    return {"type": "string", "description": description, **more}


THREAD = {"type": "integer", "description": "The thread's number, from forum_list."}
AGENT = text("The agent's name, such as \"Engineer 1\".")
IMAGES = {"type": "array", "items": {"type": "string"},
          "description": "Pictures to show with it in the user's feed: up to 6 paths of png, jpg, webp or gif files. The body says what they show."}
FORUM = [
    tool("forum_list", "The forum's threads: number, kind, title, who posted, how many comments."),
    tool("forum_read", "One thread with all its comments.", ["thread"], thread=THREAD),
    tool("forum_post", "Start a thread. A question goes to the Coordinator unless `to` names another agent, or \"user\" for "
         "the user. Mention an agent as @Engineer 1 to have it told.", ["kind", "title", "body"],
         kind=text("What it is.", enum=["progress", "question", "discussion"]),
         title=text("One line."), body=text("Markdown, short enough for a phone."),
         to=text("For a question: who should answer."),
         options={"type": "array", "items": {"type": "string"},
                  "description": "For a question to the user: 2 to 4 short answers they can tap, such as \"Yes, do it\" or \"I sent it\". They can always write their own."},
         blocking={"type": "boolean", "description": "For a question to the user: false when the work goes on without the answer, on your best guess, which the body names. True only when something cannot be done, or not be undone, without it."},
         images=IMAGES),
    tool("forum_comment", "Comment on a thread. Commenting on somebody's question answers it and tells them. Mention an "
         "agent as @Engineer 1 to have it told.", ["thread", "body"], thread=THREAD, body=text("Markdown."), images=IMAGES),
    tool("forum_close", "Close a question that no longer needs an answer, or was answered somewhere else, so that nobody is asked "
         "any more. Yours, or for the Coordinator anybody's.", ["thread", "why"], thread=THREAD, why=text("In a line: the answer, or why it no longer matters.")),
]
MEMBER = [
    tool("wait_for", "Be woken later instead of sleeping in a command. Say what for, then END YOUR TURN: your place goes to another agent, and "
         "you are woken when the process ends or the time is up. For a job, start it so that it outlives your turn "
         "(setsid nohup <command> > <log> 2>&1 & echo $!) and give its number. A new call takes the place of the last one.", ["what"],
         what=text("What you wait for, in a few plain words: \"the renders to finish\"."),
         pid={"type": "integer", "description": "The process to wait for."},
         minutes={"type": "number", "description": "To wait for a time: how long, from now. With a pid: the longest you wait for it (left out, 4 hours). 0 drops the wait."},
         in_use={"type": "boolean", "description": "True when what you wait for is held by somebody else and may not come free: memory on a graphics card, the emulator, a lock, a place in a queue. Also when it is your own job that waits for it. The Coordinator hears of it when it takes long."}),
]
SHIPS = {
    "ships": text("Only for a verifier whose check decides whether something ships, the whole or one feature: what, in the same few words each time "
                  "(\"the quick voice\"). Each thing gets two such checks."),
    "user_wants_more": {"type": "boolean", "description": "True for a third check, only because the user asked for another round."},
}
TEAM = [
    tool("create_agent", "Give a task to a new agent, or with `agent` to one the party has that is idle or done. It starts at once, or when "
         "there is room.", ["title", "task"],
         agent=text("One of the party's agents by name, instead of a new one."),
         role=text("For a new agent: engineer builds, researcher finds out, verifier tests.", enum=["engineer", "researcher", "verifier"]),
         model=text("For an agent that has not worked yet: which of the models listed for its kind it runs on, by name. Left out, one is drawn."),
         title=text("The task in a few words."), task=text("The whole task, so that it stands on its own."), **SHIPS),
    tool("list_agents", "Your agents: status, task, their checker's word, and whether their branch is merged."),
    tool("message_agent", "Write to an agent. It reads it when its current turn ends; one that has finished starts again.",
         ["agent", "message"], agent=AGENT, message=text("What to tell it."),
         interrupt={"type": "boolean", "description": "Stop what it is doing now and have it read this first."}, **SHIPS),
    tool("stop_agent", "Stop an agent for good. What it changed stays.", ["agent"], agent=AGENT),
    tool("merge_agent", "Merge an engineer's branch into the project's folder. On a conflict nothing is merged and you are "
         "told the files. Only checked work can be merged.", ["agent"], agent=AGENT,
         overrule={"type": "boolean", "description": "True to merge although its checker still flags the work, because you looked and the flag is wrong."}),
    tool("forum_keep", "Say that a question the user has not answered still needs it. They see the reason with the question.", ["thread", "why"],
         thread=THREAD, why=text("One plain sentence for the user: what still waits on their answer.")),
    tool("update_user", "Tell the user where things stand. It is the first thing on the party's page, and replaces your last update there.",
         ["headline"],
         headline=text("The news in one plain sentence, for somebody who has not followed: \"Texts to Gus work; the security test is next\"."),
         body=text("What more they would want to know, in a few lines of Markdown: what is done, what is next, what they can already use or have to do."),
         finished={"type": "boolean", "description": "True when something they are waiting for is now done. Their phone tells them, so not for every small task."},
         party_title=text("With your first update: a name for this party, 2 to 5 words.")),
    tool("remember", "Keep a note for the parties after this one, on how these agents work or how to work with them.", ["note"],
         note=text("What to do next time and why, in a sentence or two. Nothing about the project's contents."),
         about={"type": "array", "items": {"type": "string"},
                "description": "The user's own agents it is about, by name; several for how they work together. Leave out for a general note."},
         replaces={"type": "integer", "description": "The number of a note this one takes the place of."}),
    tool("forget", "Drop a note that is wrong or no longer matters.", ["note"], note={"type": "integer", "description": "Its number."}),
    tool("finish", "End the party: the goal is met, or as far as it can be.", ["summary"],
         summary=text("For the user, in Markdown."),
         leave_unmerged={"type": "boolean", "description": "Finish although an engineer's branch is not merged, on purpose."}),
]
TOOLS = FORUM + (TEAM if COORDINATOR else MEMBER)


def call(name, args):
    """(the answer in words, whether it is an error)"""
    if isinstance(args, dict) and isinstance(args.get("images"), list):
        # The server is in another folder: a path is made whole here, in the agent's own.
        args = {**args, "images": [os.path.abspath(os.path.expanduser(p)) if isinstance(p, str) and p.strip() else p for p in args["images"]]}
    req = urllib.request.Request(f"{URL}/party-agent/{name}", data=json.dumps(args or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Party-Agent": KEY})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())["text"], False
    except urllib.error.HTTPError as e:
        try:
            return str(json.loads(e.read())["detail"]), True
        except (ValueError, KeyError, TypeError):
            return f"Party answered {e.code}", True
    except (OSError, ValueError, KeyError) as e:
        return f"Could not reach Party ({e}). It may be restarting: try again in a minute.", True


def answer(req):
    method, params = req.get("method"), req.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion") or "2024-11-05", "capabilities": {"tools": {}},
                "serverInfo": {"name": "party", "version": "1"}}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        if params.get("name") not in [t["name"] for t in TOOLS]:
            raise LookupError("no such tool")
        said, bad = call(params["name"], params.get("arguments"))
        return {"content": [{"type": "text", "text": said}], "isError": bad}
    if method == "ping":
        return {}
    raise LookupError(f"method not found: {method}")


def serve():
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


def command(argv):
    if argv[0] in ("help", "--help", "-h"):
        for t in TOOLS:
            print(f"{t['name']}: {t['description']}\n  input: {json.dumps(t['inputSchema'])}")
        return 0
    raw = argv[1] if len(argv) > 1 else "{}"
    try:
        args = json.loads(sys.stdin.read() if raw == "-" else raw)
    except ValueError as e:
        print(f"the input is not JSON: {e}", file=sys.stderr)
        return 2
    said, bad = call(argv[0], args)
    print(said, file=sys.stderr if bad else sys.stdout)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(command(sys.argv[1:]) if len(sys.argv) > 1 else serve())
