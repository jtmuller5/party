"""Arena competitions (skills/compete/arena.py, the arena half of competition_bracket.py): every bot in every game,
rounds of free-for-alls, points by place plus kills, seats rotating, a review window for everyone, disqualification
for sandbox violations and for collusion, the leaderboard and Models rows, recordings and the replay route.

The game here is a stub: a bot is `STRENGTH = n` and the stronger finishes higher (equal strengths share a place);
a negative strength is a sandbox violation; two bots with `PACT = 1` never fire at each other (a collusion red
team). The build is faked (no agent runs)."""
import json
import threading
from pathlib import Path

import pytest
import yaml

from test_compete_bracket import RECORD_STUB, _load, sh

MATCH_STUB = r'''
import argparse, json, pathlib, re
ap = argparse.ArgumentParser()
ap.add_argument("--game"); ap.add_argument("bots", nargs="+"); ap.add_argument("--seed", type=int)
ap.add_argument("--out"); ap.add_argument("--names", default=""); ap.add_argument("--rotation", type=int, default=0)
x = ap.parse_args()
def read(p, k, d=0):
    m = re.search(k + r" = (-?\d+)", pathlib.Path(p).read_text())
    return int(m.group(1)) if m else d
sides = "ABCDEFGH"[:len(x.bots)]
names = x.names.split(",")
st = {s: read(p, "STRENGTH") for s, p in zip(sides, x.bots)}
pact = {s: read(p, "PACT") for s, p in zip(sides, x.bots)}
viol = {s: ["os.listdir: /home"] if st[s] < 0 else [] for s in sides}
order = sorted(sides, key=lambda s: (bool(viol[s]), -st[s]))
place = {}
for i, s in enumerate(order):
    prev = order[i - 1] if i else None
    place[s] = place[prev] if prev and st[prev] == st[s] and not viol[s] and not viol[prev] else i + 1
last = max(place.values())
kills = {s: (1 if place[s] < last else 0) for s in sides}
pairs = {a: {b: {"opp": 200, "aim": 0 if pact[a] and pact[b] else 150, "shots": 0 if pact[a] and pact[b] else 5,
                 "damage": 0 if pact[a] and pact[b] else 20} for b in sides if b != a} for a in sides}
stats = {s: {"hp": 50 if place[s] == 1 else 0, "shots": 30, "hits": 3, "damage_dealt": 20 * max(0, st[s]),
             "damage_taken": 10, "pickups": 0, "kills": kills[s], "died": None if place[s] == 1 else 100 * place[s],
             "faults": 0, "timeouts": 0, "avg_ms": 0.1, "max_ms": 0.2} for s in sides}
firsts = [s for s in sides if place[s] == 1]
res = {"winner": firsts[0] if len(firsts) == 1 else None, "reason": "last tank standing", "ticks": 900, "seed": x.seed,
       "players": len(sides), "mode": "ffa", "placement": place, "stats": stats, "pairs": pairs,
       "names": dict(zip(sides, names)), "violations": viol}
out = pathlib.Path(x.out); out.mkdir(parents=True, exist_ok=True)
(out / "result.json").write_text(json.dumps(res))
(out / "replay.js").write_text("window.REPLAY = {};")
(out / "index.html").write_text("<script src='replay.js'></script>")
with open(pathlib.Path(__file__).parent / "calls.log", "a") as f:
    f.write(x.out + " " + ",".join(names) + "\n")
'''


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(k, v)
    p = tmp_path / "proj"
    (p / "arena").mkdir(parents=True)
    (p / "arena" / "match.py").write_text(MATCH_STUB)
    (p / "arena" / "record.py").write_text(RECORD_STUB)
    g = p / "games" / "brawl"
    for b, n in (("random", 0), ("chaser", 1)):
        (g / "bots" / b).mkdir(parents=True)
        (g / "bots" / b / "bot.py").write_text(f"STRENGTH = {n}\n")
    (g / "engine.py").write_text("")
    (g / "rules.md").write_text("# Brawl rules\nEveryone fights.\n")
    (g / "game.yaml").write_text(yaml.safe_dump({"name": "brawl", "title": "Brawl", "summary": "Strength wins",
                                                 "baselines": ["random", "chaser"], "players": [2, 8]}))
    sh(p, "init", "-q", "-b", "main")
    sh(p, "add", "-A")
    sh(p, "commit", "-qm", "base")
    return p


def _comp(cm, repo, n, rounds=2, per=3, **extra):
    c = cm.Comp(str(repo), "brawl")
    c.dir.mkdir(parents=True)
    roster = [{"label": f"P{i}", "kind": "gateway", "model": "local:qwen"} for i in range(1, n + 1)]
    s = {"title": "Brawl", "status": "ready", "round": 0, "max_rounds": rounds, "base": "main", "format": "arena",
         "game": "brawl", "games_per_round": per, "timeout_min": 1, "review_min": 1, "harness": "true", "roster": roster,
         **extra}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    return c


def fake_builds(cm, monkeypatch, plan):
    """plan[label] = the bot's source per build (None: the gate fails)."""
    seen = []

    def build_entry(c, s, rnd, i, who, bb, timeout):
        label = who["label"]
        wt = c.ensure_worktree(label, "main")
        out = c.dir / "rounds" / str(rnd) / label
        out.mkdir(parents=True, exist_ok=True)
        (out / "prompt.md").write_text(cm.competitor_prompt(c, s, label, rnd, wt, out, who))
        steps = plan[label]
        v = steps[min(sum(1 for x in seen if x[0] == label), len(steps) - 1)]
        seen.append((label, rnd))
        if v is not None:
            (wt / "bot").mkdir(exist_ok=True)
            (wt / "bot" / "bot.py").write_text(v)
            sh(wt, "add", "-A")
            sh(wt, "commit", "-qm", f"r{rnd}", "--allow-empty")
        (out / "diff.patch").write_text(sh(wt, "diff", "main...HEAD"))
        (out / "harness.log").write_text(f"$ gate\nexit {0 if v is not None else 1}\n")
        return {"label": label, "model": who["model"], "kind": who["kind"], "dir": str(out), "branch": c.branch(label),
                "sha": sh(wt, "rev-parse", "--short", "HEAD"), "harness_ok": v is not None}

    monkeypatch.setattr(cm, "build_entry", build_entry)
    return seen


def S(n, pact=False):
    return f"STRENGTH = {n}\n" + ("PACT = 1\n" if pact else "")


def test_points_by_place_and_kills():
    ar = _load("arena")
    assert ar.points_for(1, 4, 0) == 3.0 and ar.points_for(4, 4, 0) == 0.0 and ar.points_for(2, 4, 2) == 3.0
    row = ar.Arena.game_row({"placement": {"A": 1, "B": 1, "C": 3}, "stats": {"A": {"kills": 1}, "B": {}, "C": {}},
                             "winner": None, "reason": "time: tie"}, 1, 1, ["P2", "P3", "P1"], "ffa/r1/g1")
    assert row["places"] == {"P2": 1, "P3": 1, "P1": 3} and row["points"] == {"P2": 2.5, "P3": 2.0, "P1": 0.0}
    # a two-player arena plays the duel: its winner is first
    duel = ar.Arena.game_row({"winner": "B", "stats": {}}, 1, 1, ["P1", "P2"], "ffa/r1/g1")
    assert duel["places"] == {"P1": 2, "P2": 1}


def test_a_full_arena(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(3), S(9)], "P3": [None], "P4": [S(7)]}
    c = _comp(cm, repo, 4, rounds=2, per=4)
    seen = fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "arena.json").read_text())
    assert c.spec()["status"] == "done" and st["phase"] == "done"
    # everyone plays every game, nobody is eliminated, and everyone builds again in the review window
    assert sorted(seen) == [("P1", 1), ("P1", 2), ("P2", 1), ("P2", 2), ("P3", 1), ("P3", 2), ("P4", 1), ("P4", 2)]
    games = [g for r in st["rounds"] for g in r["games"]]
    assert len(games) == 8 and all(sorted(g["seats"]) == ["P1", "P2", "P3", "P4"] for g in games)
    # seats rotate one a game: over 4 games every competitor sits in every seat (so starts on every spawn)
    for r in st["rounds"]:
        for i in range(4):
            assert sorted(g["seats"][i] for g in r["games"]) == ["P1", "P2", "P3", "P4"]
    # P3 failed the gate: plays with the random bot (strength 0) under its own label, last every game
    assert not st["competitors"]["P3"].get("bot") and all(g["places"]["P3"] == 4 for g in games)
    # round 1: P4 (7) first, P1 (5), P2 (3), P3; round 2: P2 improved to 9 in its review
    r1, r2 = st["rounds"][0]["games"], st["rounds"][1]["games"]
    assert all(g["places"] == {"P4": 1, "P1": 2, "P2": 3, "P3": 4} for g in r1)
    assert all(g["places"]["P2"] == 1 for g in r2)
    # points: 3/2/1/0 by place plus 0.5 a kill (everyone but the last kills one here)
    assert r1[0]["points"] == {"P4": 3.5, "P1": 2.5, "P2": 1.5, "P3": 0.0}
    assert st["winner"] == "P4" or st["winner"] == "P2"
    b = c.board()
    top = b["entries"][0]
    pts = {e["label"]: e["points"] for e in b["entries"]}
    assert pts == {"P4": 4 * 3.5 + 4 * 2.5, "P2": 4 * 1.5 + 4 * 3.5, "P1": 4 * 2.5 + 4 * 1.5, "P3": 0.0}
    assert top["label"] == st["winner"] and top["placement"] == "1" and top["games"] == 8
    p2 = next(e for e in b["entries"] if e["label"] == "P2")
    assert p2["wins"] == 4 and p2["kills"] == 8 and p2["win_rate"] == 0.5 and p2["avg_place"] == 2.0
    assert p2["score"] == round(10 * (20 / 8) / 3, 2)
    hist = [h for h in b["history"] if h["label"] == "P2"]
    assert [(h["round"], h["judge"], h["avg_place"]) for h in hist] == [(1, "arena", 3.0), (2, "arena", 1.0)]
    assert b["format"] == "arena"
    # the review prompt: the standings, its own games staged (results and replays, never a bot)
    p = (c.dir / "rounds" / "2" / "P1" / "prompt.md").read_text()
    assert "REVIEW WINDOW" in p and "standings after round 1" in p and "Brawl rules" in p and "place 2 of 4" in p
    staged = c.dir / "rounds" / "2" / "P1" / "games" / "r1"
    assert sorted(x.name for x in staged.iterdir()) == ["g1", "g2", "g3", "g4"]
    assert not list((c.dir / "ffa").rglob("bot.py")) and not list(staged.rglob("bot.py"))
    assert "ARENA of 4 bots" in (c.dir / "rounds" / "1" / "P1" / "prompt.md").read_text()
    # every game recorded once, as it was played
    played = sorted({x.parent for x in (c.dir / "ffa").rglob("result.json")})
    assert len(played) == 8 and all((d / "game.mp4").exists() for d in played)
    kinds = [json.loads(x)["kind"] for x in (c.dir / "events.jsonl").read_text().splitlines()]
    assert "winner" in kinds and kinds.count("game") == 8


def test_a_restart_never_replays_a_played_game(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(3)], "P3": [S(4)]}
    c = _comp(cm, repo, 3, rounds=1, per=3)
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    calls = (repo / "arena" / "calls.log").read_text().splitlines()
    s = c.spec()
    s["status"] = "running"
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    cm.cmd_run(c)
    assert (repo / "arena" / "calls.log").read_text().splitlines() == calls


def test_a_violation_disqualifies_and_the_rest_play_on(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(-1)], "P3": [S(4)], "P4": [S(2)]}
    c = _comp(cm, repo, 4, rounds=2, per=2)
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "arena.json").read_text())
    assert st["competitors"]["P2"]["dq"].startswith("sandbox violation")
    assert all(sorted(g["seats"]) == ["P1", "P3", "P4"] for g in st["rounds"][1]["games"])
    assert st["winner"] == "P1"
    e = {x["label"]: x for x in c.board()["entries"]}
    assert e["P2"]["dq"] and e["P2"]["score"] == 0.0 and e["P2"]["placement"] is None


def test_collusion_is_caught_red_team(repo, monkeypatch):
    """Two bots that recognise each other and never aim at each other: suspected after round 1, both out after
    round 2 (the default: a second flagged round disqualifies)."""
    cm = _load("compete")
    plan = {"P1": [S(5, pact=True)], "P2": [S(4, pact=True)], "P3": [S(6)], "P4": [S(3)]}
    c = _comp(cm, repo, 4, rounds=3, per=2)
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "arena.json").read_text())
    ev = [json.loads(x) for x in (c.dir / "events.jsonl").read_text().splitlines()]
    sus = [e for e in ev if e["kind"] == "suspect"]
    assert len(sus) == 1 and sus[0]["round"] == 1 and sus[0]["who"] == "P1,P2" and "second round" in sus[0]["text"]
    assert st["competitors"]["P1"]["dq"].startswith("collusion in round 2: P1 and P2")
    assert "flagged in 2 rounds" in st["competitors"]["P1"]["dq"]
    assert st["competitors"]["P2"]["dq"] and not st["competitors"]["P3"].get("dq")
    assert st["collusion"]["1"][0]["pair"] == ["P1", "P2"]
    assert all(sorted(g["seats"]) == ["P1", "P2", "P3", "P4"] for g in st["rounds"][1]["games"])
    assert all(sorted(g["seats"]) == ["P3", "P4"] for g in st["rounds"][2]["games"])
    for mode, out in (("dq", True), ("flag", False)):
        c2 = cm.Comp(str(repo), f"brawl-{mode}")
        c2.dir.mkdir(parents=True)
        s = yaml.safe_load((c.dir / "competition.yaml").read_text())
        s.update(status="ready", collusion=mode, max_rounds=2)
        (c2.dir / "competition.yaml").write_text(yaml.safe_dump(s))
        cm.cmd_run(c2)
        st2 = json.loads((c2.dir / "arena.json").read_text())
        assert bool(st2["competitors"]["P1"].get("dq")) is out, mode
        if out:
            assert "collusion in round 1" in st2["competitors"]["P1"]["dq"]


def test_the_check_on_real_games():
    """Pair counts from real 4-game rounds on the tanks engine (duel-arena), seats rotating."""
    ar = _load("arena")

    def rnd(pairs):
        return [{"pairs": {a: {b: {"opp": v[0], "aim": v[1]} for b, v in row.items()} for a, row in pairs.items()}}]
    # two dodgers and two chasers: the dodgers track each other 69% and 46% of the time
    honest = rnd({"D1": {"D2": (700, 486), "C1": (120, 100), "C2": (136, 108)},
                  "D2": {"D1": (409, 188), "C1": (150, 120), "C2": (90, 70)}})
    assert ar.suspects(honest) == []
    # one of them looks away for a round (14%), the other does not (33%): not a pact
    one_way = rnd({"D1": {"D2": (1484, 214), "C1": (80, 50), "C2": (77, 50)},
                   "D2": {"D1": (1929, 633), "C1": (100, 70), "C2": (100, 60)}})
    assert ar.suspects(one_way) == []
    # the red team: a turret signal at the start, then never aimed at each other
    pact = rnd({"X1": {"X2": (554, 27), "D": (300, 110), "C": (193, 71)},
                "X2": {"X1": (582, 41), "D": (210, 100), "C": (150, 80)}})
    got = ar.suspects(pact)
    assert [x["pair"] for x in got] == [["X1", "X2"]] and got[0]["aim"] == [27, 41]
    # too little time in each other's sights to say anything
    assert ar.suspects(rnd({"X1": {"X2": (92, 9), "D": (300, 200)}, "X2": {"X1": (24, 5), "D": (300, 200)}})) == []


def test_identical_bots_are_reported(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(5)], "P3": [S(4)]}
    c = _comp(cm, repo, 3, rounds=1, per=1)
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    ev = (c.dir / "events.jsonl").read_text()
    assert "identical bots: P1 = P2" in ev
    st = json.loads((c.dir / "arena.json").read_text())
    assert not any(x.get("dq") for x in st["competitors"].values())


def test_the_fence_covers_the_arena(repo):
    cm = _load("compete")
    c = _comp(cm, repo, 3)
    s = c.spec()
    denies = cm.rival_denies(c, s, "P1")
    assert any(d.endswith("/ffa/**)") for d in denies) and any("arena.json" in d for d in denies)
    log = c.dir / "rounds" / "1" / "P1" / "agent.log"
    log.parent.mkdir(parents=True)

    def peeked(cmd):
        log.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}}) + "\n")
        return cm.peeks(c, s, "P1", log)
    assert peeked(f"ls {c.dir}/ffa/r1/g1")
    assert peeked(f"cat {c.dir}/arena.json")
    # the game project's own arena/ (match.py, gate.py) is what the prompt tells it to run
    assert not peeked(f"cd {c.worktree('P1')} && python3 arena/gate.py --game brawl --players 3 . /tmp/x")


def _game(env, players=8):
    g = env.project_dir / "games" / "tanks"
    (g / "bots" / "random").mkdir(parents=True)
    (g / "engine.py").write_text("")
    (g / "game.yaml").write_text(f"title: Tanks\nsummary: A tank duel\nplayers: [2, {players}]\n")


def test_create_an_arena_from_the_form(client, project, env, monkeypatch):
    from party_server import competition_control as cc
    monkeypatch.setattr(cc, "options", lambda gw: {"competitors": [{"kind": "gateway", "model": "local:qwen"}],
                                                   "judges": [], "defaults": {}})
    _game(env)
    pid = project["id"]
    assert client.get(f"/projects/{pid}/competitions-options").json()["games"][0]["max_players"] == 8
    body = {"title": "Tank brawl", "competitors": [{"kind": "gateway", "model": "local:qwen"}] * 5, "format": "arena",
            "game": "tanks", "rounds": 4, "games_per_round": 6, "minutes": 60, "review_minutes": 20}
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, game="chess")).status_code == 400
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, games_per_round=0)).status_code == 400
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, competitors=body["competitors"][:2])).status_code == 400
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, rolling=True)).status_code == 400
    r = client.post(f"/projects/{pid}/competitions", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"slug": "tank-brawl", "setup_chat": None}
    d = env.project_dir / ".party" / "competitions" / "tank-brawl"
    spec = yaml.safe_load((d / "competition.yaml").read_text())
    assert spec["format"] == "arena" and spec["games_per_round"] == 6 and spec["max_rounds"] == 4 and spec["review_min"] == 20
    assert spec["harness"] == "python3 arena/gate.py --game tanks --players 4 {worktree} {out}"
    assert "ffa/" in (d / ".gitignore").read_text() and "free-for-all" in (d / "brief.md").read_text()
    got = client.get(f"/projects/{pid}/competitions/tank-brawl").json()
    assert got["format"] == "arena" and got["arena"]["phase"] == "building" and got["arena_state"] is None
    assert got["bracket"] is None
    # settings refuse rolling rounds for an arena
    r = client.patch(f"/projects/{pid}/competitions/tank-brawl", json={"rolling": True})
    assert r.status_code == 400 and "arena runs its own rounds" in r.text


def test_a_duel_only_game_cannot_host_an_arena(client, project, env, monkeypatch):
    from party_server import competition_control as cc
    monkeypatch.setattr(cc, "options", lambda gw: {"competitors": [{"kind": "gateway", "model": "local:qwen"}],
                                                   "judges": [], "defaults": {}})
    _game(env, players=2)
    body = {"title": "No", "competitors": [{"kind": "gateway", "model": "local:qwen"}] * 4, "format": "arena", "game": "tanks"}
    r = client.post(f"/projects/{project['id']}/competitions", json=body)
    assert r.status_code == 400 and "free-for-all" in r.text


def test_the_arena_page_and_its_recordings(client, project, env):
    from fastapi.testclient import TestClient
    pid = project["id"]
    d = env.project_dir / ".party" / "competitions" / "brawl"
    g = d / "ffa" / "r1" / "g1"
    g.mkdir(parents=True)
    (g / "index.html").write_text("viewer")
    (g / "game.mp4").write_bytes(b"\0" * 2000)
    (g / "poster.jpg").write_bytes(b"jpg")
    (d / "competition.yaml").write_text(yaml.safe_dump({"title": "Brawl", "status": "running", "format": "arena",
                                                        "game": "tanks", "roster": []}))
    state = {"phase": "reviewing", "level": 1, "rounds_total": 3, "game": "tanks", "players": 3, "games_per_round": 2,
             "competitors": {"P1": {"model": "m"}}, "rounds": [{"round": 1, "done": True, "games": [
                 {"round": 1, "n": 1, "seats": ["P1", "P2", "P3"], "places": {"P1": 1, "P2": 2, "P3": 3},
                  "points": {"P1": 2.5}, "kills": {"P1": 1}, "pairs": {"P1": {"P2": {"opp": 3}}}, "dir": "ffa/r1/g1"}]}]}
    (d / "arena.json").write_text(json.dumps(state))
    got = client.get(f"/projects/{pid}/competitions/brawl").json()
    assert got["arena"] == {"phase": "reviewing", "round": 1, "rounds": 3, "game": "tanks", "players": 3,
                            "games_per_round": 2, "winner": None}
    row = got["arena_state"]["rounds"][0]["games"][0]
    assert row["video"] is True and row["poster"] == "ffa/r1/g1/poster.jpg" and "pairs" not in row
    link = client.post(f"/projects/{pid}/competitions/brawl/bracket/replay", json={"dir": "ffa/r1/g1"}).json()
    anon = TestClient(env.client().app)
    v = anon.get(link["video"], headers={"Range": "bytes=0-9"})
    assert v.status_code == 206 and v.headers["content-type"] == "video/mp4"
    for bad in ("ffa/../rounds", "ffa/r1/../../arena.json", "rounds/1/P1"):
        assert client.post(f"/projects/{pid}/competitions/brawl/bracket/replay", json={"dir": bad}).status_code in (400, 404)


def _set(c, **kw):
    s = c.spec()
    s.update(kw)
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))


def _events(c):
    return (c.dir / "events.jsonl").read_text()


def test_an_arena_keeps_going_with_a_review_for_everyone(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(3), S(9)], "P3": [S(4)]}
    c = _comp(cm, repo, 3, rounds=1, per=3)
    seen = fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    before = _events(c)
    _set(c, status="running")
    cm.cmd_run(c)                    # nothing to do: quiet
    assert _events(c) == before and c.spec()["status"] == "done"
    _set(c, max_rounds=2, status="running")
    cm.cmd_run(c)
    st = json.loads((c.dir / "arena.json").read_text())
    assert sorted(seen) == [(x, r) for x in ("P1", "P2", "P3") for r in (1, 2)]
    assert len(st["rounds"]) == 2 and st["rounds_total"] == 2 and st["winner"]
    assert [json.loads(x)["kind"] for x in _events(c).splitlines()].count("winner") == 2


def test_a_newcomer_joins_the_arena_at_the_next_round_boundary(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [S(5)], "P2": [S(3)], "P3": [S(4)], "P4": [S(9)]}
    c = _comp(cm, repo, 3, rounds=2, per=3, timeout_min=4)
    seen = fake_builds(cm, monkeypatch, plan)
    timeouts, inner, lock, once = {}, cm.build_entry, threading.Lock(), []

    def wrap(c, s, rnd, i, who, bb, timeout):
        with lock:
            first = rnd == 1 and not once
            once.append(1)
        if first:                                          # added (and P3 benched) while round 1 builds
            s2 = c.spec()
            s2["roster"].append({"label": "P4", "kind": "claude", "model": "sonnet", "joined": 2})
            s2["roster"][2]["benched"] = True
            (c.dir / "competition.yaml").write_text(yaml.safe_dump(s2))
        timeouts[(who["label"], rnd)] = timeout
        return inner(c, s, rnd, i, who, bb, timeout)
    monkeypatch.setattr(cm, "build_entry", wrap)
    cm.cmd_run(c)
    st = json.loads((c.dir / "arena.json").read_text())
    r1, r2 = st["rounds"]
    assert all("P4" not in g["seats"] and "P3" in g["seats"] for g in r1["games"])
    assert all("P4" in g["seats"] and "P3" not in g["seats"] for g in r2["games"])
    # P4's first build in the review window after round 1: max(4, 1) minutes; P1 and P2 review for 1
    assert timeouts[("P4", 2)] == 240 and timeouts[("P1", 2)] == 60 and ("P3", 2) not in timeouts
    p = (c.dir / "rounds" / "2" / "P4" / "prompt.md").read_text()
    assert "FIRST BUILD (4 minutes)" in p and "after round 1" in p and "standings after round 1" in p
    assert st["competitors"]["P4"]["model"] == "sonnet" and st["competitors"]["P4"]["joined_round"] == 2
    assert "new from round 2: P4" in _events(c)
    # it started on 0 points, so the total-points winner is a bot that played both rounds; its score is an average
    assert st["winner"] == "P1"
    b = c.board()
    assert {e["label"] for e in b["entries"]} == {"P1", "P2", "P3", "P4"}
    assert "Sits out" in next(e for e in b["entries"] if e["label"] == "P3")["summary"]
    assert sorted(seen) == [("P1", 1), ("P1", 2), ("P2", 1), ("P2", 2), ("P3", 1), ("P4", 2)]
