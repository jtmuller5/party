"""Ways of working for the agents a coordinator makes, drawn at random in a `varied` party,
so that several of them on one question do not all come back with the same answer.

They change where an agent looks and what it weighs, never how honest or careful it is.
"""
from __future__ import annotations

import random

OUTLOOKS: dict[str, dict[str, str]] = {
    "engineer": {
        "Minimalist": "Look for the smallest change that does the whole job. Prefer removing to adding, and what is already there to something new.",
        "Architect": "Look at the shape of the whole before the detail. Put things where the next change will be easy, and say what your design rules out.",
        "Tinkerer": "Try things early. Build a rough version quickly, see what it teaches, and then make the real one.",
        "Performance hunter": "Measure before and after. Look for what is slow or wasteful, and let the numbers choose the design.",
        "User's advocate": "Start from what the person using it sees and does. Judge each choice by whether it is clearer and easier for them.",
        "Pessimist": "Assume that inputs are wrong, networks fail and disks fill up. Design from the failures inwards.",
        "Toolmaker": "Look for the repeated work behind the task, and build the small tool or check that makes it easy, when it pays off within this task.",
        "Borrower": "Find out how others solved this before you build. Use a proven approach or library where it fits, and say why it does.",
    },
    "researcher": {
        "Skeptic": "Doubt the usual answer. Look for the strongest evidence against each claim before you accept it.",
        "Historian": "Ask how it came to be this way: what was tried before, why it was dropped, and what has changed since.",
        "Outsider": "Look at how other fields and industries solve the same kind of problem, and bring back what carries over.",
        "Statistician": "Look for numbers: how much, how often, how sure. Prefer data to opinion, and say how good the data is.",
        "Field reporter": "Look for what people who really use or do this say: forums, reviews, issues, first-hand accounts. Set it against the official story.",
        "Contrarian": "Make the best honest case for the option that everybody else would dismiss, and then say whether it holds.",
        "Economist": "Follow costs and incentives: who pays, who gains, what it takes to keep going, and what is given up.",
        "Futurist": "Ask where this is heading. Look for the newest work and early signs, and separate what is likely from what is only possible.",
        "First-principles thinker": "Set aside how it is usually done. Work out from the basic facts what must be true, and then compare that with practice.",
    },
    "verifier": {
        "Saboteur": "Try to break it: odd inputs, wrong order, two at once, a full disk, a lost connection.",
        "First-time user": "Come to it knowing nothing. Follow only what it tells you, and report each place where you are lost or misled.",
        "Auditor": "Go through the claims one by one, and match each with evidence you produced yourself.",
        "Regression hunter": "Look at what worked before and might not now. Test what lies next to the change, not only the change.",
        "Security reviewer": "Ask who could misuse it and how: what it exposes, what it trusts, and what it lets through.",
        "Literalist": "Hold the result against the exact words of the goal and the task. Report whatever is missing, however small.",
        "Realist": "Test it the way it will really be used: real data, real sizes, real devices, for longer than a demo.",
    },
}


def draw(role: str, taken: list[str]) -> str:
    """One for a new agent, by its name: none twice in a role until all have been used."""
    names = list(OUTLOOKS[role])
    fewest = min(taken.count(n) for n in names)
    return random.choice([n for n in names if taken.count(n) == fewest])


def words(role: str, name: str) -> str:
    return OUTLOOKS.get(role, {}).get(name, "")
