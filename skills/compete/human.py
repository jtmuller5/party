"""Human-judged rounds: a person scores each entry with a slider instead of an LLM judge.

Set `judges: [{name: "Me", kind: "human"}]` (or `judge_mode: human`) in competition.yaml.
Only synchronous rounds: a person judges a whole round at once, so `rolling` is refused.

Per round, after the builds and the harness:
  1. rounds/<n>/aliases.json   {"A": "P3", "B": "P1", ...}: a per-round shuffle, so the
     person cannot tell from a label which model built an entry (P1 = opus is on the board
     after round 1). Written once; a restart keeps it.
  2. rounds/<n>/awaiting.json  {"round", "since", "entries": [labels]}; status
     `awaiting_judge`, event `awaiting_judge`. Party notifies the person (once per round)
     and shows the judging screen.
  3. The runner waits (polling every 5 s, or until STOP) for rounds/<n>/human_verdict.json:
        {"entries": {"P1": {"score": 7.5, "note": "..."}}, "order": ["P1", ...],
         "by": "<name>", "at": "<ISO time>"}
     keyed by real label (Party translates the aliases when it writes it).
  4. The verdict becomes the usual leaderboard rows: one axis `Overall` (weight 10) whose
     score is the slider, the note as summary and nudge, `judge: "human"`, and `rank` the
     order the person saw. A harness failure is still a DQ (scored 0). Contribution is not
     counted and board posts are published as written (there is no LLM to moderate them).

Durable across restarts: `run` re-enters the unjudged round, every entry is reused from its
harness.log, and the wait starts again with the same aliases.
"""
import json
import pathlib
import random
import time

AXIS = "Overall"
WRITEUP_MAX = 1500
POLL = 5.0


def is_human(s):
    if str(s.get("judge_mode") or "").lower() == "human":
        return True
    return any(str(j.get("kind") or "").lower() == "human" for j in (s.get("judges") or []) if isinstance(j, dict))


def judge_name(s):
    for j in s.get("judges") or []:
        if isinstance(j, dict) and str(j.get("kind") or "").lower() == "human":
            return str(j.get("name") or "Me")
    return "Me"


def check(s):
    """Raise when the spec cannot work with a human judge."""
    if is_human(s) and s.get("rolling"):
        raise RuntimeError("a human judge needs synchronous rounds: turn rolling off (rolling: false)")


def aliases(rdir, labels, seed=None):
    """The round's blind aliases, A, B, C... in a random order, written once."""
    p = pathlib.Path(rdir) / "aliases.json"
    if p.exists():
        try:
            got = json.loads(p.read_text())
            if sorted(got.values()) == sorted(labels):
                return got
        except ValueError:
            pass
    order = list(labels)
    random.Random(seed).shuffle(order)
    got = {chr(ord("A") + i): lab for i, lab in enumerate(order)}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(got, indent=1))
    tmp.replace(p)
    return got


def verdict_path(rdir):
    return pathlib.Path(rdir) / "human_verdict.json"


def read_verdict(rdir):
    try:
        v = json.loads(verdict_path(rdir).read_text())
        return v if isinstance(v, dict) and isinstance(v.get("entries"), dict) else None
    except (OSError, ValueError):
        return None


def wait_for_verdict(c, s, rnd, entries, now, poll=POLL):
    """Mark the round as waiting for the person and block until their verdict file appears.
    Returns the verdict, or None when the competition was stopped."""
    rdir = c.dir / "rounds" / str(rnd)
    labels = [e["label"] for e in entries]
    aliases(rdir, labels)
    v = read_verdict(rdir)
    if v:
        return v
    aw = rdir / "awaiting.json"
    first = not aw.exists()
    if first:
        tmp = aw.with_suffix(".tmp")
        tmp.write_text(json.dumps({"round": rnd, "since": now(), "entries": labels}, indent=1))
        tmp.replace(aw)
    c.save(status="awaiting_judge")
    c.event(rnd, "awaiting_judge", judge_name(s),
            f"round {rnd} is ready to judge: {len(labels)} entries" + ("" if first else " (still waiting after a restart)"))
    while True:
        v = read_verdict(rdir)
        if v:
            return v
        if c.stopped():
            return None
        time.sleep(poll)


def publish_board(c):
    """No LLM moderates a human-judged board: pending posts go up as written."""
    try:
        from board import Board
        bd = Board(c.dir)
        bd.moderate([{"id": p["id"], "action": "keep"} for p in bd.posts() if p.get("status") == "pending"])
    except Exception:  # noqa: BLE001 -- the board never blocks a verdict
        pass


def rows(c, s, entries, verdict, board):
    """The verdict as leaderboard rows (each entry's judge.json written), in the order shown."""
    got = verdict.get("entries") or {}
    order = [x for x in (verdict.get("order") or []) if any(e["label"] == x for e in entries)]
    prev = {e["label"]: e["score"] for e in board.get("entries", [])}
    who = str(verdict.get("by") or judge_name(s))
    out = []
    for e in entries:
        v = got.get(e["label"]) or {}
        dq_reasons = [] if e["harness_ok"] else ["harness failed"]
        try:
            score = max(0.0, min(10.0, float(v.get("score"))))
        except (TypeError, ValueError):
            score = 0.0
            if not dq_reasons:
                dq_reasons = ["not scored by the judge"]
        note = str(v.get("note") or "").strip()
        dq = bool(dq_reasons)
        ev = sorted(str(p.relative_to(c.dir)) for p in (pathlib.Path(e["dir"]) / "evidence").rglob("*.png"))
        out.append({"label": e["label"], "model": e["model"], "kind": e["kind"],
                    "score": 0.0 if dq else round(score, 2), "raw_score": round(score, 2),
                    "previous": prev.get(e["label"]), "dq": dq, "dq_reasons": dq_reasons,
                    "axes": {AXIS: {"score": round(score, 2), "weight": 10.0, "why": note or f"scored by {who}"}},
                    "summary": note, "nudges": [note] if note else [],
                    "judge": "human", "judged_by": who,
                    "branch": e["branch"], "sha": e["sha"], "evidence": ev})
    # The order the person saw: theirs, then anything they did not place, by score.
    pos = {lab: i for i, lab in enumerate(order)}
    out.sort(key=lambda r: (r["dq"], -r["score"], pos.get(r["label"], 999)))
    for i, r in enumerate(out, 1):
        r["human_rank"] = i
        (pathlib.Path(next(e["dir"] for e in entries if e["label"] == r["label"])) / "judge.json").write_text(
            json.dumps(r, indent=1))
    return out


def prompt_note(s):
    """What a competitor is told about being judged by a person."""
    return (f"A person ({judge_name(s)}) judges every entry by taste and clarity: they open your live page, "
            "look at the harness's screenshots and read your submission, then score it 0-10 against the other "
            "entries. They see each entry under a random letter, not your label or model: do not name your "
            "model, label or competitor in the page or the submission. They read at most the first "
            f"{WRITEUP_MAX} characters of your submission, so lead with what to try first. Target: "
            f"{s['target']}/10 with no disqualification.")


# -- live previews ------------------------------------------------------------------------------
#
# An entry for a human judge is a web page: the harness builds it to evidence/site/ (index.html
# and its assets). Party serves that folder at /previews/<token>/ under PREVIEW_CSP, so a page
# cannot call home or reach Party's API (connect-src 'none'). The harness should load the page
# under the SAME header (`human.py serve <site> <port>`), so a page that breaks under it fails
# its gates rather than in the judge's hand. Party's copy (competition_human.PREVIEW_CSP) is
# tested to match this one.
PREVIEW_CSP = ("default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; "
               "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
               "media-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'none'; "
               "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PREVIEW_HEADERS = {"Content-Security-Policy": PREVIEW_CSP, "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def serve(site, port):
    """Serve a built entry the way Party's preview route does (same headers), for a harness."""
    import functools
    import http.server

    class H(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            for k, v in PREVIEW_HEADERS.items():
                self.send_header(k, v)
            super().end_headers()

        def log_message(self, *a):
            pass

    http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), functools.partial(H, directory=str(site))).serve_forever()


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 4 and sys.argv[1] == "serve":
        serve(sys.argv[2], sys.argv[3])
    else:
        print("usage: human.py serve <site folder> <port>", file=sys.stderr)
        sys.exit(2)
