#!/usr/bin/env python3
"""Making a cron job by describing it.

Asked 2026-10-23: create a cron job from a prompt on the Cron tab. The form there
wants a finished command, and the hard part of a job is the script behind it.

THE AGENT IS AN ORDINARY CHAT, built the way the old "add by talking" chats were (data_entry.py, gone 2026-11-21):
the chat stays a `user` chat in the General project, and every turn carries a system
prompt holding the cron-job skill (`.claude/skills/cron-job/SKILL.md`). The agent then
writes the script and registers it with `POST /cron` like anyone else, so there is no
second way of making a job. The user watches it work in the chat, and answers there if it has
to ask him something.

The skill is read from disk on every turn, so an edit to it reaches the next message
without a restart. `--resume` restores the conversation, not the flags, which is why the
prompt goes on every turn and not only the first.
"""
import pathlib
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

_db = None
_create_chat = None
_queue = None
_home_project_id = None

SKILL = (pathlib.Path(__file__).resolve().parent.parent
         / ".claude" / "skills" / "cron-job" / "SKILL.md")
TITLE = "New cron job"

PROMPT = """The user opened this chat from the Cron tab in the Party app to make a new cron job. \
His first message describes what he wants watched or run. Your job is to build it: write \
the script, run it by hand on both paths, register it with Party, run it once through Party, \
and tell him what you made.

What he sends may be dictated. Read it for what he meant.

- Act. Work out what you can from his words and the machine. Ask one short question only \
when you cannot pick a sensible rule or schedule yourself, and save nothing until he answers.
- If a job like it already exists (`GET /cron`), say so and offer to change that one instead.
- If what he describes needs a model's judgement on every run, it is a loop, not a cron \
job. Say so and stop.
- Finish with: the job's name, its schedule in words, the exact rule that alerts, when it \
next runs, and where the script is.

The skill below is how a Party cron job is built. Follow it.

---

{skill}
"""


class ComposeIn(BaseModel):
    prompt: str


def configure(db, create_chat, queue_message, home_project_id):
    global _db, _create_chat, _queue, _home_project_id
    _db, _create_chat = db, create_chat
    _queue, _home_project_id = queue_message, home_project_id


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS cron_chats (
        chat_id TEXT PRIMARY KEY
    );
    """)
    conn.commit()


def prompt() -> str:
    return PROMPT.format(skill=SKILL.read_text())


def prompt_for_chat(chat_id: str) -> str | None:
    """The prompt if `chat_id` is one of these chats, else None. Never raises: a missing
    table or a missing skill must cost this feature, not every chat's turn."""
    try:
        with closing(_db()) as conn:
            row = conn.execute("SELECT 1 FROM cron_chats WHERE chat_id = ?",
                               (chat_id,)).fetchone()
        return prompt() if row else None
    except Exception:  # noqa: BLE001 -- see the docstring
        return None


@router.post("/cron/compose")
def compose(body: ComposeIn):
    """Start the chat that builds a job from the user's description, and send it the
    description. Returns the chat, which the app opens."""
    text = (body.prompt or "").strip()
    if not text:
        raise HTTPException(400, "Say what the job should do.")
    with closing(_db()) as conn:
        home = _home_project_id(conn)
    chat = _create_chat(home, TITLE)
    with closing(_db()) as conn:
        conn.execute("INSERT OR REPLACE INTO cron_chats (chat_id) VALUES (?)",
                     (chat["id"],))
        conn.commit()
    _queue(chat["id"], text, from_joe=True)
    return chat
