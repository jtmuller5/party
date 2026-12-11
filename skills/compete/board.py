#!/usr/bin/env python3
"""The findings board of a competition: posts, likes and confirmed uses.

Competitors post findings about the PROBLEM (never their solution), dead ends and
questions; the judge posts open problems and moderates. Files in the competition folder:

  board.jsonl    one post per line, rewritten in place by moderation:
                 {"id","ts","round","author","kind","text","status","note"}
                 kind: finding | dead_end | open_problem
                 status: pending | visible | rewritten | removed
  credits.jsonl  append-only: {"ts","round","post","by","kind","how"}
                 kind: used (a competitor acted on it) | like / unlike (the person running the
                 competition, from Party) | confirmed (the judge
                 verified the use in the entry's diff)

  board_categories.json  {"<name>": "<one-line description>"}: the board's categories, kept by
                 the judge. `universal` is always one: facts about the task itself, the
                 measurement, the harness, the rubric or the environment, useful to any
                 approach. Every other category is a short approach label that emerged from
                 the work (`vllm`, `skia`, `edit-distance`), never fixed in advance.
  board_choices.jsonl    append-only: {"ts","round","label","category"}: the one category a
                 competitor reads this build besides universal (category null: none).

A post carries `category`: proposed by its author (`post --category`), confirmed or
corrected by the judge at moderation (which may merge near-duplicate labels). A post with
no category yet counts as universal until the judge files it. A competitor run by the
runner (COMPETE_LABEL and COMPETE_ROUND in its environment) reads universal posts plus the
category it chose for that build; `list`, `show` and `used` refuse the rest.

CLI, for competitors (their prompt gives them the exact commands):

  board.py <competition dir> post --as P1 --kind finding "text"
  board.py <competition dir> used --as P1 <post id> "how you used it"
  board.py <competition dir> post --as P1 --kind finding --category universal "text"
  board.py <competition dir> categories                      # names, descriptions, posts, uses
  board.py <competition dir> choose --as P1 <category>|none  # once per build
  board.py <competition dir> list [--as P1] [--category C] [--round N]
  board.py <competition dir> show [--as P1] <post id> [...]   # a post the prompt shortened, in full
  board.py <competition dir> feed --as P1                    # board_mode: feed -- universal + your feed, with scores
  board.py <competition dir> inbox --as P1                   # board_mode: feed -- urgent posts for you, each shown once
  board.py <competition dir> list --as P1 --all              # feed and broadcast modes: every moderated post

board_mode (competition.yaml): `categories` (the default, above), `feed` (each competitor gets the
posts a classifier scores relevant to its work, see feed.py; any moderated post can still be pulled)
or `broadcast` (every moderated post in every prompt). In feed and broadcast modes there is no
category to choose and every moderated post is readable.
"""
import argparse, datetime as dt, fcntl, json, os, pathlib, re, secrets, sys

KINDS = ("finding", "dead_end", "open_problem")
MAX_POSTS_PER_ROUND = 5
MAX_TEXT = 1200


UNIVERSAL = "universal"
UNIVERSAL_TEXT = ("the task itself, the measurement, the harness, the rubric or the environment: "
                  "useful to any approach")
SHORT_CHARS = 160   # a shortened post in a prompt
FULL_POSTS = 30     # posts a prompt shows in full before older ones are shortened


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_category(name):
    """A category name: lowercase letters, digits and dashes, at most 32 characters ('' -> None)."""
    s = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:32].strip("-")
    return s or None


def category_of(p):
    """The category a post is read under: its own, or universal while the judge has not filed it."""
    return p.get("category") or UNIVERSAL


class Board:
    def __init__(self, cdir):
        self.dir = pathlib.Path(cdir)
        self.posts_path = self.dir / "board.jsonl"
        self.credits_path = self.dir / "credits.jsonl"

    def _lock(self):
        f = open(self.dir / ".board.lock", "a")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    @staticmethod
    def _read(p):
        out = []
        if p.exists():
            for line in p.read_text().splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
        return out

    def posts(self):
        return self._read(self.posts_path)

    def credits(self):
        return self._read(self.credits_path)

    def mode(self):
        """The board mode from competition.yaml: categories (default), feed or broadcast."""
        try:
            import yaml
            m = str(yaml.safe_load((self.dir / "competition.yaml").read_text()).get("board_mode") or "categories").lower()
        except Exception:
            m = "categories"
        return m if m in ("categories", "feed", "broadcast") else "categories"

    def current_round(self):
        try:
            import yaml
            return int(yaml.safe_load((self.dir / "competition.yaml").read_text()).get("round") or 0)
        except Exception:
            return 0

    def post(self, author, kind, text, rnd=None, status="pending", category=None):
        if kind not in KINDS:
            raise SystemExit(f"kind must be one of {KINDS}")
        text = " ".join(text.split())[:MAX_TEXT]
        if not text:
            raise SystemExit("empty post")
        rnd = self.current_round() if rnd is None else rnd
        with self._lock():
            mine = [p for p in self.posts() if p["author"] == author and p["round"] == rnd]
            if len(mine) >= MAX_POSTS_PER_ROUND and not author.startswith("judge"):
                raise SystemExit(f"{author} already posted {len(mine)} times this round (max {MAX_POSTS_PER_ROUND})")
            p = {"id": secrets.token_hex(3), "ts": now(), "round": rnd, "author": author,
                 "kind": kind, "text": text, "status": status, "note": ""}
            cat = norm_category(category)
            if cat:
                p["category"] = cat
            with open(self.posts_path, "a") as f:
                f.write(json.dumps(p) + "\n")
        return p

    def credit(self, post_id, by, kind, how="", rnd=None):
        if post_id not in {p["id"] for p in self.posts()}:
            raise SystemExit(f"no post {post_id}")
        rnd = self.current_round() if rnd is None else rnd
        c = {"ts": now(), "round": rnd, "post": post_id, "by": by, "kind": kind, "how": " ".join(how.split())[:400]}
        with self._lock(), open(self.credits_path, "a") as f:
            f.write(json.dumps(c) + "\n")
        return c

    def moderate(self, decisions):
        """decisions: [{"id", "action": keep|rewrite|remove, "text", "note"}] for pending posts."""
        by_id = {d.get("id"): d for d in decisions}
        with self._lock():
            posts = self.posts()
            for p in posts:
                cat = norm_category((by_id.get(p["id"]) or {}).get("category"))
                if cat:   # the judge files (or re-files) a post, pending or not
                    p["category"] = cat
                if p["status"] != "pending":
                    continue
                d = by_id.get(p["id"], {"action": "keep"})
                a = d.get("action", "keep")
                if a == "remove":
                    p["status"], p["note"] = "removed", d.get("note", "")
                elif a == "rewrite" and d.get("text"):
                    p["status"], p["note"] = "rewritten", d.get("note", "")
                    p["original"], p["text"] = p["text"], " ".join(d["text"].split())[:MAX_TEXT]
                else:
                    p["status"] = "visible"
            tmp = self.posts_path.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(p) + "\n" for p in posts))
            tmp.replace(self.posts_path)

    # -- categories --------------------------------------------------------------------------
    def categories(self):
        """name -> description, universal first, plus any category a moderated post carries."""
        out = {UNIVERSAL: UNIVERSAL_TEXT}
        try:
            got = json.loads((self.dir / "board_categories.json").read_text())
            if isinstance(got, dict):
                out.update({k: str(v) for k, v in got.items() if norm_category(k) == k})
        except (OSError, ValueError):
            pass
        for p in self.posts():
            if p["status"] in ("visible", "rewritten") and p.get("category"):
                out.setdefault(p["category"], "")
        return out

    def update_categories(self, cats=(), merges=()):
        """The judge's category list ([{name, description}]) and merges ([{from, to}]): a merged
        label's posts and choices move to the label it was merged into."""
        with self._lock():
            path = self.dir / "board_categories.json"
            try:
                have = json.loads(path.read_text())
                have = have if isinstance(have, dict) else {}
            except (OSError, ValueError):
                have = {}
            for c in cats or []:
                name = norm_category((c or {}).get("name"))
                if name and name != UNIVERSAL:
                    have[name] = " ".join(str(c.get("description") or have.get(name, "")).split())[:200]
            moved = {}
            for m in merges or []:
                a, b = norm_category((m or {}).get("from")), norm_category((m or {}).get("to"))
                if a and b and a != b and a != UNIVERSAL:
                    moved[a] = b
                    if b != UNIVERSAL:
                        have.setdefault(b, have.get(a, ""))
                    have.pop(a, None)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(have, indent=1))
            tmp.replace(path)
            if moved:
                posts = self.posts()
                for p in posts:
                    if p.get("category") in moved:
                        p["category"] = moved[p["category"]]
                t2 = self.posts_path.with_suffix(".tmp")
                t2.write_text("".join(json.dumps(p) + "\n" for p in posts))
                t2.replace(self.posts_path)

    def summary(self, credits=None):
        """[{name, description, posts, uses}] for every category, universal first."""
        credits = self.credits() if credits is None else credits
        authors = {p["id"]: p["author"] for p in self.posts()}
        pairs = {(c["post"], c["by"]) for c in credits if c["kind"] == "confirmed" and c["by"] != authors.get(c["post"])}
        confirmed = {}
        for post, _ in pairs:
            confirmed[post] = confirmed.get(post, 0) + 1
        rows = {n: {"name": n, "description": d, "posts": 0, "uses": 0} for n, d in self.categories().items()}
        for p in self.posts():
            if p["status"] in ("visible", "rewritten"):
                r = rows.setdefault(category_of(p), {"name": category_of(p), "description": "", "posts": 0, "uses": 0})
                r["posts"] += 1
                r["uses"] += confirmed.get(p["id"], 0)
        return list(rows.values())

    def choices(self):
        return self._read(self.dir / "board_choices.jsonl")

    def choice(self, label, rnd):
        """(made, category) for `label`'s build of round `rnd`: category None means none."""
        got = [c for c in self.choices() if c.get("label") == label and int(c.get("round") or 0) == int(rnd)]
        return (True, got[-1].get("category")) if got else (False, None)

    def choose(self, label, rnd, category):
        """Record the one category `label` reads this build besides universal; once per build."""
        if self.mode() != "categories":
            raise SystemExit(f"this board is in {self.mode()} mode: there is no category to choose"
                             + ("; `feed --as <you>` shows your feed" if self.mode() == "feed" else ""))
        cat = None if str(category).lower() in ("none", "") else norm_category(category)
        if cat == UNIVERSAL:
            raise SystemExit("universal posts are always yours to read: choose another category, or none")
        if cat and cat not in self.categories():
            raise SystemExit(f"no category {cat!r}; `categories` lists them")
        with self._lock():
            made, had = self.choice(label, rnd)
            if made:
                if had == cat:
                    return cat
                raise SystemExit(f"{label} already chose {had or 'none'} for round {rnd}: one category a build")
            with open(self.dir / "board_choices.jsonl", "a") as f:
                f.write(json.dumps({"ts": now(), "round": int(rnd), "label": label, "category": cat}) + "\n")
            with open(self.dir / "events.jsonl", "a") as f:
                f.write(json.dumps({"ts": now(), "round": int(rnd), "kind": "category", "who": label,
                                    "text": f"{label} reads universal + {cat} this round" if cat
                                    else f"{label} reads universal posts only this round"}) + "\n")
        return cat

    def readable(self, label, rnd):
        """What `label` may read during its build of round `rnd`: moderated posts in universal and
        in the category it chose for that build."""
        if self.mode() != "categories":   # feed: a recommendation, not a fence; broadcast: everything
            return [p for p in self.posts() if p["status"] in ("visible", "rewritten")]
        _, cat = self.choice(label, rnd)
        return [p for p in self.posts() if p["status"] in ("visible", "rewritten")
                and category_of(p) in (UNIVERSAL, cat)]

    def visible_before(self, rnd):
        """Posts a competitor may read during round `rnd`: moderated, from earlier rounds."""
        return [p for p in self.posts() if p["round"] < rnd and p["status"] in ("visible", "rewritten")]

    def tally(self, post_id, credits=None):
        cs = [c for c in (credits if credits is not None else self.credits()) if c["post"] == post_id]
        # Only the person running the competition likes posts (from Party, `by: "owner"`;
        # older lines carry their name): every like/unlike line is theirs, folded in order.
        liked = False
        for c in cs:
            if c["kind"] in ("like", "unlike"):
                liked = c["kind"] == "like"
        t = {k: sum(1 for c in cs if c["kind"] == k) for k in ("used", "confirmed")}
        return dict(t, like=int(liked))

    def contribution(self, labels):
        """Confirmed uses of each label's posts by OTHER competitors, all rounds so far."""
        posts = {p["id"]: p for p in self.posts()}
        authors = {i: p["author"] for i, p in posts.items()}
        n = {l: 0 for l in labels}
        seen = set()
        for c in self.credits():
            a = authors.get(c["post"])
            key = (c["post"], c["by"])
            shared = c["post"] in posts and int(c.get("round", 0)) > int(posts[c["post"]]["round"])
            if c["kind"] == "confirmed" and a in n and c["by"] != a and key not in seen and shared:
                seen.add(key)
                n[a] += 1
        return n

    def render(self, posts, credits=None, short=()):
        """One line per post. Posts whose id is in `short` show only their first SHORT_CHARS
        characters (the `show` command prints one in full)."""
        credits = self.credits() if credits is None else credits
        lines = []
        for p in posts:
            t = self.tally(p["id"], credits)
            text = p["text"]
            if p["id"] in short and len(text) > SHORT_CHARS:
                text = text[:SHORT_CHARS].rstrip() + " …"
            cat = f"{category_of(p)}; " if p.get("category") else ""
            lines.append(f"- [{p['id']}] {p['kind']} by {p['author']} ({cat}round {p['round']}; "
                         f"used by {t['confirmed']}, liked by the person running this {t['like']}): {text}")
        return "\n".join(lines)

    def compact(self, posts, credits=None, keep=FULL_POSTS):
        """Ids of the posts a prompt shows shortened: on a board of more than `keep` posts, every
        post but the newest `keep` and the ones confirmed used or liked. Round 7 of a 7-competitor
        competition sent 87 posts (46 KB of a 65 KB prompt) to every build; the old ones are mostly
        settled dead ends, and a one-line head is enough to know a thing was tried."""
        if len(posts) <= keep:
            return set()
        credits = self.credits() if credits is None else credits
        newest = {p["id"] for p in posts[-keep:]}
        out = set()
        for p in posts:
            t = self.tally(p["id"], credits)
            if p["id"] not in newest and not t["confirmed"] and not t["like"]:
                out.add(p["id"])
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    sub = ap.add_subparsers(dest="op", required=True)
    a = sub.add_parser("post"); a.add_argument("--as", dest="who", required=True)
    a.add_argument("--kind", required=True, choices=KINDS); a.add_argument("--category"); a.add_argument("text")
    u = sub.add_parser("used"); u.add_argument("--as", dest="who", required=True)
    u.add_argument("post"); u.add_argument("how")
    l = sub.add_parser("list"); l.add_argument("--round", type=int); l.add_argument("--as", dest="who")
    l.add_argument("--category"); l.add_argument("--all", action="store_true")
    fd = sub.add_parser("feed"); fd.add_argument("--as", dest="who")
    ib = sub.add_parser("inbox"); ib.add_argument("--as", dest="who")
    sh = sub.add_parser("show"); sh.add_argument("--as", dest="who"); sh.add_argument("post", nargs="+")
    sub.add_parser("categories")
    ch = sub.add_parser("choose"); ch.add_argument("--as", dest="who", required=True); ch.add_argument("category")
    o = ap.parse_args()
    b = Board(o.dir)
    # A competitor run by the runner has its label and its own round in the environment: then
    # it reads under the category rule, as itself only.
    me, my_round = os.environ.get("COMPETE_LABEL"), os.environ.get("COMPETE_ROUND")
    who = getattr(o, "who", None)
    if me and who and who != me:
        raise SystemExit(f"you are {me}")
    who = who or me
    rnd = int(my_round) if my_round and my_round.isdigit() else b.current_round()
    ruled = bool(me and my_round)
    if o.op == "post":
        if o.kind == "open_problem":
            raise SystemExit("open problems are the judge's to post")
        p = b.post(o.who, o.kind, o.text, rnd=rnd if ruled else None, category=o.category)
        print(f"posted {p['id']}" + (f" under {p['category']}" if p.get("category") else "")
              + ": the judge reviews it (and its category), and the others see it from next round")
    elif o.op == "categories":
        for r in b.summary():
            print(f"- {r['name']}: {r['description'] or '(no description yet)'} ({r['posts']} posts, used {r['uses']} times)")
    elif o.op == "choose":
        cat = b.choose(who, rnd, o.category)
        print(f"{who} reads universal + {cat} posts this build: `list --as {who}` shows them" if cat
              else f"{who} reads universal posts only this build")
    elif o.op == "used":
        if any(p["id"] == o.post and p["author"] == o.who for p in b.posts()):
            raise SystemExit("you cannot credit your own post")
        pool = b.readable(who, rnd) if ruled else b.visible_before(b.current_round())
        if o.post not in {p["id"] for p in pool}:
            raise SystemExit("that post is not one you can read: only moderated posts in universal or your "
                             "chosen category count")
        b.credit(o.post, o.who, "used", o.how, rnd=rnd if ruled else None)
        print("credited; the judge confirms it against your diff")
    elif o.op in ("feed", "inbox"):
        import feed as feed_mod
        if not who:
            raise SystemExit("--as <your label>")
        if b.mode() != "feed":
            raise SystemExit(f"this board is in {b.mode()} mode: no personal feed or inbox (`list --as {who}`)")
        posts = [p for p in b.posts() if p["status"] in ("visible", "rewritten")]
        if o.op == "inbox":
            text = feed_mod.deliver_inbox(b, who, {p["id"]: p for p in posts}, rnd)
            print(text or "Nothing urgent for you.")
        else:
            uni, mine, sc = feed_mod.feed_for(b, who, posts)
            print("Universal:\n" + (b.render(uni) or "(none yet)"))
            print(f"\nYour feed ({len(mine)} posts{', best first' if sc else ', unscored so far: every other post'}):")
            for p in mine:
                print(b.render([p]) + (f"  [relevance {sc[p['id']]:.2f}/2]" if p["id"] in sc else ""))
            if not mine:
                print("(nothing above the relevance threshold yet)")
            print(f"\nAny other moderated post: `list --as {who} --all`, or `show <id>`.")
    elif o.op == "show":
        # moderated posts only: a pending post is shown to nobody until the judge has seen it
        pool = b.readable(who, rnd) if (ruled or who) else [p for p in b.posts() if p["status"] in ("visible", "rewritten")]
        readable = {p["id"]: p for p in pool}
        hidden = [i for i in o.post if i not in readable and any(p["id"] == i for p in b.posts())]
        if hidden and who:
            raise SystemExit(f"{', '.join(hidden)}: not in universal or the category {who} chose this build")
        found = [readable[i] for i in o.post if i in readable]
        print(b.render(found) or "(no such post on the board yet)")
    else:
        if ruled or who:
            made, cat = b.choice(who, rnd)
            want = norm_category(o.category) if o.category else None
            if b.mode() != "categories":
                made = True   # nothing to choose: every moderated post is readable
            elif want and want not in (UNIVERSAL, cat):
                raise SystemExit(f"{who} reads universal + {cat or 'nothing else'} this build, not {want}"
                                 + ("" if made else f": choose first (`choose --as {who} {want}`)"))
            if o.all and b.mode() == "categories":
                raise SystemExit("--all is for feed and broadcast boards: this one reads by category")
            posts = [p for p in b.readable(who, rnd) if not want or category_of(p) == want]
            note = "" if made else f"\n(no category chosen yet this build: `choose --as {who} <category>` adds one)"
            print((b.render(posts) or "(no posts yet)") + note)
        else:
            rnd = o.round or b.current_round()
            posts = b.visible_before(rnd)
            if o.category:
                posts = [p for p in posts if category_of(p) == norm_category(o.category)]
            print(b.render(posts) or "(no posts yet)")


if __name__ == "__main__":
    main()
