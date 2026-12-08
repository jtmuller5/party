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

CLI, for competitors (their prompt gives them the exact commands):

  board.py <competition dir> post --as P1 --kind finding "text"
  board.py <competition dir> used --as P1 <post id> "how you used it"
  board.py <competition dir> list [--round N]
  board.py <competition dir> show <post id> [...]   # a post the prompt shortened, in full
"""
import argparse, datetime as dt, fcntl, json, pathlib, secrets, sys

KINDS = ("finding", "dead_end", "open_problem")
MAX_POSTS_PER_ROUND = 5
MAX_TEXT = 1200


SHORT_CHARS = 160   # a shortened post in a prompt
FULL_POSTS = 30     # posts a prompt shows in full before older ones are shortened


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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

    def current_round(self):
        try:
            import yaml
            return int(yaml.safe_load((self.dir / "competition.yaml").read_text()).get("round") or 0)
        except Exception:
            return 0

    def post(self, author, kind, text, rnd=None, status="pending"):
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
            lines.append(f"- [{p['id']}] {p['kind']} by {p['author']} (round {p['round']}; "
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
    a.add_argument("--kind", required=True, choices=KINDS); a.add_argument("text")
    u = sub.add_parser("used"); u.add_argument("--as", dest="who", required=True)
    u.add_argument("post"); u.add_argument("how")
    l = sub.add_parser("list"); l.add_argument("--round", type=int)
    sh = sub.add_parser("show"); sh.add_argument("post", nargs="+")
    o = ap.parse_args()
    b = Board(o.dir)
    if o.op == "post":
        if o.kind == "open_problem":
            raise SystemExit("open problems are the judge's to post")
        p = b.post(o.who, o.kind, o.text)
        print(f"posted {p['id']}: the judge reviews it, and the others see it from next round")
    elif o.op == "used":
        if any(p["id"] == o.post and p["author"] == o.who for p in b.posts()):
            raise SystemExit("you cannot credit your own post")
        if o.post not in {p["id"] for p in b.visible_before(b.current_round())}:
            raise SystemExit("that post is not on the board yet: only posts from earlier rounds count")
        b.credit(o.post, o.who, "used", o.how)
        print("credited; the judge confirms it against your diff")
    elif o.op == "show":
        # moderated posts only: a pending post is shown to nobody until the judge has seen it
        readable = {p["id"]: p for p in b.posts() if p["status"] in ("visible", "rewritten")}
        found = [readable[i] for i in o.post if i in readable]
        print(b.render(found) or "(no such post on the board yet)")
    else:
        rnd = o.round or b.current_round()
        print(b.render(b.visible_before(rnd)) or "(no posts yet)")


if __name__ == "__main__":
    main()
