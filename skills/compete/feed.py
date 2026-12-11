"""The "For You" feed: board posts routed to each competitor by relevance (`board_mode: feed`).

Instead of every competitor reading the same board (broadcast) or picking one approach category
(categories, the default), a fast classifier scores each shared post against each competitor's
current work, and each competitor's prompt carries the universal posts plus its own top-scored
posts. Noise is dropped; a post scored urgent is pushed to the competitor mid-build.

SCORING. When moderation shares a post (or rewrites one), it is scored for every competitor but its
author, 0-2: 0 irrelevant, 1 useful, 2 urgent. A competitor's context is its lab notebook (the
newest part), the files its branch changed against the base (and the diff's size), its last
submission's opening (its chosen approach) and its last verdict and nudges. Posts nobody scored for
a competitor yet (one added late, or a classifier outage) are scored when its next build starts.

  - First choice: the `decisions` role (COMPETE_DECISIONS, default http://127.0.0.1:8100/decisions/v1/systemone),
    a classifier that returns calibrated probabilities: one 3-label choice, and the score is the
    expected value 0*p(irrelevant) + 1*p(useful) + 2*p(urgent).
  - Fallback: a cheap chat model through the gateway (COMPETE_FEED_MODEL, default `role:fast`, at
    COMPETE_GATEWAY with X-App: compete-feed), asked for {"relevance": 0-2} as JSON.
  - Both down: the post is not scored (it is still in the board; scoring catches up later), and the
    competitor's feed falls back to every moderated post, so an outage never hides the board.

THRESHOLDS (from the personalised-feed work this copies): below DROP (0.65) a post is not in the
competitor's feed; at or above URGENT (1.55) it is also pushed. Feed size: at most FEED_POSTS posts
and FEED_CHARS characters besides universal ones, best scores first.

URGENT PUSH. Competitors run headless (`claude -p`), so nothing can be injected into a live run.
An urgent post goes to the competitor's inbox (inbox/<label>.jsonl). It is delivered (a) by
`compete.py selfcheck`, which prints the inbox before every self-check, (b) by
`board.py inbox --as <label>`, which the prompt tells it to run before each self-check and before
finishing, and (c) at the start of its next build, in the prompt. Each post is delivered once.

ACCESS. A recommendation, not a fence: in feed mode a competitor may pull any moderated post on
request (`board.py list --as P3 --all`, `show <id>`), and a judge's confirmed use of any moderated
post counts. Only what is pushed into the prompt is personalised.

Files (private, the runner's): feed.jsonl ({ts, post, label, score, source, ms, th}: the newest row
per post and competitor counts; th is a hash of the text it scored) and inbox/<label>.jsonl
({ts, post, score} queued, {ts, post, delivered} once delivered).
"""
import concurrent.futures as cf
import hashlib
import json
import os
import pathlib
import re
import subprocess
import threading
import time
import urllib.request

DROP = 0.65
URGENT = 1.55
FEED_POSTS = 12
FEED_CHARS = 6000
DECISIONS = os.environ.get("COMPETE_DECISIONS", "http://127.0.0.1:8100/decisions/v1/systemone")
FEED_MODEL = os.environ.get("COMPETE_FEED_MODEL", "role:fast")
CONTEXT_CHARS = 3000
MODES = ("categories", "feed", "broadcast")


def mode(s):
    m = str((s or {}).get("board_mode") or "categories").lower()
    return m if m in MODES else "categories"


def text_hash(text):
    return hashlib.sha1(str(text).encode()).hexdigest()[:12]


def _read(p):
    out = []
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


_LOCK = threading.Lock()


def _append(p, rows):
    if not rows:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, open(p, "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


# -- the classifier --------------------------------------------------------------------------------

INSTRUCTIONS = ("An agent is working on a task. Decide whether this note from another agent working on the same task "
                "should be shown to it now. Judge by its current work below, not by whether the note is true.")
LABELS = {"irrelevant": "about something this agent is not working on, or nothing it can act on",
          "useful": "about what this agent is doing or about to try; worth reading",
          "urgent": "it changes what this agent should do right now: a trap it is walking into, or a blocker it has"}


class Classifier:
    """score(context, post) -> (0-2 or None, source, milliseconds). Tries `decisions`, then the gateway."""

    def __init__(self, decisions=DECISIONS, gateway=None, model=FEED_MODEL, timeout=8):
        self.decisions, self.model, self.timeout = decisions, model, timeout
        self.gateway = gateway or os.environ.get("COMPETE_GATEWAY", "http://127.0.0.1:8180")
        self._down = {}   # source -> time it may be tried again

    def _post(self, url, body, headers=None):
        req = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)

    def _ok(self, src):
        return time.time() >= self._down.get(src, 0)

    def via_decisions(self, context, post):
        j = self._post(self.decisions, {"model": "jev-latest", "state": {"agent_current_work": context, "note": post},
                                        "questions": {"show": {"type": "choice", "instructions": INSTRUCTIONS,
                                                               "criteria": LABELS}}})
        a = j.get("show") or (j.get("answers") or {}).get("show") or j
        p = a.get("probabilities") or {}
        tot = sum(float(p.get(k, 0)) for k in LABELS)
        if tot <= 0:
            raise ValueError(f"no probabilities in {str(j)[:200]}")
        return (float(p.get("useful", 0)) + 2 * float(p.get("urgent", 0))) / tot

    def via_gateway(self, context, post):
        prompt = ("Two agents are working on the same task. Agent A shared the NOTE below. Rate how relevant it is to "
                  "agent B's current work, from 0 to 2:\n0 = irrelevant to what B is doing\n1 = useful to B: about what it is "
                  "doing or about to try\n2 = urgent for B: it changes what B should do right now (a trap B is walking into, "
                  "or a blocker B has)\nJudge relevance to B's work, not whether the note is true.\n\n"
                  f"B'S CURRENT WORK:\n{context}\n\nNOTE:\n{post}\n\nReply with JSON only: {{\"relevance\": <number from 0 to 2>}}")
        j = self._post(f"{self.gateway.rstrip('/')}/v1/chat/completions",
                       {"model": self.model, "max_tokens": 20, "temperature": 0,
                        "chat_template_kwargs": {"enable_thinking": False}, "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}]},
                       {"X-App": "compete-feed"})
        text = j["choices"][0]["message"].get("content") or ""
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            raise ValueError(f"no number in {text[:80]!r}")
        return max(0.0, min(2.0, float(m.group(0))))

    def score(self, context, post):
        for src, fn in (("decisions", self.via_decisions), ("gateway", self.via_gateway)):
            if not self._ok(src):
                continue
            t = time.time()
            try:
                return round(fn(context, post), 3), src, round((time.time() - t) * 1000)
            except Exception:  # noqa: BLE001 -- the next source, then none
                self._down[src] = time.time() + 120
        return None, None, 0


# -- a competitor's current context -------------------------------------------------------------------

def context(c, s, label, git=None):
    """What `label` is working on, in at most CONTEXT_CHARS characters (see the module doc)."""
    parts = []
    b = c.board()
    mine = next((e for e in b.get("entries", []) if e.get("label") == label), None)
    if mine:
        parts.append(f"Last verdict {mine.get('score', 0):.1f}/10: {str(mine.get('summary', ''))[:500]}")
        if mine.get("nudges"):
            parts.append("Nudges: " + " | ".join(str(n)[:200] for n in mine["nudges"][:4]))
    sub = sorted((c.dir / "rounds").glob(f"*/{label}/submission.md"), key=lambda p: int(p.parent.parent.name)
                 if p.parent.parent.name.isdigit() else 0)
    if sub:
        parts.append("Its approach (last submission): " + " ".join(sub[-1].read_text(errors="replace").split())[:600])
    wt = c.worktree(label)
    if wt.exists():
        run = git or (lambda *a: subprocess.run(["git", "-C", str(wt), *a], capture_output=True, text=True).stdout.strip())
        stat = run("diff", "--stat", f"{s.get('base', 'main')}...HEAD")
        if stat:
            lines = stat.splitlines()
            parts.append("Files its branch changes: " + "; ".join(x.split("|")[0].strip() for x in lines[:-1][:15])
                         + f" ({lines[-1].strip()})")
    nb = c.dir / "notes" / f"{label}.md"
    if nb.exists():
        t = nb.read_text(errors="replace")
        parts.append("Its notebook (newest part): " + " ".join(t[-1500:].split()))
    return "\n".join(parts)[:CONTEXT_CHARS] or "(no work yet)"


# -- scores, the feed and the inbox -------------------------------------------------------------------

def scores(c):
    """{(post, label): row} -- the newest score of each post for each competitor."""
    out = {}
    for r in _read(c.dir / "feed.jsonl"):
        out[(r.get("post"), r.get("label"))] = r
    return out


def score_posts(c, s, posts, labels, classifier=None, rnd=None, force=False):
    """Score `posts` for each of `labels` (never for its author). Skips pairs already scored on the same
    text unless `force`. Queues urgent ones in the inbox. Returns the new rows. Never raises."""
    try:
        clf = classifier or Classifier()
        have = scores(c)
        jobs = []
        ctx = {}
        for lab in labels:
            for p in posts:
                if p.get("author") == lab or p.get("status") not in ("visible", "rewritten"):
                    continue
                old = have.get((p["id"], lab))
                if old and old.get("th") == text_hash(p["text"]) and old.get("score") is not None and not force:
                    continue
                if lab not in ctx:
                    ctx[lab] = context(c, s, lab)
                jobs.append((p, lab))
        if not jobs:
            return []

        def one(job):
            p, lab = job
            sc, src, ms = clf.score(ctx[lab], f"[{p.get('kind', 'finding')}] {p['text']}")
            return {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "post": p["id"], "label": lab,
                    "score": sc, "source": src, "ms": ms, "th": text_hash(p["text"]), "round": rnd}
        with cf.ThreadPoolExecutor(8) as ex:
            rows = list(ex.map(one, jobs))
        rows = [r for r in rows if r["score"] is not None]
        _append(c.dir / "feed.jsonl", rows)
        for r in rows:
            if r["score"] >= URGENT:
                q = c.dir / "inbox" / f"{r['label']}.jsonl"
                if r["post"] not in {x.get("post") for x in _read(q)}:
                    _append(q, [{"ts": r["ts"], "post": r["post"], "score": r["score"]}])
        return rows
    except Exception as e:  # noqa: BLE001 -- the feed never blocks judging or a build
        try:
            c.event(rnd or 0, "error", "feed", f"scoring failed: {e!r}")
        except Exception:  # noqa: BLE001
            pass
        return []


def feed_for(c, label, posts, universal="universal"):
    """(universal posts, the competitor's feed posts best first, scores {post: score}) from moderated
    `posts`. Without any score for this competitor yet (classifier down from the start), the feed is
    every non-universal post, so nothing is hidden by an outage."""
    sc = {pid: r["score"] for (pid, lab), r in scores(c).items() if lab == label and r.get("score") is not None}
    uni = [p for p in posts if (p.get("category") or universal) == universal]
    rest = [p for p in posts if (p.get("category") or universal) != universal and p.get("author") != label]
    if not sc:
        return uni, rest, sc
    ranked = sorted((p for p in rest if sc.get(p["id"], 0) >= DROP), key=lambda p: -sc[p["id"]])
    out, chars = [], 0
    for p in ranked:
        if len(out) >= FEED_POSTS or chars + len(p["text"]) > FEED_CHARS:
            break
        out.append(p)
        chars += len(p["text"])
    return uni, out, sc


def pending_inbox(c, label):
    rows = _read(c.dir / "inbox" / f"{label}.jsonl")
    done = {r["post"] for r in rows if r.get("delivered")}
    return [r for r in rows if not r.get("delivered") and r["post"] not in done]


def deliver_inbox(c, label, posts_by_id, rnd=None):
    """Render and mark delivered every urgent post waiting for `label`. '' when there is none."""
    waiting = [r for r in pending_inbox(c, label) if r["post"] in posts_by_id]
    if not waiting:
        return ""
    lines = [f"URGENT for you from the findings board ({len(waiting)}): read now, it may change what you do next."]
    for r in waiting:
        p = posts_by_id[r["post"]]
        lines.append(f"- [{p['id']}] {p.get('kind', 'finding')} by {p['author']} (relevance {r['score']:.2f}/2): {p['text']}")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _append(c.dir / "inbox" / f"{label}.jsonl", [{"ts": stamp, "post": r["post"], "delivered": True, "round": rnd}
                                                 for r in waiting])
    return "\n".join(lines)


def counts(c, labels):
    """{label: {"posts": in its feed (score >= DROP), "urgent": >= URGENT}} from the stored scores."""
    out = {lab: {"posts": 0, "urgent": 0} for lab in labels}
    for (_, lab), r in scores(c).items():
        if lab in out and r.get("score") is not None:
            if r["score"] >= DROP:
                out[lab]["posts"] += 1
            if r["score"] >= URGENT:
                out[lab]["urgent"] += 1
    return out
