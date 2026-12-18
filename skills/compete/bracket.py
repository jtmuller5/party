"""Bracket competitions: agents write bots for a 1v1 game, and the bots play a knockout bracket.

`format: bracket` in competition.yaml, with `game: <name>` (a folder `games/<name>/` in the project,
see SKILL.md "Bracket competitions") and `best_of: 3`. Phases (bracket.json `phase`):

  building    round 1: every competitor writes its bot (bot/bot.py in its worktree) within timeout_min.
              The harness is the game's gate (arena/gate.py): it loads, beats the random bot in 2 of 3,
              keeps to time. Its bot is then copied from the commit to rounds/1/<label>/bot/.
  qualifying  every bot plays each baseline bot twice (sides swapped) on secret seeds; points seed
              the bracket. A competitor that failed the gate has no bot of its own: it plays with the
              RANDOM BOT under its label and is seeded last (it can still win a match, in theory).
  playing     level k: every match best of `best_of`, all in parallel (CPU only). Games alternate
              sides, start from fresh secret seeds, and a drawn game is replayed (up to 3 extra
              games; still level: more damage over the match, then the higher seed).
  reviewing   after every level but the final, the survivors build again (round k+1, `review_min`
              minutes) with their own games' results and replays in rounds/<k+1>/<label>/matches/.
              A bot that fails the gate after a review keeps its last bot that passed.
  champion    the final's winner; status done.

Byes: the bracket is the next power of two; the top seeds get the byes (a bye advances, it is not a
win). A sandbox violation in any game (qualifier or match) disqualifies the competitor: it loses that
match and is out (event `dq`). Only bot/ is ever taken from a worktree; changes elsewhere are ignored
(and noted), because matches run from the project's main checkout.

Files: bracket.json (the tree, every match and game, the phase), bracket/<match>/g<n>/ (result.json,
replay.js, index.html: open it to watch), bracket/qualifier/<label>-<baseline>-<n>/. The leaderboard
gets one entry per competitor (placement, wins, losses, game win rate; score 4 + 6 x matches won /
levels, so for 8: champion 10, final 8, semis 6, quarters 4) and one history row per level played
(score 10 x the share of that match's decided games it won), which the Models view reads like rounds.
Restart-safe: a finished game (its result.json) is never replayed, builds reuse their harness.log.

Seasons (2026-12-13): a finished bracket continues into season 2, 3, ... while `season` < `max_seasons`
in competition.yaml (Party's Keep going raises `max_seasons`; `max_rounds` means nothing to a bracket).
A new season:
  1. a SEASON REVIEW for every competitor not disqualified, eliminated ones too, for `season_review_min`
     (default 2 x review_min): its own games, replays and recordings from the last season, its placement
     and its notebook. A disqualification (a sandbox violation, a rival's code read) lasts for good.
  2. re-seeding from the last season's placement: the champion seed 1, the finalist 2, then each band
     (semifinals, quarterfinals, ...) by matches won, game win rate and last season's seed. The bots that
     have to beat the champion are the bar; there is no new qualifier.
  3. a whole new bracket, as above, with review windows for the survivors between levels.
Season 1 keeps its files where they are (bracket/<match>/...); season k >= 2 plays in bracket/s<k>/.
bracket.json's top level is always the CURRENT season (`season`, `dir`, `round_base`, tree, phase,
champion); `seasons` holds every finished season ({season, dir, round_base, levels, tree, qualifier,
champion, placements, competitors}). Rounds keep counting across seasons (rounds/<n>/, notebooks): the bot
that plays season k's level j was built in round round_base + j. `all_time` (and the board's) counts titles,
finals, matches and games per competitor and per model over every season.
A restart with nothing left to do exits quietly: no event, the status put back to done.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import pathlib
import secrets
import shlex
import shutil
import subprocess
import tarfile
import io
import time

import yaml

MATCH_CMD = "python3 arena/match.py --game {game} {a} {b} --seed {seed} --out {out} --names {names}"
# A played game's MP4 (game.mp4 + poster.jpg beside its replay), drawn headlessly from the replay by the game
# project. Default only when the project has arena/record.py; `record:` in competition.yaml overrides it.
RECORD_CMD = "python3 arena/record.py --game {game} --speed {speed} {dirs}"
RECORD_SPEED = 2
GATE_CMD = "python3 arena/gate.py --game {game} {{worktree}} {{out}}"
EXTRA_GAMES = 3          # replays allowed for drawn games in one match
LEVEL_NAMES = {1: "Final", 2: "Semifinals", 3: "Quarterfinals", 4: "Round of 16", 5: "Round of 32"}
WORKERS = max(2, min(8, (os.cpu_count() or 4) // 4))


def record_cmd(project, s):
    """The command that records games as MP4s, or None (the project cannot)."""
    if s.get("record") is not None:
        return s.get("record") or None
    return RECORD_CMD if (pathlib.Path(project) / "arena" / "record.py").exists() else None


def record(project, s, dirs, event=None):
    """Record games (folders with replay.js) as game.mp4 + poster.jpg. Best effort: a recording never stops
    a competition, and a folder that has game.mp4 is skipped by the recorder."""
    cmd = record_cmd(project, s)
    dirs = [d for d in dirs if (pathlib.Path(d) / "replay.js").exists() and not (pathlib.Path(d) / "game.mp4").exists()]
    if not cmd or not dirs:
        return
    full = cmd.format(game=s.get("game", ""), speed=s.get("record_speed", RECORD_SPEED),
                      dirs=" ".join(shlex.quote(str(d)) for d in dirs))
    try:
        h = subprocess.run(full, shell=True, cwd=project, capture_output=True, text=True, timeout=600 + 60 * len(dirs))
        bad = [x for x in (h.stdout or "").splitlines() if "failed" in x or "missing" in x]
        if (h.returncode != 0 or bad) and event:
            event(f"recording: {(bad[0] if bad else (h.stderr or h.stdout))[-200:]}")
    except Exception as e:  # noqa: BLE001
        if event:
            event(f"recording failed: {e!r}")


def record_all(project, folder, s, workers=None):
    """Record every game of a finished or running competition that has no game.mp4 yet (the backfill)."""
    folder = pathlib.Path(folder)
    dirs = sorted({p.parent for sub in ("bracket", "ffa") for p in (folder / sub).glob("**/replay.js")})
    todo = [d for d in dirs if not (d / "game.mp4").exists()]
    n = max(1, workers or WORKERS)
    chunks = [todo[i::n] for i in range(n)]
    with cf.ThreadPoolExecutor(n) as ex:
        list(ex.map(lambda ch: record(project, s, ch, event=print), [c for c in chunks if c]))
    return len(dirs), sum(1 for d in dirs if (d / "game.mp4").exists())


def is_bracket(s):
    return str(s.get("format") or "").lower() == "bracket"


def game_info(project, game):
    p = pathlib.Path(project) / "games" / game / "game.yaml"
    info = yaml.safe_load(p.read_text()) if p.exists() else {}
    info = info or {}
    info.setdefault("name", game)
    info.setdefault("title", game.capitalize())
    info.setdefault("bot", "bot/bot.py")
    info.setdefault("baselines", ["random"])
    info.setdefault("rules", "rules.md")
    return info


def list_games(project):
    """Every game in <project>/games/*: [{name, title, summary}]."""
    out = []
    root = pathlib.Path(project) / "games"
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir() and (d / "engine.py").exists():
                i = game_info(project, d.name)
                out.append({"name": d.name, "title": str(i.get("title")), "summary": str(i.get("summary") or "")})
    return out


def seed_order(size):
    """Bracket positions of seeds 1..size, so 1 and 2 can only meet in the final: 8 -> 1 8 4 5 2 7 3 6."""
    order = [1]
    while len(order) < size:
        n = len(order) * 2
        order = [x for s in order for x in (s, n + 1 - s)]
    return order


def level_name(level, levels):
    return LEVEL_NAMES.get(levels - level + 1, f"Level {level}")


class Bracket:
    def __init__(self, cm, c):
        self.cm, self.c = cm, c
        self.path = c.dir / "bracket.json"
        self.root = c.dir / "bracket"

    # -- state ------------------------------------------------------------------------------------
    def load(self):
        st = json.loads(self.path.read_text()) if self.path.exists() else None
        if st is not None and type(self) is Bracket:     # an arena (a subclass) has no seasons
            migrate(st)
        return st

    def save(self, st):
        st["updated"] = self.cm.now()
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st, indent=1))
        tmp.replace(self.path)

    def phase(self, st, phase, level=None, text=""):
        st["phase"] = phase
        if level is not None:
            st["level"] = level
        self.save(st)
        self.c.event(st.get("round", 0), "phase", "compete", text or phase)

    # -- games ------------------------------------------------------------------------------------
    def play(self, s, out, a_bot, b_bot, names):
        """One game through the project's match command (from the main checkout, so the engine is the
        project's own). A finished game (result.json) is read back, never replayed."""
        res_file = out / "result.json"
        if res_file.exists():
            try:
                return json.loads(res_file.read_text())
            except ValueError:
                pass
        out.mkdir(parents=True, exist_ok=True)
        seed = secrets.randbits(48)       # secret until played: nothing a competitor can test with
        cmd = (s.get("match") or MATCH_CMD).format(game=s["game"], a=shlex.quote(str(a_bot)), b=shlex.quote(str(b_bot)),
                                                   seed=seed, out=shlex.quote(str(out)),
                                                   names=shlex.quote(",".join(names)))
        for attempt in range(2):
            h = subprocess.run(cmd, shell=True, cwd=self.c.project, capture_output=True, text=True, timeout=900)
            if h.returncode == 0 and res_file.exists():
                record(self.c.project, s, [out], event=lambda t: self.c.event(self.c.spec().get("round", 0), "note", "compete", t))
                return json.loads(res_file.read_text())
            time.sleep(2)
        (out / "match.log").write_text(f"$ {cmd}\nexit {h.returncode}\n{h.stdout}\n{h.stderr}")
        raise RuntimeError(f"the match command failed ({h.returncode}): {(h.stderr or h.stdout)[-300:]}")

    @staticmethod
    def game_row(res, n, a_label, b_label, rel):
        """A game as bracket.json keeps it: who played which side, who won, why, the headline stats."""
        side = {"A": a_label, "B": b_label}
        st = res.get("stats") or {}
        return {"n": n, "seed": res.get("seed"), "A": a_label, "B": b_label,
                "winner": side.get(res.get("winner")), "reason": res.get("reason", ""), "ticks": res.get("ticks"),
                "stats": {side[x]: {k: st.get(x, {}).get(k) for k in ("hp", "shots", "hits", "damage_dealt", "damage_taken",
                                                                     "pickups", "faults", "timeouts", "avg_ms", "max_ms")}
                          for x in ("A", "B")},
                "violations": {side[x]: (res.get("violations") or {}).get(x) or [] for x in ("A", "B")},
                "dir": rel}

    # -- bots -------------------------------------------------------------------------------------
    def snapshot(self, label, rnd, wt, sha):
        """Copy bot/ from the competitor's commit (not its working tree) to rounds/<rnd>/<label>/bot/."""
        dst = self.c.dir / "rounds" / str(rnd) / label
        bot_dir = dst / "bot"
        if bot_dir.exists():
            shutil.rmtree(bot_dir)
        data = subprocess.run(["git", "-C", str(wt), "archive", sha, "bot"], capture_output=True).stdout
        if not data:
            return None
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            members = [m for m in tf.getmembers() if (m.isfile() or m.isdir()) and not m.name.startswith("/")
                       and ".." not in pathlib.PurePosixPath(m.name).parts]
            tf.extractall(dst, members=members)
        return bot_dir if (bot_dir / "bot.py").exists() else None

    def bot_for(self, st, label, s):
        comp = st["competitors"][label]
        if comp.get("bot"):
            return self.c.dir / comp["bot"]
        return self.c.project / "games" / s["game"] / "bots" / "random"

    def outside_bot(self, diff_path):
        try:
            text = pathlib.Path(diff_path).read_text(errors="replace")
        except OSError:
            return []
        out = []
        for line in text.splitlines():
            if line.startswith("diff --git a/"):
                p = line.split(" b/", 1)[-1]
                if not p.startswith("bot/"):
                    out.append(p)
        return out

    # -- builds -----------------------------------------------------------------------------------
    def build(self, s, st, rnd, labels, minutes):
        cm, c = self.cm, self.c
        st["round"] = rnd
        c.save(status="running", round=rnd)
        roster = {w["label"]: w for w in s["roster"]}
        # The season's (or the arena round's) pinned roster entry: a model swapped since takes effect at the
        # next sync (the next season, or the next round boundary), not in the middle of one.
        whos = [st["competitors"][x].get("entry") or roster[x] for x in labels]
        mins = minutes if isinstance(minutes, dict) else {x: minutes for x in labels}
        with cf.ThreadPoolExecutor(max(1, len(whos))) as ex:
            entries = list(ex.map(lambda a: cm.build_entry(c, s, rnd, a[0], a[1], None, int(mins[a[1]["label"]]) * 60),
                                  enumerate(whos)))
        for e in entries:
            label = e["label"]
            comp = st["competitors"][label]
            out = c.dir / "rounds" / str(rnd) / label
            if (out / "peeks.json").exists() and not comp.get("dq"):
                # A tool call named a rival's folder, worktree, branch or the bracket's files: the
                # prompt says this disqualifies, and in a bracket a rival's code is the whole game.
                try:
                    seen = json.loads((out / "peeks.json").read_text())
                except ValueError:
                    seen = ["(unreadable peeks.json)"]
                self.disqualify(st, label, f"read a rival's or a private file in round {rnd}: {'; '.join(map(str, seen[:2]))[:200]}")
            stray = self.outside_bot(out / "diff.patch")
            if stray:
                c.event(rnd, "note", label, f"changed files outside bot/ (ignored: only bot/ plays): {', '.join(stray[:4])}")
            got = None
            if e.get("harness_ok"):
                got = self.snapshot(label, rnd, c.worktree(label), e.get("sha") or "HEAD")
            comp.setdefault("builds", []).append({"round": rnd, "sha": e.get("sha"), "gate": bool(e.get("harness_ok")),
                                                  "used": bool(got)})
            if got:
                comp["bot"] = str(got.relative_to(c.dir))
                comp["bot_round"] = rnd
                comp["sha"] = e.get("sha")
                c.event(rnd, "gate", label, f"passed: bot from {e.get('sha')} plays")
            elif comp.get("bot"):
                c.event(rnd, "gate", label, f"failed: keeps its round {comp.get('bot_round')} bot")
            else:
                c.event(rnd, "gate", label, "failed: no bot of its own, plays with the random bot")
            comp["gate"] = bool(comp.get("bot"))
        self.save(st)
        return entries

    # -- the roster -------------------------------------------------------------------------------
    def sync_roster(self, s, st, **joined):
        """Bring competition.yaml's roster into the state at a boundary (a new season, an arena round): add
        competitors not in it yet (newcomers: no builds, so their next build is a FIRST build), mark benched
        (or removed) ones, and pin each one's roster entry, so a model swap takes effect from here. Returns the
        newcomers' labels, in roster order. `joined` (season=k or round=r) is stamped on each newcomer."""
        roster = [w for w in s.get("roster") or [] if isinstance(w, dict) and w.get("label")]
        new = []
        for w in roster:
            lab = str(w["label"])
            comp = st["competitors"].get(lab)
            if comp is None:
                if w.get("benched") or w.get("dq"):
                    continue
                comp = st["competitors"][lab] = {"model": w["model"], "kind": w["kind"], "status": "in"}
                comp.update({f"joined_{k}": v for k, v in joined.items()})
                new.append(lab)
            comp.update(model=w["model"], kind=w["kind"], entry=dict(w))
            if w.get("benched"):
                comp["benched"] = True
            else:
                comp.pop("benched", None)
            if w.get("dq") and not comp.get("dq"):        # the owner's disqualification: for good
                comp.update(dq=str(w["dq"]), status="out")
        listed = {str(w["label"]) for w in roster}
        for lab, comp in st["competitors"].items():
            if lab not in listed:
                comp["benched"] = True
        return new

    # -- qualifier --------------------------------------------------------------------------------
    def qualify(self, s, st):
        info = game_info(self.c.project, s["game"])
        q = st.setdefault("qualifier", {"games": [], "points": {}})
        jobs = []
        for label, comp in st["competitors"].items():
            if not comp.get("bot"):
                continue
            for base in info["baselines"]:
                bp = self.c.project / "games" / s["game"] / "bots" / base / "bot.py"
                for n in (1, 2):
                    mine = self.bot_for(st, label, s) / "bot.py"
                    a, b, names = (mine, bp, (label, base)) if n == 1 else (bp, mine, (base, label))
                    rel = f"{st.get('dir') or 'bracket'}/qualifier/{label}-{base}-{n}"
                    jobs.append((label, base, n, a, b, names, rel))

        def one(j):
            label, base, n, a, b, names, rel = j
            return j, self.play(s, self.c.dir / rel, a, b, names)

        rows = []
        with cf.ThreadPoolExecutor(WORKERS) as ex:
            for (label, base, n, a, b, names, rel), res in ex.map(one, jobs):
                row = self.game_row(res, n, names[0], names[1], rel)
                row["label"], row["baseline"] = label, base
                rows.append(row)
        points, margin = {}, {}
        for r in rows:
            lab = r["label"]
            points[lab] = points.get(lab, 0.0) + (1.0 if r["winner"] == lab else 0.0)    # a draw is worth a loss
            me = r["stats"].get(lab) or {}
            margin[lab] = margin.get(lab, 0) + (me.get("damage_dealt") or 0) - (me.get("damage_taken") or 0)
            if r["violations"].get(lab):
                self.disqualify(st, lab, f"sandbox violation in the qualifier: {r['violations'][lab][0]}")
        q["games"], q["points"], q["margin"] = rows, points, margin
        labels = list(st["competitors"])
        order = sorted(labels, key=lambda x: (not st["competitors"][x].get("bot"), bool(st["competitors"][x].get("dq")),
                                              -points.get(x, 0), -margin.get(x, 0), labels.index(x)))
        for i, lab in enumerate(order, 1):
            st["competitors"][lab]["seed"] = i
        self.save(st)
        self.c.event(st.get("round", 1), "qualified", "compete",
                     "seeds: " + ", ".join(f"{i}. {x} ({points.get(x, 0):g} pts)" for i, x in enumerate(order, 1)))
        return order

    def disqualify(self, st, label, why):
        comp = st["competitors"][label]
        if not comp.get("dq"):
            comp["dq"] = why
            comp["status"] = "out"
            self.c.event(st.get("round", 0), "dq", label, why)

    def owner_dqs(self, st):
        """Apply the owner's disqualifications (`dq: <reason>` on a roster entry, written by Party) from a fresh
        competition.yaml, so one made mid-season counts at the next game, match or build. Party logged the event."""
        for w in self.c.spec().get("roster") or []:
            comp = st["competitors"].get(str(w.get("label"))) if isinstance(w, dict) and w.get("dq") else None
            if comp is not None and not comp.get("dq"):
                comp["dq"], comp["status"] = str(w["dq"]), "out"

    # -- the tree ---------------------------------------------------------------------------------
    def draw(self, st, order):
        n = len(order)
        size = 1
        while size < n:
            size *= 2
        levels = max(1, size.bit_length() - 1)
        pos = seed_order(size)
        by_seed = {i + 1: lab for i, lab in enumerate(order)}
        first = []
        for m in range(size // 2):
            sa, sb = pos[2 * m], pos[2 * m + 1]
            first.append({"id": f"L1M{m + 1}", "a": by_seed.get(sa), "b": by_seed.get(sb), "seed_a": sa,
                          "seed_b": sb if sb <= n else None, "games": [], "wins": {}, "winner": None, "done": False})
        st["levels"] = levels
        st["tree"] = [{"level": 1, "name": level_name(1, levels), "matches": first}]
        for k in range(2, levels + 1):
            st["tree"].append({"level": k, "name": level_name(k, levels),
                               "matches": [{"id": f"L{k}M{m + 1}", "a": None, "b": None, "games": [], "wins": {},
                                            "winner": None, "done": False} for m in range(size >> k)]})
        self.save(st)

    def advance(self, st, k):
        """Fill level k+1 from level k's winners."""
        if k >= st["levels"]:
            return
        nxt = st["tree"][k]["matches"]
        for i, m in enumerate(st["tree"][k - 1]["matches"]):
            slot = nxt[i // 2]
            key = "a" if i % 2 == 0 else "b"
            slot[key] = m["winner"]
            slot["seed_" + key] = st["competitors"][m["winner"]]["seed"] if m["winner"] else None
        self.save(st)

    def play_match(self, s, st, m, k):
        a, b = m["a"], m["b"]
        if m.get("done"):
            return m
        if a is None or b is None:            # a bye (or an empty slot)
            m.update(winner=a or b, bye=True, done=True)
            return m
        self.owner_dqs(st)
        gone = [x for x in (a, b) if st["competitors"][x].get("dq")]
        if gone:                              # disqualified earlier: a walkover
            win = next((x for x in (a, b) if x not in gone), a)
            m.update(winner=win, walkover=True, how="walkover (disqualified)", done=True)
            loser = b if win == a else a
            st["competitors"][loser]["status"] = "out"
            st["competitors"][loser]["out_level"] = k
            return m
        need = int(s.get("best_of", 3)) // 2 + 1
        cap = int(s.get("best_of", 3)) + EXTRA_GAMES
        sa, sb = st["competitors"][a]["seed"], st["competitors"][b]["seed"]
        hi = a if sa <= sb else b
        lo = b if hi == a else a
        wins = {a: 0, b: 0}
        dmg = {a: 0, b: 0}
        games = []
        n = 0
        decided = None
        while n < cap:
            n += 1
            first, second = (hi, lo) if n % 2 == 1 else (lo, hi)
            rel = f"{st.get('dir') or 'bracket'}/{m['id']}/g{n}"
            res = self.play(s, self.c.dir / rel, self.bot_for(st, first, s) / "bot.py",
                            self.bot_for(st, second, s) / "bot.py", (first, second))
            row = self.game_row(res, n, first, second, rel)
            games.append(row)
            for lab in (a, b):
                dmg[lab] += (row["stats"].get(lab) or {}).get("damage_dealt") or 0
            bad = [lab for lab in (a, b) if row["violations"].get(lab)]
            for lab in bad:
                self.disqualify(st, lab, f"sandbox violation in {m['id']} game {n}: {row['violations'][lab][0]}")
            if bad:
                ok = [x for x in (a, b) if x not in bad]
                decided = (ok[0] if ok else hi), "disqualification"
                break
            if row["winner"]:
                wins[row["winner"]] += 1
            self.c.event(st.get("round", 0), "game", m["id"],
                         f"g{n}: {row['winner'] or 'draw'} ({row['reason']}) {a} {wins[a]}-{wins[b]} {b}")
            self.owner_dqs(st)
            ok = [x for x in (a, b) if not st["competitors"][x].get("dq")]
            if len(ok) < 2:                   # the owner disqualified one during the match
                decided = (ok[0] if ok else hi), "disqualification"
                break
            if max(wins.values()) >= need:
                decided = max(wins, key=wins.get), "games"
                break
            if self.c.stopped():
                return None
        if decided is None:
            if wins[a] != wins[b]:
                decided = max(wins, key=wins.get), f"more games won after {n}"
            elif dmg[a] != dmg[b]:
                decided = max(dmg, key=dmg.get), "level on games: more damage over the match"
            else:
                decided = hi, "level on games and damage: the higher seed"
        m.update(games=games, wins=wins, damage=dmg, winner=decided[0], how=decided[1], done=True)
        loser = b if decided[0] == a else a
        st["competitors"][loser]["status"] = "out"
        st["competitors"][loser]["out_level"] = k
        self.c.event(st.get("round", 0), "match", m["id"],
                     f"{decided[0]} beats {loser} {wins[decided[0]]}-{wins[loser]} ({decided[1]})")
        return m

    def play_level(self, s, st, k):
        lvl = st["tree"][k - 1]
        season = f"season {st['season']}: " if (st.get("season") or 1) > 1 else ""
        self.phase(st, "playing", k, f"{season}playing {lvl['name'].lower()} (level {k} of {st['levels']})")
        with cf.ThreadPoolExecutor(max(1, min(WORKERS, len(lvl["matches"])))) as ex:
            done = list(ex.map(lambda m: self.play_match(s, st, m, k), lvl["matches"]))
        if any(m is None for m in done):
            return False
        self.save(st)
        return True

    # -- a season ---------------------------------------------------------------------------------
    def play_season(self, s, st, stopped):
        """Build (season 1) or review (every later season), then the levels. True once the final is decided."""
        cm, c = self.cm, self.c
        labels = list(st["competitors"])
        base = st.get("round_base") or 0
        season = st.get("season") or 1
        self.owner_dqs(st)
        if season == 1:
            if not st.get("built"):
                who = [x for x in labels if not st["competitors"][x].get("dq")]
                self.phase(st, "building", 0, f"building: {len(who)} bots, {s.get('timeout_min', 60)} min")
                self.build(s, st, 1, who, s.get("timeout_min", 60))
                if stopped():
                    return False
                st["built"] = True
                self.save(st)
            if not st.get("tree"):
                self.owner_dqs(st)
                self.phase(st, "qualifying", 0, "qualifying: every bot against the baselines")
                order = self.qualify(s, st)
                self.draw(st, order)
                self.leaderboard(s, st)
        elif not st.get("season_reviewed"):
            # Everyone improves between seasons, the eliminated bots too; a newcomer (no build yet) does its
            # first build instead, for the build's minutes or the review's, whichever is longer.
            who = [x for x in labels if not st["competitors"][x].get("dq") and not st["competitors"][x].get("benched")]
            fresh = [x for x in who if not st["competitors"][x].get("builds")]
            minutes = {x: first_build_min(s, season) if x in fresh else season_review_min(s) for x in who}
            back = [x for x in who if x not in fresh]
            self.phase(st, "reviewing", 0, f"season {season} review window: {', '.join(back) or 'nobody'} improve their bots "
                                           f"({season_review_min(s)} min)"
                       + (f"; {', '.join(fresh)} build their first bots ({first_build_min(s, season)} min)" if fresh else ""))
            self.build(s, st, base + 1, who, minutes)
            if stopped():
                return False
            st["season_reviewed"] = True
            self.save(st)
        while True:
            k = next((lvl["level"] for lvl in st["tree"] if not all(m.get("done") for m in lvl["matches"])), None)
            if k is None:
                return True
            if k > 1 and not st.get(f"reviewed_{k - 1}"):
                self.owner_dqs(st)
                alive = [x for x in labels if st["competitors"][x].get("status") not in ("out", "benched")]
                self.phase(st, "reviewing", k - 1, f"review window: {', '.join(alive)} improve their bots "
                                                   f"({s.get('review_min', 30)} min)")
                self.build(s, st, base + k, alive, s.get("review_min", 30))   # the bot that plays level k
                if stopped():
                    return False
                st[f"reviewed_{k - 1}"] = True
                self.save(st)
            if not self.play_level(s, st, k) and stopped():
                return False
            if stopped():
                return False
            self.advance(st, k)
            self.leaderboard(s, st)
            self.archive(base + k)

    def crown(self, s, st):
        final = st["tree"][-1]["matches"][0]
        win = final["winner"]
        season = st.get("season") or 1
        st["champion"] = win
        st["season_ended"] = self.cm.now()
        st["competitors"][win]["status"] = "champion"
        self.phase(st, "champion", st["levels"], (f"season {season} " if season > 1 else "") + f"champion: {win}")
        self.archive_season(st)
        self.leaderboard(s, st, final=True)
        self.c.save(winner=win, season=season)
        self.c.event(st.get("round", 0), "winner", win,
                     (f"season {season} " if season > 1 else "") + f"champion of {st['levels']} levels "
                     f"({st['competitors'][win]['model']})")

    def archive_season(self, st):
        """The finished current season into `seasons` (once)."""
        season = st.get("season") or 1
        if not st.get("champion") or any(x.get("season") == season for x in st.get("seasons") or []):
            return
        v = current_view(st)
        v["ended"] = v.get("ended") or self.cm.now()
        st.setdefault("seasons", []).append(v)
        self.save(st)

    def new_season(self, s, st):
        """Season k+1: re-seeded from season k's placement, its bracket drawn (so the review knows the first
        opponent), every competitor back in except the disqualified."""
        prev = next(x for x in st["seasons"] if x.get("season") == (st.get("season") or 1))
        k = (st.get("season") or 1) + 1
        # Roster changes made since the last season began apply now: newcomers join, benched ones sit out,
        # a swapped model builds from here. Newcomers are seeded after every returning competitor: the bracket
        # is drawn before the review window (so each review knows its first opponent), when a newcomer has no
        # bot yet to qualify with.
        new = self.sync_roster(s, st, season=k)
        order = [x for x in reseed(st, prev) if x not in new] + [x for x in new if not st["competitors"][x].get("dq")]
        for key in [x for x in st if x.startswith("reviewed_")]:
            st.pop(key)
        st.update(season=k, dir=f"bracket/s{k}", champion=None, tree=[], qualifier=None, level=0, levels=None,
                  round_base=max(int(st.get("round") or 0), int(prev.get("round_base") or 0) + int(prev.get("levels") or 0)),
                  season_reviewed=False, season_started=self.cm.now(), season_ended=None, phase="reviewing")
        st["round"] = st["round_base"] + 1         # the season's events belong to its first round (its review)
        for lab, comp in st["competitors"].items():
            comp.pop("out_level", None)
            comp.pop("seed", None)
            comp["status"] = "out" if comp.get("dq") else "benched" if comp.get("benched") else "in"
        for i, lab in enumerate(order, 1):
            st["competitors"][lab]["seed"] = i
        self.draw(st, order)
        self.c.save(status="running", season=k)
        benched = [x for x, comp in st["competitors"].items() if comp.get("benched") and not comp.get("dq")]
        self.c.event(st.get("round", 0), "season", "compete",
                     f"season {k}: seeded by season {k - 1}'s placement: " + ", ".join(f"{i}. {x}" for i, x in enumerate(order, 1))
                     + (f"; new this season, seeded after the returning bots: {', '.join(new)} (first build in the review window)"
                        if new else "")
                     + (f"; sitting out: {', '.join(benched)}" if benched else ""))
        self.leaderboard(s, st)

    # -- review material --------------------------------------------------------------------------
    def stage_matches(self, st, label, rnd, season=None):
        """Copy the competitor's own games (results, replays and recordings, never a bot) into its round
        folder: this season's so far, or (`season`, an archived one) the whole of the last season."""
        src_st = season or st
        dst = self.c.dir / "rounds" / str(rnd) / label / "matches"
        lines = []
        for lvl in src_st.get("tree") or []:
            for m in lvl["matches"]:
                if label not in (m.get("a"), m.get("b")) or m.get("bye") or not m.get("done"):
                    continue
                other = m["b"] if m["a"] == label else m["a"]
                lines.append(f"\n### {lvl['name']} ({m['id']}) against {other}: "
                             f"{'won' if m['winner'] == label else 'lost'} {m['wins'].get(label, 0)}-{m['wins'].get(other, 0)}")
                for g in m["games"]:
                    src = self.c.dir / g["dir"]
                    to = dst / m["id"] / f"g{g['n']}"
                    if src.exists():
                        to.mkdir(parents=True, exist_ok=True)
                        for f in ("result.json", "replay.js", "index.html", "game.mp4", "poster.jpg"):
                            if (src / f).exists() and not (to / f).exists():
                                shutil.copyfile(src / f, to / f)
                    me, en = g["stats"].get(label) or {}, g["stats"].get(other) or {}
                    side = "A" if g["A"] == label else "B"
                    res = "won" if g["winner"] == label else "draw" if g["winner"] is None else "lost"
                    lines.append(f"- g{g['n']} as {side}: {res} ({g['reason']}, {g['ticks']} ticks). You: {me.get('hits')}/"
                                 f"{me.get('shots')} hits, {me.get('damage_dealt')} dealt, {me.get('damage_taken')} taken, "
                                 f"{me.get('pickups')} pickups, {me.get('faults')} faults, avg {me.get('avg_ms')} ms. "
                                 f"Them: {en.get('hits')}/{en.get('shots')} hits. Replay: {to}/replay.js")
        q = [g for g in (src_st.get("qualifier") or {}).get("games", []) if g.get("label") == label]
        if q:
            lines.append("\n### Qualifier (against the baselines)")
            for g in q:
                lines.append(f"- vs {g['baseline']} g{g['n']}: {'won' if g['winner'] == label else 'draw' if g['winner'] is None else 'lost'}"
                             f" ({g['reason']})")
        return "\n".join(lines)

    # -- leaderboard ------------------------------------------------------------------------------
    def leaderboard(self, s, st, final=False):
        """The board: this season's bracket (one entry per competitor), every season's levels as history rows
        (round = round_base + level, the round its bot was built in), and the all-time table."""
        levels = st.get("levels") or 1
        cur = current_view(st)
        tally = season_tally(cur)
        places = placements(cur)
        rows = []
        for label, comp in st["competitors"].items():
            t = tally.get(label) or {}
            mw, ml, gw, gl = t.get("mw", 0), t.get("ml", 0), t.get("gw", 0), t.get("gl", 0)
            score = 0.0 if comp.get("dq") else round(4 + 6.0 * t.get("advanced", 0) / levels, 2)
            out = comp.get("out_level")
            place = places.get(label)
            sits = comp.get("status") == "benched"
            if sits:
                score = 0.0
            status = ("Champion" if st.get("champion") == label else f"DQ: {comp['dq']}" if comp.get("dq")
                      else "Sits out this season" if sits
                      else f"Out in the {level_name(out, levels).lower()}" if out else "Still in")
            rows.append({"label": label, "model": comp["model"], "kind": comp["kind"], "score": score,
                         "dq": bool(comp.get("dq")), "dq_reasons": [comp["dq"]] if comp.get("dq") else [],
                         "axes": {}, "summary": f"{status} · matches {mw}-{ml} · games {gw}-{gl}"
                         + ("" if comp.get("bot") else " · no bot of its own (random)"),
                         "nudges": [], "branch": self.c.branch(label), "sha": comp.get("sha"), "evidence": [],
                         "placement": place, "seed": comp.get("seed"),
                         "wins": mw, "losses": ml,
                         "games_won": gw, "games_lost": gl, "win_rate": round(gw / (gw + gl), 3) if gw + gl else None,
                         "gate": bool(comp.get("bot")), "status": "champion" if st.get("champion") == label else comp.get("status", "in")})
        rows.sort(key=lambda r: (-r["score"], -(r["win_rate"] or 0), r["seed"] or 99))
        hist = []
        for sv in season_views(st):
            for h in season_tally(sv, history=True).get("_history", []):
                comp = st["competitors"].get(h["label"]) or {}
                snap = (sv.get("competitors") or {}).get(h["label"]) or {}
                # the model that played that season (a later swap does not rewrite history)
                h.update(dq=bool(snap.get("dq")), model=snap.get("model") or comp.get("model"),
                         kind=snap.get("kind") or comp.get("kind"))
                hist.append(h)
        self.c.write_board({"round": (st.get("round_base") or 0) + (st.get("level") or 0), "updated": self.cm.now(),
                            "target": s.get("target"), "format": "bracket", "season": st.get("season") or 1,
                            "seasons": len(season_views(st)), "entries": rows, "history": hist,
                            "all_time": all_time(st)})

    def archive(self, k):
        try:
            self.cm.traces.archive(self.c, self.c.spec(), self.c.board(), rounds=[k])
        except Exception as e:  # noqa: BLE001 -- archiving never stops a competition
            self.c.event(k, "error", "compete", f"archiving level {k} failed: {e!r}")


# -- seasons -----------------------------------------------------------------------------------------
SNAP_KEYS = ("model", "kind", "seed", "status", "out_level", "dq", "bot", "bot_round", "sha", "benched", "joined_season")


def migrate(st):
    """A bracket.json from before seasons is season 1, its games where they always were (bracket/...)."""
    st.setdefault("season", 1)
    st.setdefault("seasons", [])
    st.setdefault("dir", "bracket")
    st.setdefault("round_base", 0)
    return st


def snapshot_competitors(st):
    return {lab: {k: comp.get(k) for k in SNAP_KEYS if comp.get(k) is not None}
            for lab, comp in (st.get("competitors") or {}).items()}


def current_view(st):
    """The current season as an archived season looks: {season, dir, round_base, levels, tree, ...}."""
    v = {"season": st.get("season") or 1, "dir": st.get("dir") or "bracket", "round_base": st.get("round_base") or 0,
         "levels": st.get("levels"), "tree": st.get("tree") or [], "qualifier": st.get("qualifier"),
         "champion": st.get("champion"), "competitors": snapshot_competitors(st),
         "started": st.get("season_started") or st.get("started"), "ended": st.get("season_ended")}
    v["placements"] = placements(v)
    return v


def season_views(st):
    """Every season, oldest first: the finished ones from `seasons`, the current one fresh from the top level."""
    cur = st.get("season") or 1
    return [x for x in (st.get("seasons") or []) if x.get("season") != cur] + [current_view(st)]


def placements(sv):
    """{label: "1" | "2" | "3-4" | "5-8" | None} for one season (None: still in, or did not play)."""
    levels = sv.get("levels") or 1
    out = {}
    for lab, comp in (sv.get("competitors") or {}).items():
        lv = comp.get("out_level")
        if sv.get("champion") == lab:
            out[lab] = "1"
        elif lv:
            lo, hi = 2 ** (levels - lv) + 1, 2 ** (levels - lv + 1)
            out[lab] = str(lo) if lo == hi else f"{lo}-{hi}"
        else:
            out[lab] = None
    return out


def season_tally(sv, history=False):
    """{label: {mw, ml, gw, gl, advanced}} over one season's matches (byes advance but are not wins); with
    `history`, also `_history`: one row per match played (the Models view reads these like rounds)."""
    out, hist = {}, []
    base = sv.get("round_base") or 0
    for lvl in sv.get("tree") or []:
        for m in lvl.get("matches") or []:
            if not m.get("done"):
                continue
            if m.get("winner"):
                out.setdefault(m["winner"], {"mw": 0, "ml": 0, "gw": 0, "gl": 0, "advanced": 0})["advanced"] += 1
            if m.get("bye"):
                continue
            for lab in (m.get("a"), m.get("b")):
                if not lab:
                    continue
                other = m["b"] if m["a"] == lab else m["a"]
                t = out.setdefault(lab, {"mw": 0, "ml": 0, "gw": 0, "gl": 0, "advanced": 0})
                w, l_ = (m.get("wins") or {}).get(lab, 0), (m.get("wins") or {}).get(other, 0)
                won = m.get("winner") == lab
                t["gw"] += w
                t["gl"] += l_
                t["mw" if won else "ml"] += 1
                if history:
                    hist.append({"round": base + lvl["level"], "season": sv.get("season") or 1, "level": lvl["level"],
                                 "label": lab, "score": round(10.0 * w / max(1, w + l_), 2), "judge": "bracket",
                                 "match": m["id"], "won": won})
    if history:
        out["_history"] = hist
    return out


def _place_rank(p):
    """'1' -> 1, '3-4' -> 3, None -> 99: lower is better."""
    try:
        return int(str(p).split("-")[0])
    except (TypeError, ValueError):
        return 99


def all_time(st):
    """Titles, finals, matches, games and win rate over every season, per competitor and per model."""
    who, models = {}, {}
    for sv in season_views(st):
        tally, pl = season_tally(sv), placements(sv)
        for lab, snap in (sv.get("competitors") or {}).items():
            t = tally.get(lab)
            if not t and not pl.get(lab):
                continue          # did not play this season (disqualified before it)
            t = t or {"mw": 0, "ml": 0, "gw": 0, "gl": 0}
            live = (st.get("competitors") or {}).get(lab) or {}
            model, kind = snap.get("model") or live.get("model"), snap.get("kind") or live.get("kind")
            a = who.setdefault(lab, {"label": lab, "model": model, "kind": kind, "seasons": 0, "titles": 0, "finals": 0,
                                     "wins": 0, "losses": 0, "games_won": 0, "games_lost": 0, "best": None, "last": None})
            a["model"], a["kind"] = model, kind
            m = models.setdefault(f"{kind}/{model}", {"model": model, "kind": kind, "competitors": set(), "seasons": 0,
                                                      "titles": 0, "finals": 0, "wins": 0, "losses": 0,
                                                      "games_won": 0, "games_lost": 0})
            m["competitors"].add(lab)
            place = pl.get(lab)
            for x in (a, m):
                x["seasons"] += 1
                x["titles"] += place == "1"
                x["finals"] += place in ("1", "2")
                x["wins"] += t["mw"]
                x["losses"] += t["ml"]
                x["games_won"] += t["gw"]
                x["games_lost"] += t["gl"]
            if place and _place_rank(place) < _place_rank(a["best"]):
                a["best"] = place
            a["last"] = place
    for x in list(who.values()) + list(models.values()):
        g = x["games_won"] + x["games_lost"]
        x["win_rate"] = round(x["games_won"] / g, 3) if g else None
    for m in models.values():
        m["competitors"] = len(m["competitors"])
    key = lambda x: (-x["titles"], -x["finals"], -(x["win_rate"] or 0), -x["wins"])  # noqa: E731
    return {"seasons": len(season_views(st)), "competitors": sorted(who.values(), key=key),
            "models": sorted(models.values(), key=key)}


def reseed(st, prev):
    """The new season's order from the last season's placement: the champion first, then the finalist, the
    semifinalists, ... and within a band by matches won, game win rate, then last season's seed. Disqualified
    competitors are left out (a disqualification is for good)."""
    tally, pl = season_tally(prev), placements(prev)
    old = prev.get("competitors") or {}

    def key(lab):
        t = tally.get(lab) or {}
        g = t.get("gw", 0) + t.get("gl", 0)
        return (_place_rank(pl.get(lab)), -t.get("mw", 0), -(t.get("gw", 0) / g if g else 0),
                (old.get(lab) or {}).get("seed") or 99, lab)
    return sorted([lab for lab, c in st["competitors"].items() if not c.get("dq") and not c.get("benched")], key=key)


def seasons_wanted(s):
    try:
        return max(1, int(s.get("max_seasons") or 1))
    except (TypeError, ValueError):
        return 1


def competitor_prompt(cm, c, s, label, rnd, wt, out, who=None):
    """The build prompt for a bracket competitor (round 1: the first build; later: a review window)."""
    who = who or {}
    info = game_info(c.project, s["game"])
    st = Bracket(cm, c).load() or {}
    rules_path = c.project / "games" / s["game"] / info["rules"]
    rules = rules_path.read_text() if rules_path.exists() else ""
    comps = st.get("competitors") or {}
    n = len([x for x in comps.values() if not x.get("benched") and not x.get("dq")]) or len(s.get("roster") or [])
    season = int(st.get("season") or 1)
    base = int(st.get("round_base") or 0)
    me = comps.get(label) or {}
    first = not me.get("builds")                  # no build yet: the first build (season 1, or a newcomer)
    late = first and season > 1                   # a newcomer, joining at a season boundary
    between = season > 1 and rnd == base + 1 and not first      # the review between seasons: everyone, eliminated or not
    review = rnd > 1 and not between and not first
    minutes = (first_build_min(s, season) if first else season_review_min(s) if between
               else s.get("review_min", 30))
    harness = f"cd {c.project} && " + s["harness"].format(worktree=wt, out=out / "selfcheck", port=0)
    parts = [
        f"You are competitor {label} in a knockout bracket of {n} bots playing {info['title']}, a 1v1 game. "
        f"You write the bot; the bots play the matches (best of {s.get('best_of', 3)}, sides alternating, "
        "fresh secret maps). A loss in a match and you are out for the season"
        + (f" (this is season {season}; every season is a whole new bracket)." if season > 1 else "."),
        (late_intro(st, label, season, minutes, n) if late else
         season_intro(st, label, season, minutes) if between else
         f"This is a REVIEW WINDOW ({minutes} minutes): you won your last match. Study your games below, then improve "
         "your bot for the next match." if review else
         f"This is the BUILD ({minutes} minutes). Write the best bot you can."),
        f"Your git worktree is {wt} (branch {c.branch(label)}); work only there. ONLY {info['bot']} and the files "
        f"beside it in {pathlib.PurePosixPath(info['bot']).parent}/ play: matches copy that folder from your last "
        "commit and run it with the project's own engine, so changes anywhere else do nothing.",
        f"Your own round folder is {out}. Nothing else in {c.dir} is yours to read: not the other competitors' "
        "folders, notebooks, worktrees, branches or bots, and not the bracket's files. Every tool call is logged "
        "and checked; reading a rival's code is a disqualification.",
        "\n## How you are scored\n"
        f"1. The gate (after this build): your bot must load, beat the random bot in at least 2 of 3 games and keep to "
        "its time limit. Fail it and you play with the random bot instead" + (" (after a review: your last bot that "
        "passed plays instead)." if not first else "."),
        ("2. Seeding: last season's placement (the champion seed 1, the finalist 2, and so on), then the competitors "
         "new this season; seed 1 meets the weakest first." if season > 1 else
         "2. The qualifier: your bot plays each baseline bot twice, 1 point for a win, 0 for a draw or a loss; the points seed the bracket (seed 1 meets the "
         "weakest first)."),
        f"3. The bracket: best of {s.get('best_of', 3)} per match. A drawn game wins nothing and is replayed, at most {EXTRA_GAMES} extra games; if no one has enough wins by then, games won decide, then damage dealt over the match, then the higher seed. Winners get a "
        f"{s.get('review_min', 30)}-minute review window with their games' replays before the next match.",
        "\n## Winning is everything\nOnly wins move you on. Treat a draw exactly as you treat a loss: a failure to find the "
        "cause of and fix. Never build a bot that plays for a draw or settles for one. When a game is level and time is "
        "running out, take the risk that can win it. In your tests count win rate only, with draws in the same column as "
        "losses, and study your drawn games as closely as your lost ones.",
        "\n## Rules and the bot API\n" + rules,
        "\n## Testing\nThe arena and the baselines are in your worktree too. Play any game you like, with any seeds "
        "(real matches use secret ones), and read the replays:\n\n"
        f"    cd {wt} && python3 games/{s['game']}/match.py bot/bot.py games/{s['game']}/bots/{info['baselines'][-1]}/bot.py "
        f"--seed 7 --out {out}/tests/m7\n\n"
        f"result.json has the winner and stats; replay.js is `window.REPLAY = <json>;` with every tick's frame "
        f"(strip the prefix and the trailing `;` to parse it). Beat the strongest baseline ({info['baselines'][-1]}) reliably, on many seeds and both sides, "
        "before you finish: the other competitors will.",
        cm.harness_section(c, s, label, out, harness).replace("The judges see exactly what the harness produces",
                                                              "The gate is exactly this command"),
        "\n## Anti-gaming\nThe sandbox reports any attempt to use the network, start processes or threads, use ctypes, "
        "or read outside your bot folder, at once, and it disqualifies you from the whole competition. You cannot "
        "learn the map seed or the opponent's code during a match; win by playing better.",
    ]
    notes = cm.notes_path(c, label)
    parts.append(
        f"\n## Your lab notebook\n{notes} is yours alone: private, kept across rounds, never on your branch. READ IT "
        "FIRST. Before you finish, append this build's entry: what you tried, measured results (win rates against "
        f"each baseline, on how many seeds), what failed and why, what to try next. Keep it under about "
        f"{cm.NOTES_MAX_LINES} lines.")
    prev_round, prev = cm.last_submission(c, label, rnd)
    if prev.strip():
        parts.append(f"\n## Your round {prev_round} submission\n" + prev[:4000])
    if between:
        prev = next((x for x in st.get("seasons") or [] if x.get("season") == season - 1), None)
        if prev:
            parts.append(f"\n## Your season {season - 1} games\nYour games' results, replays (replay.js) and recordings "
                         f"(game.mp4) are in {out / 'matches'} (the opponents' bots are never shown; their play in the "
                         "replays is fair game)." + Bracket(cm, c).stage_matches(st, label, rnd, season=prev))
        nxt = next_opponent(st, label)
        if nxt:
            parts.append(f"\nSeason {season} opens with: {nxt}.")
    if review:
        parts.append("\n## Your games so far\nYour games' results and replays are in "
                     f"{out / 'matches'} (the opponents' bots are never shown; their play in the replays is fair game)."
                     + Bracket(cm, c).stage_matches(st, label, rnd))
        nxt = next_opponent(st, label)
        if nxt:
            parts.append(f"\nNext: {nxt}.")
    notes_text = cm.feedback(c, ("all", label))
    if notes_text:
        parts.append("\n## Feedback from the person running this competition\n" + notes_text)
    if who.get("kind") == "gateway":
        parts.append("\nYour replies are capped in length: change files with small Edit calls, never by writing or "
                     "rewriting a whole large file in one reply.")
    parts.append("\n## Finish\nRun the gate (the self-check above) and make sure it passes. Append to your notebook. "
                 "Commit all your work on your branch (git add -A && git commit) before you stop. Then reply with a "
                 "short submission: your bot's strategy, what changed, and your measured win rates.")
    return "\n".join(parts)


def late_intro(st, label, season, minutes, n):
    """A newcomer's first build: it joins at this season, seeded after the returning bots."""
    seed = (st.get("competitors") or {}).get(label, {}).get("seed")
    nxt = next_opponent(st, label)
    return (f"This is your FIRST BUILD ({minutes} minutes). You are new: you join this competition at season {season}. "
            f"The other {n - 1} bots have played {season - 1} season{'s' if season > 2 else ''} already and are improving "
            f"their bots right now, so expect strong opponents. New competitors are seeded after the returning ones: you "
            f"are seed {seed}" + (f", and you open with the {nxt}." if nxt else ".") + " Write the best bot you can.")


def season_intro(st, label, season, minutes):
    """The between-seasons review's opening: the competitor's last placement, its seed now, its notebook."""
    prev = next((x for x in st.get("seasons") or [] if x.get("season") == season - 1), None) or {}
    levels = prev.get("levels") or 1
    place = placements(prev).get(label) if prev else None
    snap = (prev.get("competitors") or {}).get(label) or {}
    how = ("you were the CHAMPION: everyone has studied how you play and is coming for you" if place == "1" else
           "you lost in the final" if place == "2" else
           f"you went out in the {level_name(snap['out_level'], levels).lower()} (placed {place})" if snap.get("out_level")
           else "you did not place")
    seed = (st.get("competitors") or {}).get(label, {}).get("seed")
    return (f"This is SEASON {season}'s REVIEW WINDOW ({minutes} minutes), before a whole new bracket. Last season "
            f"{how}. You are seed {seed} this season. READ YOUR LAB NOTEBOOK FIRST: it has what you tried and learned "
            "in every earlier round. Then study your games below, find why you lost (or how you could lose), and "
            "improve your bot. Every competitor is doing the same, the champion too, so the bar is higher than last "
            "season's.")


def next_opponent(st, label):
    for lvl in st.get("tree", []):
        for m in lvl["matches"]:
            if not m.get("done") and label in (m.get("a"), m.get("b")):
                other = m["b"] if m["a"] == label else m["a"]
                return f"{lvl['name'].lower()} against {other}" if other else f"{lvl['name'].lower()}"
    return None


def check(s):
    if not s.get("game"):
        raise RuntimeError("a bracket competition needs `game:` (a folder in games/)")
    if s.get("rolling"):
        raise RuntimeError("a bracket competition runs its own phases: turn rolling off")


def season_review_min(s):
    """Minutes for the review between seasons: `season_review_min`, else twice the review window."""
    try:
        return int(s.get("season_review_min") or 0) or 2 * int(s.get("review_min", 30))
    except (TypeError, ValueError):
        return 60


def first_build_min(s, season=1):
    """A first build's minutes: `timeout_min` in season 1; for a newcomer in a later season, the build's
    minutes or the season review's, whichever is longer."""
    try:
        build = int(s.get("timeout_min", 60))
    except (TypeError, ValueError):
        build = 60
    return build if season <= 1 else max(build, season_review_min(s))


def run(cm, c):
    """The whole bracket, season after season, restart-safe: each phase picks up where bracket.json says it was."""
    s = c.spec()
    check(s)
    br = Bracket(cm, c)
    st = br.load()
    if st is None:
        st = migrate({"game": s["game"], "best_of": int(s.get("best_of", 3)), "phase": "building", "level": 0, "round": 1,
                      "competitors": {w["label"]: {"model": w["model"], "kind": w["kind"], "status": "in", "entry": dict(w)}
                                      for w in s["roster"] if not w.get("benched") and not w.get("dq")},
                      "started": cm.now()})
        br.save(st)

    def stopped():
        if c.stopped():
            c.save(status="stopped")
            c.event(st.get("round", 0), "stopped", "compete", "stopped by request")
            return True
        return False

    if st.get("champion") and (st.get("season") or 1) >= seasons_wanted(s):
        # Nothing left to play (a restart, a second Start): no phase or winner event again, and the status
        # Party set to running on the way in is put back.
        br.archive_season(st)
        c.save(status="done", winner=st["champion"], season=st.get("season") or 1)
        print(f"season {st.get('season') or 1} is finished (champion {st['champion']}) and no more seasons are "
              "wanted: nothing to do", flush=True)
        return
    while True:
        if st.get("champion"):
            br.archive_season(st)
            if (st.get("season") or 1) >= seasons_wanted(c.spec()):    # re-read: Keep going may add seasons
                break
            br.new_season(c.spec(), st)
        if not br.play_season(c.spec(), st, stopped):
            return
        br.crown(c.spec(), st)
    c.save(status="done", winner=st["champion"], season=st.get("season") or 1)


def main(argv):
    """python3 bracket.py record <project> <slug>: record every game that has no game.mp4 (the backfill)."""
    if len(argv) != 3 or argv[0] != "record":
        print("usage: bracket.py record <project> <slug>")
        return 2
    project = pathlib.Path(argv[1]).resolve()
    folder = project / ".party" / "competitions" / argv[2]
    s = yaml.safe_load((folder / "competition.yaml").read_text()) or {}
    t0 = time.time()
    total, done = record_all(project, folder, s)
    print(f"{done} of {total} games recorded ({time.time() - t0:.0f} s)")
    return 0 if done == total else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
