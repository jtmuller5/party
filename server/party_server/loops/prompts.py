#!/usr/bin/env python3
"""A library of reusable prompts, attached to loops and folded into their runs.

    settings.loop_global_prompt   one standing instruction, every project gets it
    prompts                       a library: "Hackathons", "Flutter apps", ...
    loop_prompts                  which of them apply to which loop

Asked 2026-09-07. The shape he described is exactly three layers, and each is a
different KIND of instruction:

  1. GLOBAL     how the loop itself should work — where to keep notes so one iteration
                can pick up where the last left off, what he always wants.
  2. SHARED     per project TYPE. A hackathon prompt about reading the discussion board
                and the leaderboard; a Flutter prompt about how he likes apps written.
                Written once, attached to as many projects as it fits.
  3. PROJECT    what THIS project should focus on. Already on the project's loop row.

Keeping them apart is the whole point: editing "how I like Flutter apps written" should
change every Flutter project at once, and changing what one project is working on should
change nothing else.

WHY A JOIN TABLE rather than a list of ids on the project row: the interesting question
is asked in both directions. "Which prompts does this project use" builds the loop, and
"which projects would this edit affect" is what you want before rewriting a shared prompt.
"""
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

# The length of the RETIRED twelve-round cycle (2026-09-08 to 2026-11-04). Kept only to
# read the old `rounds` masks, which the migration in `init` turned into `review_only`.
ROUNDS = 12
ALL_ROUNDS = (1 << ROUNDS) - 1

_db = None


def _mask(rounds) -> int:
    """A list of round numbers to a bit mask. Anything outside 1..12 is dropped."""
    m = 0
    for r in rounds or ():
        try:
            r = int(r)
        except (TypeError, ValueError):
            continue
        if 1 <= r <= ROUNDS:
            m |= 1 << (r - 1)
    return m


def _rounds(mask) -> list[int]:
    """The mask back to a sorted list of round numbers -- what the API speaks.

    A list rather than the raw integer, because a bit mask on the wire is a number
    nobody can read in a log or a curl, and the app draws dots either way.
    """
    m = int(mask if mask is not None else ALL_ROUNDS)
    return [r for r in range(1, ROUNDS + 1) if m & (1 << (r - 1))]


def round_of(run_no: int) -> int:
    """Which round of the cycle a run number falls in. Run 1 is round 1; run 13 is 1."""
    return ((max(1, int(run_no)) - 1) % ROUNDS) + 1


def configure(db):
    global _db
    _db = db


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS prompts (
        id         TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        body       TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    -- WHICH PROMPTS A LOOP CARRIES. Keyed on the loop rather than the project since
    -- 2026-09-12: a project may hold several loops, and the whole point of a second one
    -- is that it works to different instructions. "Which prompts does this run get" is a
    -- question about the loop that built it.
    CREATE TABLE IF NOT EXISTS loop_prompts (
        loop_id   TEXT NOT NULL,
        prompt_id TEXT NOT NULL,
        PRIMARY KEY (loop_id, prompt_id)
    );
    CREATE INDEX IF NOT EXISTS loop_prompts_prompt
        ON loop_prompts(prompt_id);

    -- A SET is a named group of prompts, attached to a project as one thing. The user's ask,
    -- 2026-09-08. Ticking the same five boxes on every hackathon is five chances to miss
    -- one, and the fix for "these four instructions go together" is a name for the four,
    -- not more ticking.
    --
    -- A set does NOT carry a cadence. The prompts inside it keep their own -- that is
    -- what "group together prompts of different intervals" means: a set is a bundle of a
    -- daily one, a weekly one and an every-fourth one, and moving the frequency onto the
    -- membership would mean the same prompt could disagree with itself in two sets.
    CREATE TABLE IF NOT EXISTS prompt_sets (
        id         TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        note       TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS prompt_set_items (
        set_id    TEXT NOT NULL,
        prompt_id TEXT NOT NULL,
        PRIMARY KEY (set_id, prompt_id)
    );
    CREATE INDEX IF NOT EXISTS prompt_set_items_prompt
        ON prompt_set_items(prompt_id);
    CREATE TABLE IF NOT EXISTS loop_prompt_sets (
        loop_id TEXT NOT NULL,
        set_id  TEXT NOT NULL,
        PRIMARY KEY (loop_id, set_id)
    );
    CREATE INDEX IF NOT EXISTS loop_prompt_sets_set
        ON loop_prompt_sets(set_id);
    """)
    # HOW OFTEN a prompt is folded in: 1 is every run, 4 is every fourth. The user's ask,
    # 2026-09-08 -- a prompt about long-term planning and consolidating past runs is
    # worth reading occasionally and is noise on top of every cycle, and paying its
    # tokens each time buys a run that skims it.
    #
    # It lives on the PROMPT, not on the attachment, because it is a property of what
    # the prompt says: "step back and consolidate" is occasional wherever it is used.
    # Per-project cadences would be a number to set again on every project that shares it.
    try:
        conn.execute("ALTER TABLE prompts ADD COLUMN every_n INTEGER NOT NULL DEFAULT 1")
    except Exception:  # noqa: BLE001 -- already widened
        pass
    # WHICH ROUNDS a prompt is active in, as a 12-bit mask (bit 0 is round 1). The user's ask,
    # 2026-09-08, replacing the every-Nth number above: *"for each prompt there can be 12
    # dots representing rounds and the prompt will check off each dot"*.
    #
    # A divisor could only ever say "every 4th"; a mask says round 1 and round 7, or
    # everything except the first, which is what you actually want when two prompts
    # should not land on the same run. It is also the thing you can SEE — twelve dots is
    # a picture of the cycle, where "every 4th" is a rule you have to run in your head.
    #
    # Twelve because it divides by 2, 3, 4 and 6, so every cadence anyone reaches for
    # lands on an even pattern rather than jumping when the cycle wraps.
    #
    # THE MIGRATION IS INSIDE THE `try`, so it runs exactly once -- on the ALTER that
    # creates the column. Doing it outside would re-flatten a hand-edited mask back to
    # whatever the old every_n said on every restart.
    try:
        conn.execute("ALTER TABLE prompts ADD COLUMN rounds INTEGER NOT NULL DEFAULT %d"
                     % ALL_ROUNDS)
        for r in conn.execute("SELECT id, every_n FROM prompts").fetchall():
            n = max(1, int(r["every_n"] or 1))
            mask = _mask([x for x in range(1, ROUNDS + 1) if x % n == 0]) if n > 1 \
                else ALL_ROUNDS
            conn.execute("UPDATE prompts SET rounds = ? WHERE id = ?", (mask, r["id"]))
    except Exception:  # noqa: BLE001 -- already widened
        pass
    # A LOOP'S OWN ROUNDS FOR A PROMPT, and its own words for a round. The user's ask,
    # 2026-10-13, of the Mac's loop window: *"a right panel that has sections for each of
    # the twelve rounds, and I can either fill in my own prompt, or I can add in some of
    # the preconfigured ones"*.
    #
    # The mask on the PROMPT stays what it was: when the prompt lands on a loop that has
    # said nothing else, which is every loop ticked from the phone. `loop_prompts.rounds`
    # is the loop disagreeing, and NULL means it has not. So "Consolidate" is still
    # occasional wherever it is used, and one loop can still take it on round 3 alone
    # without moving it for the others.
    try:
        conn.execute("ALTER TABLE loop_prompts ADD COLUMN rounds INTEGER")
    except Exception:  # noqa: BLE001 -- already widened
        pass
    # Words typed for one round of one loop. Not library prompts with a one-round mask:
    # twelve of those per loop would bury the library they are not really part of.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS loop_round_texts ("
        "    loop_id    TEXT NOT NULL,"
        "    round_no   INTEGER NOT NULL,"
        "    body       TEXT NOT NULL DEFAULT '',"
        "    updated_at REAL NOT NULL,"
        "    PRIMARY KEY (loop_id, round_no))")
    # EVERY RUN OR REVIEW RUNS ONLY (2026-11-04). The twelve-round cycle is gone: a loop
    # has its ordinary run and, every `review_every` runs, a review run after it (see
    # loops.py, "THE REVIEW RUN"). A prompt either goes into every run or only into the
    # review runs. `rounds` stays for history and is read once, here: a prompt on all
    # twelve rounds became an every-run prompt, one on fewer (an occasional "step back
    # and consolidate") became review-only. INSIDE THE TRY, so it runs exactly once.
    try:
        conn.execute("ALTER TABLE prompts ADD COLUMN review_only INTEGER NOT NULL "
                     "DEFAULT 0")
        conn.execute("UPDATE prompts SET review_only = 1 WHERE rounds IS NOT NULL "
                     "AND rounds != ?", (ALL_ROUNDS,))
    except Exception:  # noqa: BLE001 -- already widened
        pass
    # The loop's own choice for a prompt: NULL follows the prompt, 0 every run, 1 review
    # runs only. A loop's own round mask becomes the same: all rounds -> every run,
    # fewer -> review only.
    try:
        conn.execute("ALTER TABLE loop_prompts ADD COLUMN review_only INTEGER")
        conn.execute("UPDATE loop_prompts SET review_only = CASE WHEN rounds = ? "
                     "THEN 0 ELSE 1 END WHERE rounds IS NOT NULL", (ALL_ROUNDS,))
    except Exception:  # noqa: BLE001 -- already widened
        pass
    conn.commit()


def migrate_to_loops(conn):
    """Move every project's attachments onto that project's loop.

    Called from inside `loops._migrate_to_loops`, which is guarded by a `meta` flag and
    has just written one loop row per project -- so at this moment every project has
    exactly one loop and "the project's prompts" and "that loop's prompts" name the same
    set. Doing it here rather than there keeps the two tables' migration next to the
    tables, and doing it inside the same transaction means a half-moved project is not a
    state that can be reached.

    The old tables are DROPPED. A `project_prompts` left behind still holding plausible
    rows is the copy someone reads and edits a week later, and nothing would ever have
    told them it was dead.
    """
    if not any(r["name"] == "project_prompts" for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()):
        return
    conn.execute(
        "INSERT OR IGNORE INTO loop_prompts (loop_id, prompt_id) "
        "SELECT l.id, pp.prompt_id FROM project_prompts pp "
        "JOIN loops l ON l.project_id = pp.project_id")
    conn.execute(
        "INSERT OR IGNORE INTO loop_prompt_sets (loop_id, set_id) "
        "SELECT l.id, pps.set_id FROM project_prompt_sets pps "
        "JOIN loops l ON l.project_id = pps.project_id")
    conn.execute("DROP TABLE IF EXISTS project_prompts")
    conn.execute("DROP TABLE IF EXISTS project_prompt_sets")


# The ceiling is arbitrary but not unlimited: a prompt included every 200th run on a
# daily loop is one included twice a year, which is a prompt nobody will remember writing.
MAX_EVERY = 50


def _clamp_every(n) -> int:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return 1
    return max(1, min(MAX_EVERY, n))


class PromptIn(BaseModel):
    name: str | None = None
    body: str | None = None
    # WHICH ROUNDS of the twelve this prompt is active in, as round numbers. An empty
    # list is a real answer -- a prompt switched off without being deleted.
    rounds: list[int] | None = None
    # The old every-Nth number. Still accepted so an older APK keeps working; it is
    # translated to a mask rather than stored, because two ways to say when a prompt
    # lands is two things that can disagree.
    every_n: int | None = None
    # WHEN IT GOES IN: "every" run, or "review" runs only. What the apps send since the
    # rounds went (2026-11-04); `rounds` and `every_n` are still read for an older build.
    when: str | None = None


WHENS = ("every", "review")


def _when(review_only) -> str:
    return "review" if review_only else "every"


def _in_review_only(body: "PromptIn") -> int | None:
    """0/1 for what a submitted prompt asks for, None when it said nothing.

    `when` wins. An old build's `rounds` means review-only unless it is all twelve, the
    same rule the migration used; `every_n` above 1 is review-only too.
    """
    if body.when is not None:
        if body.when not in WHENS:
            raise HTTPException(400, "when must be 'every' or 'review'")
        return 1 if body.when == "review" else 0
    if body.rounds is not None or body.every_n is not None:
        return 0 if _in_mask(body) == ALL_ROUNDS else 1
    return None


def _in_mask(body: "PromptIn") -> int:
    """The mask a submitted prompt asks for.

    `rounds` wins when both are sent. `every_n` is the OLD shape and is translated the
    way the migration translates it, so an APK that predates the dots keeps working and
    means the same thing it used to.
    """
    if body.rounds is not None:
        return _mask(body.rounds)
    if body.every_n is not None:
        n = _clamp_every(body.every_n)
        return ALL_ROUNDS if n <= 1 else _mask(
            [x for x in range(1, ROUNDS + 1) if x % n == 0])
    return ALL_ROUNDS


class Attach(BaseModel):
    prompt_ids: list[str]


class AttachSets(BaseModel):
    set_ids: list[str]


class SetIn(BaseModel):
    name: str | None = None
    note: str | None = None


def _row(r, used_by=0, in_sets=0) -> dict:
    keys = r.keys()
    return {"id": r["id"], "name": r["name"], "body": r["body"],
            "when": _when(r["review_only"] if "review_only" in keys else 0),
            "updated_at": r["updated_at"], "used_by": used_by,
            "in_sets": in_sets}


# How many LOOPS a prompt reaches, by either route -- ticked on the loop directly, or
# carried in by a set the loop uses. DISTINCT because both can be true at once and a
# prompt counted twice for one loop would overstate the blast radius, which is the one
# number this is for.
#
# LOOPS RATHER THAN PROJECTS since 2026-09-12. It counted projects while a project had
# one loop, and the two numbers were the same; now that a project can attach a prompt to
# its build loop and not its weekly one, the question "what does editing this change" is
# answered in loops.
_USED_BY = """
    SELECT COUNT(*) FROM (
        SELECT lp.loop_id FROM loop_prompts lp WHERE lp.prompt_id = p.id
        UNION
        SELECT lps.loop_id FROM loop_prompt_sets lps
          JOIN prompt_set_items psi ON psi.set_id = lps.set_id
         WHERE psi.prompt_id = p.id
    )
"""


def _loop_or_404(conn, loop_id: str):
    r = conn.execute("SELECT id FROM loops WHERE id = ?", (loop_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such loop")
    return r


def _primary(conn, project_id: str) -> str:
    """The loop the project-shaped routes below mean. One answer, borrowed from loops.

    Imported at call time rather than at the top of the file: `loops` imports this
    module, and the cycle only matters while either is being loaded.
    """
    from . import loops
    lid = loops.primary_loop_id(conn, project_id)
    if not lid:
        raise HTTPException(404, "that project has no loop")
    return lid


@router.get("/prompts")
def list_prompts():
    """The library, with how many projects each prompt reaches and how many sets hold it.

    Both counts ride along because they are what is worth knowing before editing one: a
    shared prompt is shared, and its blast radius should not need a second request.
    """
    with closing(_db()) as conn:
        rows = conn.execute(
            "SELECT p.*, (%s) AS n, "
            "  (SELECT COUNT(*) FROM prompt_set_items psi "
            "     WHERE psi.prompt_id = p.id) AS sets "
            "FROM prompts p ORDER BY p.name" % _USED_BY).fetchall()
    return [_row(r, r["n"], r["sets"]) for r in rows]


@router.post("/prompts")
def create_prompt(body: PromptIn):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "a prompt needs a name")
    pid = uuid.uuid4().hex
    now = time.time()
    with closing(_db()) as conn:
        conn.execute("INSERT INTO prompts (id, name, body, review_only, every_n, "
                     "                      created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                     (pid, name, (body.body or "").strip(),
                      _in_review_only(body) or 0, 1, now, now))
        conn.commit()
        r = conn.execute("SELECT * FROM prompts WHERE id = ?", (pid,)).fetchone()
    return _row(r)


@router.patch("/prompts/{prompt_id}")
def update_prompt(prompt_id: str, body: PromptIn):
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM prompts WHERE id = ?",
                            (prompt_id,)).fetchone():
            raise HTTPException(404, "no such prompt")
        sets, args = [], []
        if body.name is not None and body.name.strip():
            sets.append("name = ?")
            args.append(body.name.strip())
        if body.body is not None:
            sets.append("body = ?")
            args.append(body.body.strip())
        ro = _in_review_only(body)
        if ro is not None:
            sets.append("review_only = ?")
            args.append(ro)
        if sets:
            sets.append("updated_at = ?")
            args.append(time.time())
            conn.execute("UPDATE prompts SET %s WHERE id = ?" % ", ".join(sets),
                         (*args, prompt_id))
            conn.commit()
        r = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
        n = conn.execute(
            "SELECT (%s) AS n FROM prompts p WHERE p.id = ?" % _USED_BY,
            (prompt_id,)).fetchone()["n"]
        sets = conn.execute(
            "SELECT COUNT(*) n FROM prompt_set_items WHERE prompt_id = ?",
            (prompt_id,)).fetchone()["n"]
    return _row(r, n, sets)


@router.delete("/prompts/{prompt_id}")
def delete_prompt(prompt_id: str):
    """Delete a prompt and detach it everywhere.

    The rows in `loop_prompts` go with it rather than being left pointing at nothing: a
    dangling attachment would show as a prompt a loop uses which contributes no text, and
    there would be no way to tell that from an empty prompt.
    """
    with closing(_db()) as conn:
        conn.execute("DELETE FROM loop_prompts WHERE prompt_id = ?", (prompt_id,))
        # And out of every set, for the same reason: a set holding an id that no longer
        # names a prompt is a set whose member count lies.
        conn.execute("DELETE FROM prompt_set_items WHERE prompt_id = ?", (prompt_id,))
        conn.execute("DELETE FROM prompts WHERE id = ?", (prompt_id,))
        conn.commit()
    return {"deleted": prompt_id}


@router.get("/loops/{loop_id}/prompts")
def loop_prompts(loop_id: str):
    """Every prompt in the library, each flagged with whether this loop uses it.

    The whole library rather than just the attached ones: this answers a picker, and a
    picker that only knows what is already ticked cannot offer the rest.
    """
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
        rows = conn.execute("SELECT * FROM prompts ORDER BY name").fetchall()
        on = {r["prompt_id"] for r in conn.execute(
            "SELECT prompt_id FROM loop_prompts WHERE loop_id = ?",
            (loop_id,)).fetchall()}
        # And which SETS bring one in. Carried per row rather than as a second list,
        # because the question the screen asks is about the prompt in front of you: a
        # tick you cannot clear needs to say what is holding it on.
        via = {}
        for r in conn.execute(
                "SELECT psi.prompt_id, s.name FROM loop_prompt_sets lps "
                "JOIN prompt_set_items psi ON psi.set_id = lps.set_id "
                "JOIN prompt_sets s ON s.id = lps.set_id "
                "WHERE lps.loop_id = ? ORDER BY s.name",
                (loop_id,)).fetchall():
            via.setdefault(r["prompt_id"], []).append(r["name"])
        own = _own_when(conn, loop_id)
    out = []
    for r in rows:
        d = _row(r)
        mine = own.get(r["id"])
        d.update({"attached": r["id"] in on, "via_sets": via.get(r["id"], []),
                  # THIS LOOP'S ANSWER: its own choice where it made one, else the
                  # prompt's. `own_when` is null when the loop follows the prompt.
                  "own_when": _when(mine) if mine is not None else None,
                  "loop_when": _when(mine) if mine is not None else d["when"]})
        out.append(d)
    return out


class WhenIn(BaseModel):
    # "every", "review", or null to follow the prompt's own.
    when: str | None = None


@router.patch("/loops/{loop_id}/prompts/{prompt_id}")
def set_loop_prompt_when(loop_id: str, prompt_id: str, body: WhenIn):
    """Whether THIS loop takes a prompt on every run or on review runs only.

    Attaches it if it was not attached: choosing when a prompt goes in is choosing to
    have it. Moves only this loop; the library's own `when` is untouched.
    """
    if body.when is not None and body.when not in WHENS:
        raise HTTPException(400, "when must be 'every', 'review' or null")
    ro = None if body.when is None else (1 if body.when == "review" else 0)
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
        if not conn.execute("SELECT 1 FROM prompts WHERE id = ?",
                            (prompt_id,)).fetchone():
            raise HTTPException(404, "no such prompt")
        conn.execute(
            "INSERT INTO loop_prompts (loop_id, prompt_id, review_only) VALUES (?,?,?) "
            "ON CONFLICT(loop_id, prompt_id) DO UPDATE SET "
            "review_only = excluded.review_only", (loop_id, prompt_id, ro))
        conn.commit()
    return loop_prompts(loop_id)


@router.put("/loops/{loop_id}/prompts")
def set_loop_prompts(loop_id: str, body: Attach):
    """Replace the whole set for this loop.

    A REPLACE rather than add/remove calls: the screen is a list of checkboxes and its
    state is the answer. Sending the set means the server cannot end up holding something
    the person never sees, which is what a missed remove would leave behind.
    """
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
        known = {r["id"] for r in conn.execute("SELECT id FROM prompts").fetchall()}
        # Only what was unticked goes. Deleting every row and writing the list back
        # would also drop the `when` a loop has chosen for a prompt it kept.
        keep = [p for p in body.prompt_ids if p in known]
        conn.execute(
            "DELETE FROM loop_prompts WHERE loop_id = ? AND prompt_id NOT IN (%s)"
            % ",".join("?" * len(keep)), (loop_id, *keep))
        conn.executemany(
            "INSERT OR IGNORE INTO loop_prompts (loop_id, prompt_id) VALUES (?,?)",
            [(loop_id, p) for p in body.prompt_ids if p in known])
        conn.commit()
    return loop_prompts(loop_id)


# THE PROJECT-SHAPED ROUTES, kept as aliases onto that project's first loop. They are
# what an APK built before loops were plural calls, and they are three lines each because
# they resolve and delegate rather than repeating the query -- the whole reason the old
# `jobs` half of this app had to be written twice.
@router.get("/projects/{project_id}/prompts")
def project_prompts(project_id: str):
    with closing(_db()) as conn:
        lid = _primary(conn, project_id)
    return loop_prompts(lid)


@router.put("/projects/{project_id}/prompts")
def set_project_prompts(project_id: str, body: Attach):
    with closing(_db()) as conn:
        lid = _primary(conn, project_id)
    return set_loop_prompts(lid, body)



# ---------------------------------------------------------------- sets

def _set_row(r, members=0, used_by=0) -> dict:
    return {"id": r["id"], "name": r["name"], "note": r["note"],
            "updated_at": r["updated_at"], "members": members, "used_by": used_by}


@router.get("/prompt_sets")
def list_sets():
    """The sets, each with how many prompts it holds and how many loops use it."""
    with closing(_db()) as conn:
        rows = conn.execute(
            "SELECT s.*, "
            "  (SELECT COUNT(*) FROM prompt_set_items i WHERE i.set_id = s.id) AS n, "
            "  (SELECT COUNT(*) FROM loop_prompt_sets lps WHERE lps.set_id = s.id) "
            "    AS used "
            "FROM prompt_sets s ORDER BY s.name").fetchall()
    return [_set_row(r, r["n"], r["used"]) for r in rows]


@router.post("/prompt_sets")
def create_set(body: SetIn):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "a set needs a name")
    sid = uuid.uuid4().hex
    now = time.time()
    with closing(_db()) as conn:
        conn.execute("INSERT INTO prompt_sets (id, name, note, created_at, updated_at) "
                     "VALUES (?,?,?,?,?)", (sid, name, (body.note or "").strip(),
                                            now, now))
        conn.commit()
        r = conn.execute("SELECT * FROM prompt_sets WHERE id = ?", (sid,)).fetchone()
    return _set_row(r)


@router.patch("/prompt_sets/{set_id}")
def update_set(set_id: str, body: SetIn):
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM prompt_sets WHERE id = ?",
                            (set_id,)).fetchone():
            raise HTTPException(404, "no such set")
        sets, args = [], []
        if body.name is not None and body.name.strip():
            sets.append("name = ?")
            args.append(body.name.strip())
        if body.note is not None:
            sets.append("note = ?")
            args.append(body.note.strip())
        if sets:
            sets.append("updated_at = ?")
            args.append(time.time())
            conn.execute("UPDATE prompt_sets SET %s WHERE id = ?" % ", ".join(sets),
                         (*args, set_id))
            conn.commit()
    return _one_set(set_id)


def _one_set(set_id: str) -> dict:
    with closing(_db()) as conn:
        r = conn.execute("SELECT * FROM prompt_sets WHERE id = ?", (set_id,)).fetchone()
        if not r:
            raise HTTPException(404, "no such set")
        n = conn.execute("SELECT COUNT(*) n FROM prompt_set_items WHERE set_id = ?",
                         (set_id,)).fetchone()["n"]
        used = conn.execute(
            "SELECT COUNT(*) n FROM loop_prompt_sets WHERE set_id = ?",
            (set_id,)).fetchone()["n"]
    return _set_row(r, n, used)


@router.delete("/prompt_sets/{set_id}")
def delete_set(set_id: str):
    """Forget the set. THE PROMPTS SURVIVE -- a set is a grouping, not a container.

    Every project using it loses it, which is the visible consequence and the reason the
    app says how many projects that is before deleting. Leaving the membership rows would
    give a project a set that contributes nothing, indistinguishable from an empty one.
    """
    with closing(_db()) as conn:
        conn.execute("DELETE FROM loop_prompt_sets WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM prompt_set_items WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM prompt_sets WHERE id = ?", (set_id,))
        conn.commit()
    return {"deleted": set_id}


@router.get("/prompt_sets/{set_id}/prompts")
def set_prompts(set_id: str):
    """Every prompt in the library, flagged with whether this set holds it."""
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM prompt_sets WHERE id = ?",
                            (set_id,)).fetchone():
            raise HTTPException(404, "no such set")
        rows = conn.execute("SELECT * FROM prompts ORDER BY name").fetchall()
        on = {r["prompt_id"] for r in conn.execute(
            "SELECT prompt_id FROM prompt_set_items WHERE set_id = ?",
            (set_id,)).fetchall()}
    return [{**_row(r), "attached": r["id"] in on} for r in rows]


@router.put("/prompt_sets/{set_id}/prompts")
def set_set_prompts(set_id: str, body: Attach):
    """Replace the whole membership -- same reasoning as attaching to a project."""
    with closing(_db()) as conn:
        if not conn.execute("SELECT 1 FROM prompt_sets WHERE id = ?",
                            (set_id,)).fetchone():
            raise HTTPException(404, "no such set")
        known = {r["id"] for r in conn.execute("SELECT id FROM prompts").fetchall()}
        conn.execute("DELETE FROM prompt_set_items WHERE set_id = ?", (set_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO prompt_set_items (set_id, prompt_id) VALUES (?,?)",
            [(set_id, p) for p in body.prompt_ids if p in known])
        conn.execute("UPDATE prompt_sets SET updated_at = ? WHERE id = ?",
                     (time.time(), set_id))
        conn.commit()
    return set_prompts(set_id)


@router.get("/loops/{loop_id}/prompt_sets")
def loop_sets(loop_id: str):
    """Every set, flagged with whether this loop uses it, and what is in it.

    The member NAMES ride along because a set is chosen by what it contains: "Hackathons"
    means nothing on its own, and a picker that makes you leave the screen to find out
    what you are attaching is a picker you tick blind.
    """
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
        rows = conn.execute(
            "SELECT s.*, "
            "  (SELECT COUNT(*) FROM prompt_set_items i WHERE i.set_id = s.id) AS n, "
            "  (SELECT COUNT(*) FROM loop_prompt_sets lps WHERE lps.set_id = s.id) "
            "    AS used "
            "FROM prompt_sets s ORDER BY s.name").fetchall()
        on = {r["set_id"] for r in conn.execute(
            "SELECT set_id FROM loop_prompt_sets WHERE loop_id = ?",
            (loop_id,)).fetchall()}
        names = {}
        for r in conn.execute(
                "SELECT i.set_id, p.id, p.name, p.review_only FROM prompt_set_items i "
                "JOIN prompts p ON p.id = i.prompt_id ORDER BY p.name").fetchall():
            # The ID rides along as well as the name: the app decides live which rows a
            # ticked set already covers, and two prompts with the same name would collide
            # if it matched on the label.
            names.setdefault(r["set_id"], []).append(
                {"id": r["id"], "name": r["name"],
                 "when": _when(r["review_only"])})
    return [{**_set_row(r, r["n"], r["used"]),
             "attached": r["id"] in on,
             "prompts": names.get(r["id"], [])} for r in rows]


@router.put("/loops/{loop_id}/prompt_sets")
def set_loop_sets(loop_id: str, body: AttachSets):
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
        known = {r["id"] for r in conn.execute("SELECT id FROM prompt_sets").fetchall()}
        conn.execute("DELETE FROM loop_prompt_sets WHERE loop_id = ?", (loop_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO loop_prompt_sets (loop_id, set_id) VALUES (?,?)",
            [(loop_id, x) for x in body.set_ids if x in known])
        conn.commit()
    return loop_sets(loop_id)


@router.get("/projects/{project_id}/prompt_sets")
def project_sets(project_id: str):
    with closing(_db()) as conn:
        lid = _primary(conn, project_id)
    return loop_sets(lid)


@router.put("/projects/{project_id}/prompt_sets")
def set_project_sets(project_id: str, body: AttachSets):
    with closing(_db()) as conn:
        lid = _primary(conn, project_id)
    return set_loop_sets(lid, body)


def _own_when(conn, loop_id: str) -> dict:
    """prompt id -> this loop's own review_only (0/1), or None where it follows the prompt."""
    try:
        return {r["prompt_id"]: r["review_only"] for r in conn.execute(
            "SELECT prompt_id, review_only FROM loop_prompts WHERE loop_id = ?",
            (loop_id,)).fetchall()}
    except Exception:  # noqa: BLE001 -- a table from before the column (tests)
        return {r["prompt_id"]: None for r in conn.execute(
            "SELECT prompt_id FROM loop_prompts WHERE loop_id = ?",
            (loop_id,)).fetchall()}


def round_texts(conn, loop_id: str) -> dict:
    """round number -> a loop's words for it, from the retired `loop_round_texts`.

    Read only by the one-time migration into `loops.review_prompt` (loops.py).
    """
    try:
        rows = conn.execute(
            "SELECT round_no, body FROM loop_round_texts WHERE loop_id = ?",
            (loop_id,)).fetchall()
    except Exception:  # noqa: BLE001 -- a database without the table (tests)
        return {}
    return {int(r["round_no"]): r["body"] for r in rows if (r["body"] or "").strip()}


# THE ROUND ENDPOINTS ARE RETIRED (2026-11-04): the twelve-round cycle became one run
# plus a review run (loops.py). GET still answers, empty, so a Mac build from before
# then draws an empty panel rather than an error; PUT says the thing is gone.
@router.get("/loops/{loop_id}/rounds")
def loop_rounds(loop_id: str):
    with closing(_db()) as conn:
        _loop_or_404(conn, loop_id)
    return {"deprecated": True, "round_count": 0, "next_round": 0, "rounds": [],
            "library": []}


@router.put("/loops/{loop_id}/rounds/{round_no}")
def set_loop_round(loop_id: str, round_no: int):
    raise HTTPException(410, "rounds are gone: set review_every / review_prompt on the "
                             "loop, and a prompt's `when` (every or review)")


def detach_loop(conn, loop_id: str):
    """Everything a deleted loop holds. Called by the loop delete path."""
    conn.execute("DELETE FROM loop_prompts WHERE loop_id = ?", (loop_id,))
    conn.execute("DELETE FROM loop_round_texts WHERE loop_id = ?", (loop_id,))
    conn.execute("DELETE FROM loop_prompt_sets WHERE loop_id = ?", (loop_id,))


def for_loop(conn, loop_id: str, review: bool | None = None) -> list[dict]:
    """The prompts a loop run should carry, in name order.

    Name order rather than attachment order because the order has to be STABLE and mean
    something: a run's prompt that reshuffles between iterations for no reason is a run
    whose prefix cache misses and whose diffs are noise.

    `review` FILTERS: False (an ordinary run) drops the review-only prompts, True (a
    review run) keeps everything. None (the default) returns everything attached, which
    is what a listing wants. Each row says its `when` for this loop.
    """
    rows = conn.execute(
        # BOTH ROUTES, deduped. A prompt ticked on the project and also carried in by a
        # set it uses is ONE prompt: folding it in twice would pay for it twice and read
        # to the model as an instruction worth repeating.
        "SELECT p.* FROM prompts p WHERE p.id IN ("
        "    SELECT lp.prompt_id FROM loop_prompts lp WHERE lp.loop_id = ?"
        "    UNION"
        "    SELECT psi.prompt_id FROM loop_prompt_sets lps"
        "      JOIN prompt_set_items psi ON psi.set_id = lps.set_id"
        "     WHERE lps.loop_id = ?"
        ") ORDER BY p.name", (loop_id, loop_id)).fetchall()
    keys = rows[0].keys() if rows else ()
    # THE LOOP'S OWN CHOICE WINS where it made one. Otherwise the prompt's, which is
    # also all a prompt carried in by a set has.
    own = _own_when(conn, loop_id)
    out = []
    for r in rows:
        ro = r["review_only"] if "review_only" in keys else 0
        if own.get(r["id"]) is not None:
            ro = own[r["id"]]
        if review is False and ro:
            continue
        out.append({"id": r["id"], "name": r["name"], "body": r["body"],
                    "when": _when(ro)})
    return out
