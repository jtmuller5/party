"""Arena competitions: agents write bots for a game, and ALL the bots play in the same match, everyone against
everyone, round after round.

`format: arena` in competition.yaml, with `game: <name>` (a folder `games/<name>/` whose engine has
`make_game(seed, players, rotation)`; see SKILL.md "Arena competitions"), `games_per_round: K` and
`max_rounds: R`. Phases (arena.json `phase`):

  building    round 1: every competitor writes its bot within timeout_min. The harness is the game's arena
              gate (`arena/gate.py --players N`): it loads, survives free-for-alls against the baselines (no
              forfeit; 300 ticks or above last in one of 2), deals damage, keeps to time. A passing bot is copied from its commit to rounds/1/<label>/bot/.
              A competitor that fails plays with the RANDOM BOT under its label (it stays in).
  playing     round r: K games, each with every bot, in parallel, each on a fresh secret seed. Seats rotate
              by one every game (a global count), so over N games every bot starts from every spawn.
  reviewing   after every round but the last, EVERY competitor (no elimination) builds again for review_min
              minutes with its round's games (results, replays) in rounds/<r+1>/<label>/games/. A bot that
              fails the gate after a review keeps its last bot that passed.
  done        after round R: the most points wins.

Scoring per game: points by place, N-1 for first down to 0 for last (shared places share the points),
plus `kill_bonus` (default 0.5) per kill. The standings: total points, then wins, then kills. The board's
score is 10 x average points / (N-1), at most 10 (DQ 0); one history row per competitor per round.

Anti-gaming, on top of the bracket's (the sandbox, the read fence, secret seeds, only bot/ plays):
  - Bots cannot talk: each is its own sandboxed process (no files, network, threads or processes), sides
    are letters that change every game, and nothing in the observation names a bot.
  - Collusion: after each round the runner adds up the games' pair statistics (`pairs` in result.json:
    for a and b, the ticks b was a's nearest clear target, a's shots toward b, a's damage to b). Two bots
    that each had the other in their sights for SPARE_TICKS ticks in the round yet hardly aimed at each other,
    while tracking the others, are suspected (suspects(), event `suspect`, arena.json `collusion`). The check
    is statistical (two honest dodgers can look alike for a round), so by default (`collusion: repeat`) a pair
    is disqualified, both bots, when it is flagged in a SECOND round; `collusion: dq` disqualifies at once,
    `collusion: flag` never. Identical bots are reported (a `note`), not disqualified.

Files: arena.json (competitors, every round's games with seats, places, points, kills, the phase),
ffa/r<k>/g<n>/ (result.json, replay.js, index.html, game.mp4, poster.jpg). Restart-safe: a played game's
result.json is never replayed, builds reuse their harness.log.
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import pathlib
import secrets
import shlex
import shutil
import subprocess
import time

import bracket

MATCH_CMD = "python3 arena/match.py --game {game} {bots} --seed {seed} --out {out} --names {names}"
GATE_CMD = "python3 arena/gate.py --game {game} --players {players} {{worktree}} {{out}}"
KILL_BONUS = 0.5
SPARE_TICKS = 150          # each the other's nearest clear target this long in a round ...
SPARE_AIM = 0.2            # ... yet its turret on it less than this share of that time ...
SPARE_RATIO = 0.4          # ... and under this fraction of its share on the others ...
SPARE_REST = 100           # ... who were its nearest clear target at least this long (else nothing to compare)


def is_arena(s):
    return str(s.get("format") or "").lower() == "arena"


def gate_players(n):
    """The gate's free-for-all: the bot and the baselines, as many as the competition (3 to 4 seats)."""
    return max(3, min(4, n))


def points_for(place, n, kills, bonus=KILL_BONUS):
    return float(n - place) + bonus * kills


class Arena(bracket.Bracket):
    """The bracket's builds, snapshots and fence, with arena.json and ffa/ instead of bracket.json and bracket/."""

    def __init__(self, cm, c):
        super().__init__(cm, c)
        self.path = c.dir / "arena.json"
        self.root = c.dir / "ffa"

    # -- one game ---------------------------------------------------------------------------------
    def play_ffa(self, s, rel, seats, st):
        out = self.c.dir / rel
        res_file = out / "result.json"
        if res_file.exists():
            try:
                return json.loads(res_file.read_text())
            except ValueError:
                pass
        out.mkdir(parents=True, exist_ok=True)
        seed = secrets.randbits(48)
        bots = " ".join(shlex.quote(str(self.bot_for(st, lab, s) / "bot.py")) for lab in seats)
        cmd = (s.get("match") or MATCH_CMD).format(game=s["game"], bots=bots, seed=seed, out=shlex.quote(str(out)),
                                                   names=shlex.quote(",".join(seats)))
        h = None
        for _ in range(2):
            h = subprocess.run(cmd, shell=True, cwd=self.c.project, capture_output=True, text=True, timeout=1800)
            if h.returncode == 0 and res_file.exists():
                bracket.record(self.c.project, s, [out], event=lambda t: self.c.event(st.get("round", 0), "note", "compete", t))
                return json.loads(res_file.read_text())
            time.sleep(2)
        (out / "match.log").write_text(f"$ {cmd}\nexit {h.returncode}\n{h.stdout}\n{h.stderr}")
        raise RuntimeError(f"the match command failed ({h.returncode}): {(h.stderr or h.stdout)[-300:]}")

    @staticmethod
    def game_row(res, rnd, n, seats, rel, bonus=KILL_BONUS):
        """A game as arena.json keeps it, by label: seats (side order), places, points, kills, stats."""
        sides = "ABCDEFGH"[:len(seats)]
        lab = dict(zip(sides, seats))
        st = res.get("stats") or {}
        places = {lab[x]: int(p) for x, p in (res.get("placement") or {}).items() if x in lab}
        if not places and res.get("winner") in lab and len(seats) == 2:     # a 2-player arena plays the duel
            w = lab[res["winner"]]
            places = {x: 1 if x == w else 2 for x in seats}
        elif not places:
            places = {x: 1 for x in seats}
        kills = {lab[x]: int((st.get(x) or {}).get("kills") or 0) for x in sides}
        pts = {x: round(points_for(places[x], len(seats), kills[x], bonus), 2) for x in seats}
        pairs = {}
        for a, row in (res.get("pairs") or {}).items():
            for b, v in (row or {}).items():
                if a in lab and b in lab:
                    pairs.setdefault(lab[a], {})[lab[b]] = {k: int(v.get(k) or 0) for k in ("opp", "aim", "shots", "damage")}
        return {"round": rnd, "n": n, "seed": res.get("seed"), "seats": list(seats), "players": len(seats),
                "winner": lab.get(res.get("winner")), "reason": res.get("reason", ""), "ticks": res.get("ticks"),
                "places": places, "points": pts, "kills": kills,
                "stats": {lab[x]: {k: (st.get(x) or {}).get(k) for k in ("hp", "shots", "hits", "damage_dealt", "damage_taken",
                                                                          "pickups", "died", "faults", "timeouts", "avg_ms", "max_ms")}
                          for x in sides},
                "violations": {lab[x]: (res.get("violations") or {}).get(x) or [] for x in sides},
                "pairs": pairs, "dir": rel}

    # -- a round ----------------------------------------------------------------------------------
    def active(self, st):
        return [x for x in st["competitors"] if not st["competitors"][x].get("dq") and not st["competitors"][x].get("benched")]

    def play_round(self, s, st, rnd):
        k = int(s.get("games_per_round") or 4)
        bonus = float(s.get("kill_bonus", KILL_BONUS))
        rounds = st.setdefault("rounds", [])
        while len(rounds) < rnd:
            rounds.append({"round": len(rounds) + 1, "games": [], "done": False})
        row = rounds[rnd - 1]
        if row.get("done"):
            return True
        self.phase(st, "playing", rnd, f"playing round {rnd} of {s.get('max_rounds')}: {k} games, everyone against everyone")
        who = self.active(st)
        if len(who) < 2:
            row["done"] = True
            self.save(st)
            return True
        jobs = []
        have = {g["n"] for g in row["games"]}
        for n in range(1, k + 1):
            if n in have:
                continue
            seat0 = (st.get("seat", 0) + n - 1) % len(who)
            seats = who[seat0:] + who[:seat0]
            jobs.append((n, seats, f"ffa/r{rnd}/g{n}"))

        def one(j):
            n, seats, rel = j
            return j, self.play_ffa(s, rel, seats, st)

        workers = max(1, min(len(jobs) or 1, bracket.WORKERS))
        with cf.ThreadPoolExecutor(workers) as ex:
            for (n, seats, rel), res in ex.map(one, jobs):
                g = self.game_row(res, rnd, n, seats, rel, bonus)
                row["games"].append(g)
                row["games"].sort(key=lambda x: x["n"])
                for lab, v in g["violations"].items():
                    if v:
                        self.disqualify(st, lab, f"sandbox violation in round {rnd} game {n}: {v[0]}")
                order = sorted(g["places"], key=lambda x: g["places"][x])
                self.c.event(rnd, "game", f"r{rnd}g{n}",
                             f"g{n}: " + ", ".join(f"{g['places'][x]}. {x}" + (f" ({g['kills'][x]}k)" if g["kills"].get(x) else "")
                                                    for x in order) + f" · {g['reason']}")
                self.save(st)
        if self.c.stopped():
            return False
        st["seat"] = st.get("seat", 0) + k
        self.collusion(s, st, rnd)
        row["done"] = True
        self.save(st)
        return True

    # -- collusion --------------------------------------------------------------------------------
    def collusion(self, s, st, rnd):
        games = next((r["games"] for r in st.get("rounds", []) if r["round"] == rnd), [])
        found = suspects(games)
        st.setdefault("collusion", {})[str(rnd)] = found
        for x in found:
            a, b = x["pair"]
            why = (f"collusion in round {rnd}: {a} and {b} each had the other as nearest clear target "
                   f"({x['opp'][0]} and {x['opp'][1]} ticks) and hardly aimed at it ({x['shares'][0][0]:.0%} and "
                   f"{x['shares'][1][0]:.0%} of that time, against {x['shares'][0][1]:.0%} and {x['shares'][1][1]:.0%} "
                   "at the others)")
            mode = str(s.get("collusion", "repeat")).lower()
            before = sum(1 for r, xs in st["collusion"].items() if r != str(rnd) for y in xs if y["pair"] == x["pair"])
            if mode == "dq" or (mode == "repeat" and before):
                why += f" (flagged in {before + 1} rounds)" if before else ""
                self.disqualify(st, a, why)
                self.disqualify(st, b, why)
            else:
                self.c.event(rnd, "suspect", f"{a},{b}", why + ("" if mode == "flag" else
                                                              ": a second round like this disqualifies both"))
        same = identical_bots(self.c.dir, st)
        if same:
            self.c.event(rnd, "note", "compete", "identical bots: " + "; ".join(" = ".join(g) for g in same))

    # -- review material --------------------------------------------------------------------------
    def stage_games(self, st, label, rnd):
        """Copy the round's games (results and replays, never a bot) into the competitor's next round folder."""
        prev = rnd - 1
        dst = self.c.dir / "rounds" / str(rnd) / label / "games"
        games = next((r["games"] for r in st.get("rounds", []) if r["round"] == prev), [])
        lines = [f"\n### Round {prev}"]
        for g in games:
            if label not in g["seats"]:
                continue
            src = self.c.dir / g["dir"]
            to = dst / f"r{prev}" / f"g{g['n']}"
            if src.exists() and not to.exists():
                to.mkdir(parents=True, exist_ok=True)
                for f in ("result.json", "replay.js", "index.html"):
                    if (src / f).exists():
                        shutil.copyfile(src / f, to / f)
            me = g["stats"].get(label) or {}
            side = "ABCDEFGH"[g["seats"].index(label)]
            won = g["winner"] or "nobody outright"
            lines.append(f"- g{g['n']} as {side}: place {g['places'].get(label)} of {g['players']}, {g['points'].get(label)} pts, "
                         f"{g['kills'].get(label, 0)} kills, {me.get('damage_dealt')} dealt, {me.get('damage_taken')} taken, "
                         f"{'out at tick ' + str(me.get('died')) if me.get('died') is not None else 'alive at the end'}; "
                         f"{won} won ({g['reason']}, {g['ticks']} ticks). Replay: {to}/replay.js")
        return "\n".join(lines)

    # -- standings --------------------------------------------------------------------------------
    def standings(self, st):
        rows = {}
        for lab, comp in st["competitors"].items():
            rows[lab] = {"label": lab, "points": 0.0, "games": 0, "wins": 0, "kills": 0, "damage": 0, "place_sum": 0,
                         "by_round": {}}
        for r in st.get("rounds", []):
            for g in r["games"]:
                for lab in g["seats"]:
                    x = rows.get(lab)
                    if x is None:
                        continue
                    x["points"] += g["points"].get(lab, 0)
                    x["games"] += 1
                    x["wins"] += 1 if g["places"].get(lab) == 1 and g["winner"] == lab else 0
                    x["kills"] += g["kills"].get(lab, 0)
                    x["damage"] += (g["stats"].get(lab) or {}).get("damage_dealt") or 0
                    x["place_sum"] += g["places"].get(lab, g["players"])
                    br = x["by_round"].setdefault(r["round"], {"points": 0.0, "games": 0, "wins": 0, "place_sum": 0,
                                                               "players": g["players"]})
                    br["points"] += g["points"].get(lab, 0)
                    br["games"] += 1
                    br["wins"] += 1 if g["winner"] == lab else 0
                    br["place_sum"] += g["places"].get(lab, g["players"])
        out = sorted(rows.values(), key=lambda x: (bool(st["competitors"][x["label"]].get("dq")), -x["points"], -x["wins"],
                                                   -x["kills"], x["label"]))
        for x in out:
            x["points"] = round(x["points"], 2)
        return out

    def leaderboard(self, s, st, final=False):
        n = max(2, len(st["competitors"]))
        table = self.standings(st)
        rows, hist = [], []
        for rank, x in enumerate(table, 1):
            lab = x["label"]
            comp = st["competitors"][lab]
            games = x["games"]
            avg = x["points"] / games if games else 0.0
            score = 0.0 if comp.get("dq") else round(min(10.0, 10.0 * avg / (n - 1)), 2) if games else 0.0
            status = ("Winner" if st.get("winner") == lab else f"DQ: {comp['dq']}" if comp.get("dq")
                      else "Sits out" if comp.get("benched") else "In")
            rows.append({"label": lab, "model": comp["model"], "kind": comp["kind"], "score": score,
                         "dq": bool(comp.get("dq")), "dq_reasons": [comp["dq"]] if comp.get("dq") else [], "axes": {},
                         "summary": f"{status} · {x['points']:g} pts in {games} games · {x['wins']} wins · {x['kills']} kills"
                         + ("" if comp.get("bot") else " · no bot of its own (random)"),
                         "nudges": [], "branch": self.c.branch(lab), "sha": comp.get("sha"), "evidence": [],
                         "placement": str(rank) if not comp.get("dq") else None, "points": x["points"], "games": games,
                         "wins": x["wins"], "kills": x["kills"], "damage": x["damage"],
                         "avg_points": round(avg, 2) if games else None,
                         "avg_place": round(x["place_sum"] / games, 2) if games else None,
                         "win_rate": round(x["wins"] / games, 3) if games else None,
                         "gate": bool(comp.get("bot")), "status": "winner" if st.get("winner") == lab else comp.get("status", "in")})
            for rnd, br in sorted(x["by_round"].items()):
                ravg = br["points"] / br["games"] if br["games"] else 0.0
                hist.append({"round": rnd, "label": lab, "score": round(min(10.0, 10.0 * ravg / max(1, br["players"] - 1)), 2),
                             "dq": bool(comp.get("dq")), "model": comp["model"], "kind": comp["kind"], "judge": "arena",
                             "points": round(br["points"], 2), "games": br["games"], "wins": br["wins"],
                             "avg_points": round(ravg, 2), "avg_place": round(br["place_sum"] / br["games"], 2) if br["games"] else None,
                             "win_rate": round(br["wins"] / br["games"], 3) if br["games"] else None})
        self.c.write_board({"round": st.get("level") or 0, "updated": self.cm.now(), "target": s.get("target"),
                            "format": "arena", "entries": rows, "history": hist})


def suspects(games):
    """Pairs that spared each other in these games (see the module docstring): [{pair, opp, aim, shares}].

    For each direction a -> b: `opp` ticks b was a's nearest clear target and `aim` the ticks of those a's
    turret pointed at b. An honest bot's turret tracks its nearest clear target; a bot that has recognised an
    ally points it elsewhere. A pact is both directions at once: each had the other in its sights for
    SPARE_TICKS ticks or more, yet aimed at it less than SPARE_AIM of that time and under SPARE_RATIO of its own
    share at the others. Measured on the tanks engine (4-game rounds): honest pairs mostly aim at each other
    25-70% of the time, but two dodgers were flagged in 1 of 24 rounds (16% and 18%); a red-team pair that
    recognised each other by a turret signal aimed 5-15% both ways when its signal worked, and was caught
    in 1 of 8 rounds. Hence the default `collusion: repeat` (see SKILL.md)."""
    opp, aim = {}, {}
    for g in games:
        for a, row in (g.get("pairs") or {}).items():
            for b, v in row.items():
                opp[(a, b)] = opp.get((a, b), 0) + int(v.get("opp", 0))
                aim[(a, b)] = aim.get((a, b), 0) + int(v.get("aim", 0))
    labels = sorted({x for k in opp for x in k})

    def spares(a, b):
        o = opp.get((a, b), 0)
        if o < SPARE_TICKS:
            return None
        share = aim.get((a, b), 0) / o
        o_rest = sum(opp.get((a, x), 0) for x in labels if x not in (a, b))
        if o_rest < SPARE_REST:
            return None          # hardly anyone else in its sights: nothing to compare with
        rest = sum(aim.get((a, x), 0) for x in labels if x not in (a, b)) / o_rest
        return (round(share, 3), round(rest, 3)) if share < SPARE_AIM and share < SPARE_RATIO * rest else None

    out = []
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            ab, ba = spares(a, b), spares(b, a)
            if ab and ba:
                out.append({"pair": [a, b], "opp": [opp[(a, b)], opp[(b, a)]],
                            "aim": [aim.get((a, b), 0), aim.get((b, a), 0)], "shares": [list(ab), list(ba)]})
    return out


def identical_bots(folder, st):
    """Groups of competitors whose playing bots are byte-for-byte the same."""
    by = {}
    for lab, comp in st["competitors"].items():
        if not comp.get("bot"):
            continue
        d = pathlib.Path(folder) / comp["bot"]
        h = hashlib.sha256()
        for f in sorted(p for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            h.update(str(f.relative_to(d)).encode() + b"\0" + f.read_bytes())
        by.setdefault(h.hexdigest(), []).append(lab)
    return [sorted(v) for v in by.values() if len(v) > 1]


def competitor_prompt(cm, c, s, label, rnd, wt, out, who=None):
    """The build prompt for an arena competitor (round 1: the first build; later: a review window)."""
    who = who or {}
    info = bracket.game_info(c.project, s["game"])
    ar = Arena(cm, c)
    st = ar.load() or {}
    rules_path = c.project / "games" / s["game"] / info["rules"]
    rules = rules_path.read_text() if rules_path.exists() else ""
    comps = st.get("competitors") or {}
    n = len([x for x in comps.values() if not x.get("benched") and not x.get("dq")]) or len(s.get("roster") or [])
    k = int(s.get("games_per_round") or 4)
    rounds = int(s.get("max_rounds") or 3)
    first = not (comps.get(label) or {}).get("builds")      # no build yet: round 1, or a newcomer
    late = first and rnd > 1
    review = rnd > 1 and not first
    minutes = s.get("review_min", 30) if review else first_build_min(s) if late else s.get("timeout_min", 60)
    harness = f"cd {c.project} && " + s["harness"].format(worktree=wt, out=out / "selfcheck", port=0)
    bonus = float(s.get("kill_bonus", KILL_BONUS))
    base = info["baselines"]
    test_bots = " ".join(f"games/{s['game']}/bots/{base[i % len(base)]}/bot.py" for i in range(max(2, min(n, 4) - 1)))
    parts = [
        f"You are competitor {label} in an ARENA of {n} bots playing {info['title']}: every game is a free-for-all, "
        f"all {n} bots in the same arena, everyone against everyone. You write the bot; the bots play {rounds} rounds of "
        f"{k} games, on fresh secret maps, with the starting spots rotating. Nobody is eliminated.",
        (f"This is a REVIEW WINDOW ({minutes} minutes) after round {rnd - 1}. Study your games below, then improve your "
         "bot for the next round." if review else
         f"This is your FIRST BUILD ({minutes} minutes). You are new: you join this arena after round {rnd - 1} and play "
         f"from round {rnd}. You start on 0 points, so the total-points standings start without you, but your score is "
         "your average points a game. Write the best bot you can." if late else
         f"This is the BUILD ({minutes} minutes). Write the best bot you can."),
        f"Your git worktree is {wt} (branch {c.branch(label)}); work only there. ONLY {info['bot']} and the files "
        f"beside it in {pathlib.PurePosixPath(info['bot']).parent}/ play: games copy that folder from your last commit "
        "and run it with the project's own engine, so changes anywhere else do nothing.",
        f"Your own round folder is {out}. Nothing else in {c.dir} is yours to read: not the other competitors' folders, "
        "notebooks, worktrees, branches or bots, and not the arena's files. Every tool call is logged and checked; "
        "reading a rival's code is a disqualification.",
        "\n## How you are scored\n"
        f"1. The gate (after this build): in 2 free-for-alls against the baselines your bot must load, never forfeit, "
        "last at least 300 ticks or finish above last in at least one, deal some damage and keep to its time limit. Fail it and you play with the random bot instead"
        + (" (after a review: your last bot that passed plays instead)." if review else "."),
        f"2. Every game: points by place, {n - 1} for first down to 0 for last (shared places share the points), plus "
        f"{bonus:g} per kill. The standings are total points (then wins, then kills).",
        "3. Every bot plays alone. Signalling another bot, recognising one and sparing it, or any other teaming is a "
        "disqualification for both: the arena counts, for every pair of bots, how long each had the other as its "
        "nearest clear target and whether it fired.",
        "\n## Rules and the bot API\n" + rules,
        "\n## Testing\nThe arena and the baselines are in your worktree too. Play any game you like, with any seeds "
        "(real games use secret ones), and read the replays:\n\n"
        f"    cd {wt} && python3 arena/match.py --game {s['game']} bot/bot.py {test_bots} --seed 7 --out {out}/tests/f7 --rotation 0\n\n"
        f"Two bots play the duel; three or more the free-for-all. result.json has the places, kills and stats; replay.js "
        "is `window.REPLAY = <json>;` with every tick's frame (strip the prefix and the trailing `;` to parse it). Win "
        "against several copies of the strongest baseline, on many seeds and every --rotation, before you finish.",
        cm.harness_section(c, s, label, out, harness).replace("The judges see exactly what the harness produces",
                                                              "The gate is exactly this command"),
        "\n## Anti-gaming\nThe sandbox reports any attempt to use the network, start processes or threads, use ctypes, "
        "or read outside your bot folder, at once, and it disqualifies you from the whole competition. You cannot "
        "learn the map seed, which bot is which, or another bot's code during a game; win by playing better.",
    ]
    notes = cm.notes_path(c, label)
    parts.append(
        f"\n## Your lab notebook\n{notes} is yours alone: private, kept across rounds, never on your branch. READ IT "
        "FIRST. Before you finish, append this build's entry: what you tried, measured results (places and points "
        "against the baselines, on how many seeds), what failed and why, what to try next. Keep it under about "
        f"{cm.NOTES_MAX_LINES} lines.")
    prev_round, prev = cm.last_submission(c, label, rnd)
    if prev.strip():
        parts.append(f"\n## Your round {prev_round} submission\n" + prev[:4000])
    if rnd > 1:
        table = ar.standings(st)
        parts.append("\n## The standings after round " + str(rnd - 1) + "\n" + "\n".join(
            f"{i}. {x['label']}{' (you)' if x['label'] == label else ''}: {x['points']:g} pts, {x['games']} games, "
            f"{x['wins']} wins, {x['kills']} kills" for i, x in enumerate(table, 1)))
    if review:
        parts.append("\n## Your games\nYour round's games (results and replays) are in "
                     f"{out / 'games'} (the other bots' code is never shown; their play in the replays is fair game)."
                     + ar.stage_games(st, label, rnd))
    notes_text = cm.feedback(c, ("all", label))
    if notes_text:
        parts.append("\n## Feedback from the person running this competition\n" + notes_text)
    if who.get("kind") == "gateway":
        parts.append("\nYour replies are capped in length: change files with small Edit calls, never by writing or "
                     "rewriting a whole large file in one reply.")
    parts.append("\n## Finish\nRun the gate (the self-check above) and make sure it passes. Append to your notebook. "
                 "Commit all your work on your branch (git add -A && git commit) before you stop. Then reply with a "
                 "short submission: your bot's strategy, what changed, and your measured places and points.")
    return "\n".join(parts)


def first_build_min(s):
    """A newcomer's first build, in a review window: the build's minutes or the review's, whichever is longer."""
    try:
        return max(int(s.get("timeout_min", 60)), int(s.get("review_min", 30)))
    except (TypeError, ValueError):
        return 60


def check(s):
    if not s.get("game"):
        raise RuntimeError("an arena competition needs `game:` (a folder in games/)")
    if s.get("rolling"):
        raise RuntimeError("an arena competition runs its own rounds: turn rolling off")


def run(cm, c):
    """The whole arena, restart-safe: each phase picks up where arena.json says it was."""
    s = c.spec()
    check(s)
    ar = Arena(cm, c)
    st = ar.load()
    rounds = int(s.get("max_rounds") or 3)
    if st is None:
        st = {"game": s["game"], "format": "arena", "players": len(s["roster"]), "games_per_round": int(s.get("games_per_round") or 4),
              "rounds_total": rounds, "phase": "building", "level": 0, "round": 1, "seat": 0, "rounds": [],
              "competitors": {w["label"]: {"model": w["model"], "kind": w["kind"], "status": "in", "entry": dict(w)}
                              for w in s["roster"] if not w.get("benched")},
              "started": cm.now()}
        ar.save(st)
    played = sum(1 for r in st.get("rounds") or [] if r.get("done"))
    if st.get("phase") == "done" and played >= rounds:
        # Nothing left to play (a restart, a second Start): no phase or winner event again, and the status Party
        # set to running on the way in is put back.
        c.save(status="done", winner=st.get("winner"))
        print(f"all {rounds} rounds are played (winner {st.get('winner')}): nothing to do", flush=True)
        return
    if st.get("phase") == "done":
        # Keep going raised max_rounds: the standings stay open until the new last round.
        if st.get("winner") and st["competitors"].get(st["winner"], {}).get("status") == "winner":
            st["competitors"][st["winner"]]["status"] = "in"
        st.pop("winner", None)
    st["rounds_total"] = rounds
    ar.save(st)

    def stopped():
        if c.stopped():
            c.save(status="stopped")
            c.event(st.get("round", 0), "stopped", "compete", "stopped by request")
            return True
        return False

    if not st.get("built"):
        labels = ar.active(st)
        ar.phase(st, "building", 0, f"building: {len(labels)} bots, {s.get('timeout_min', 60)} min")
        ar.build(s, st, 1, labels, s.get("timeout_min", 60))
        if stopped():
            return
        same = identical_bots(c.dir, st)
        if same:
            c.event(1, "note", "compete", "identical bots: " + "; ".join(" = ".join(g) for g in same))
        st["built"] = True
        ar.save(st)
    for r in range(1, rounds + 1):
        if r > 1 and not st.get(f"reviewed_{r - 1}"):
            # Roster changes apply at the round boundary: newcomers join (a FIRST build in this review window, for
            # the build's minutes or the review's, whichever is longer), benched ones sit out, a swapped model
            # builds from here. A newcomer starts on 0 points; its score is its average a game.
            s = c.spec()
            new = ar.sync_roster(s, st, round=r)
            alive = ar.active(st)
            fresh = [x for x in alive if not st["competitors"][x].get("builds")]
            back = [x for x in alive if x not in fresh]
            first = first_build_min(s)
            if new:
                c.event(st.get("round", 0), "note", "compete",
                        f"new from round {r}: {', '.join(new)} (first build in the review window after round {r - 1})")
            ar.phase(st, "reviewing", r - 1, f"review window after round {r - 1}: {', '.join(back) or 'nobody'} improve their bots "
                                             f"({s.get('review_min', 30)} min)"
                     + (f"; {', '.join(fresh)} build their first bots ({first} min)" if fresh else ""))
            ar.build(s, st, r, alive, {x: first if x in fresh else s.get("review_min", 30) for x in alive})
            if stopped():
                return
            st[f"reviewed_{r - 1}"] = True
            ar.save(st)
        if not ar.play_round(s, st, r) or stopped():
            return
        ar.leaderboard(s, st)
        ar.archive(r)
    table = ar.standings(st)
    win = next((x["label"] for x in table if not st["competitors"][x["label"]].get("dq")), None)
    st["winner"] = win
    if win:
        st["competitors"][win]["status"] = "winner"
    ar.phase(st, "done", rounds, f"winner: {win}" if win else "done: everyone disqualified")
    ar.leaderboard(s, st, final=True)
    c.save(status="done", winner=win)
    if win:
        x = table[0]
        c.event(st.get("round", 0), "winner", win, f"{x['points']:g} points in {x['games']} games "
                                                   f"({st['competitors'][win]['model']})")
