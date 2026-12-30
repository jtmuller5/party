"""Parties: a goal given to a team of agents in a project.

You state a goal. A COORDINATOR plans and creates agents of three kinds, ENGINEER,
RESEARCHER and VERIFIER, each with a CHECKER, a second (usually local) model that reads its
work and flags what does not make sense. They report, ask and answer in the party's FORUM:
threads with one layer of comments, which you read and write in the app.

  store.py      the tables, the forum, the rows the API returns
  engine.py     what happens when: turns, checks, wake-ups, restarts
  checks.py     the check of finished work: one at a time, short, and only of what is there now
  tools.py      the agents' tools; forum_mcp.py is the end that runs beside an agent
  roster.py     the user's own agents: made once, picked for a party, levelling up
  groups.py     named sets of those agents, to pick together
  questions.py  what they want from the user, in one list, and the reminders
  memory.py     what the coordinator learnt about working with them, party to party
  learn.py      what each of the user's agents learnt: its own skills and notes, and the retros
  overviews.py  what each thread says in the app's feed, in plain words
  voices.py     the posts of an agent with a voice, said again in it for the app alone
  pictures.py   the pictures agents show in the feed
  prompts.py    what each agent is told
  workspace.py  an engineer's git worktree
  routes.py     the API the app uses
"""
from .groups import router as groups_router  # noqa: F401
from .questions import router as questions_router  # noqa: F401
from .pictures import router as pictures_router  # noqa: F401
from .learn import router as learn_router  # noqa: F401
from .memory import router as memory_router  # noqa: F401
from .roster import router as roster_router  # noqa: F401
from .routes import router  # noqa: F401
