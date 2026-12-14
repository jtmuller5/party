"""Seasons for bracket competitions (skills/compete/bracket.py) and Keep going per format (competition_control.py):
a finished bracket plays season 2 (everyone reviews, re-seeded by placement, a new champion), a restart with
nothing to do announces nothing, and Keep going and Add a round raise seasons for a bracket and rounds for
the others. (An arena keeping going: test_compete_arena.py.)

Same stub game as test_compete_bracket.py: a bot is `STRENGTH = n` and the stronger one wins."""
import json
import threading

import yaml

from test_compete_bracket import _comp, _load, fake_builds, repo  # noqa: F401 (repo: the fixture)


def _set(c, **kw):
    s = c.spec()
    s.update(kw)
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))


def _events(c):
    return (c.dir / "events.jsonl").read_text()


def test_season_two_after_a_finished_season_one(repo, monkeypatch):
    cm = _load("compete")
    # P7 (2) goes out first in season 1; its season review makes it 30, and it wins season 2.
    plan = {"P1": [5, 9], "P2": [7], "P3": [3], "P4": [None], "P5": [6, 20], "P6": [4], "P7": [2, 30], "P8": [8, 8]}
    c = _comp(cm, repo, list(plan.values()))
    seen = fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    assert c.spec()["winner"] == "P5"
    first = _events(c)
    # Keep going: one more season
    _set(c, max_seasons=2, status="running")
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    s = c.spec()
    assert (s["status"], s["winner"], s["season"]) == ("done", "P7", 2)
    assert st["season"] == 2 and st["dir"] == "bracket/s2" and st["round_base"] == 3
    assert [(x["season"], x["champion"], x["dir"]) for x in st["seasons"]] == [(1, "P5", "bracket"), (2, "P7", "bracket/s2")]
    # season 1 stays where it was, untouched
    assert st["seasons"][0]["tree"][2]["matches"][0]["winner"] == "P5"
    assert (c.dir / "bracket" / "L1M1" / "g1" / "result.json").exists()
    # everyone reviews between seasons (round 4), the eliminated bots too
    assert sorted(lab for lab, r in seen if r == 4) == sorted(plan)
    # re-seeded by placement: the champion first, the finalist second, then the semifinalists
    seeds = {lab: c_["seed"] for lab, c_ in st["competitors"].items()}
    assert seeds["P5"] == 1 and seeds["P1"] == 2 and {seeds["P8"], seeds["P2"]} == {3, 4}
    # a whole new bracket in bracket/s2, with review windows for the survivors (rounds 5 and 6)
    assert all(g["dir"].startswith("bracket/s2/") for lvl in st["tree"] for m in lvl["matches"] for g in m["games"])
    assert {r for _, r in seen if r > 4} == {5, 6}
    # the season review prompt: its placement, its notebook, its season 1 games (replays and recordings)
    p7 = (c.dir / "rounds" / "4" / "P7" / "prompt.md").read_text()
    assert "SEASON 2's REVIEW WINDOW" in p7 and "went out in the quarterfinals" in p7 and "NOTEBOOK" in p7
    assert "Season 2 opens with" in p7 and "seed" in p7
    staged = c.dir / "rounds" / "4" / "P7" / "matches"
    assert [x.name for x in staged.iterdir()] and all((g / "game.mp4").exists() for g in staged.glob("*/g*"))
    p5 = (c.dir / "rounds" / "4" / "P5" / "prompt.md").read_text()
    assert "CHAMPION" in p5
    # the board: this season, every season's history (rounds keep counting), the all-time table
    b = c.board()
    assert b["season"] == 2 and b["entries"][0]["label"] == "P7"
    assert {h["round"] for h in b["history"]} == {1, 2, 3, 4, 5, 6}
    assert len({(h["round"], h["label"]) for h in b["history"]}) == len(b["history"])
    at = {x["label"]: x for x in b["all_time"]["competitors"]}
    assert at["P5"]["titles"] == 1 and at["P7"]["titles"] == 1 and at["P5"]["seasons"] == 2
    assert b["all_time"]["seasons"] == 2 and b["all_time"]["models"][0]["titles"] == 2
    # each champion announced once; season 1's events are all still there, in order
    assert _events(c).startswith(first)
    kinds = [json.loads(x)["kind"] for x in _events(c).splitlines()]
    assert kinds.count("winner") == 2 and kinds.count("season") == 1


def test_a_restart_with_nothing_to_do_announces_nothing(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [3], "P2": [2]}
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    before = _events(c)
    for _ in range(3):              # Party's Start: status running, winner taken out, then the runner
        s = c.spec()
        s["status"] = "running"
        s.pop("winner", None)
        (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
        cm.cmd_run(c)
        assert _events(c) == before
        assert (c.spec()["status"], c.spec()["winner"]) == ("done", "P1")


def test_a_bracket_from_before_seasons_is_season_one(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [3, 1], "P2": [2, 9]}
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    for k in ("season", "seasons", "dir", "round_base"):       # as tank-duel's was written
        st.pop(k, None)
    (c.dir / "bracket.json").write_text(json.dumps(st))
    _set(c, max_seasons=2, status="running")
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert [x["champion"] for x in st["seasons"]] == ["P1", "P2"] and st["seasons"][0]["dir"] == "bracket"
    assert (c.dir / "bracket" / "s2" / "L1M1" / "g1" / "result.json").exists()


# --- Party: Keep going and Add a round, per format ----------------------------------------------

def _folder(env, slug, spec, bracket=None):
    d = env.project_dir / ".party" / "competitions" / slug
    d.mkdir(parents=True)
    (d / "competition.yaml").write_text(yaml.safe_dump(spec))
    if bracket is not None:
        (d / "bracket.json").write_text(json.dumps(bracket))
    return d


def _spec(fmt, **kw):
    s = {"title": "T", "status": "done", "round": 3, "max_rounds": 3, "format": fmt, "game": "tanks", "harness": "true",
         "review_min": 30, "roster": [{"label": "P1", "kind": "gateway", "model": "local:qwen"}], "winner": "P1"}
    s.update(kw)
    return s


def test_keep_going_and_add_round_per_format(client, project, env, monkeypatch):
    from party_server import competition_control as cc
    started = []
    monkeypatch.setattr(cc, "start", lambda project_id, slug, app: started.append(slug) or {"started": True})
    pid = project["id"]
    d = _folder(env, "duel", _spec("bracket", max_rounds=19), {"season": 1, "champion": "P1", "levels": 3})
    r = client.post(f"/projects/{pid}/competitions/duel/keep-going", json={"rounds": 1, "review_min": 45})
    assert r.status_code == 200, r.text
    s = yaml.safe_load((d / "competition.yaml").read_text())
    assert (s["max_seasons"], s["season_review_min"], s["max_rounds"]) == (2, 45, 3) and started == ["duel"]
    assert r.json()["max_seasons"] == 2
    r = client.post(f"/projects/{pid}/competitions/duel/add-round")
    assert r.status_code == 200 and yaml.safe_load((d / "competition.yaml").read_text())["max_seasons"] == 3
    # a bracket has no rounds to set
    assert client.patch(f"/projects/{pid}/competitions/duel", json={"max_rounds": 9}).status_code == 400
    assert client.patch(f"/projects/{pid}/competitions/duel", json={"max_seasons": 4}).status_code == 200
    assert yaml.safe_load((d / "competition.yaml").read_text())["max_seasons"] == 4
    # standard and arena: rounds, as before
    for fmt in ("standard", "arena"):
        d = _folder(env, fmt, _spec(fmt))
        assert client.post(f"/projects/{pid}/competitions/{fmt}/keep-going", json={"rounds": 2}).status_code == 200
        s = yaml.safe_load((d / "competition.yaml").read_text())
        assert s["max_rounds"] == 5 and "max_seasons" not in s


def test_start_knows_when_a_bracket_is_done(client, project, env):
    pid = project["id"]
    _folder(env, "fin", _spec("bracket", max_rounds=19, season=1, max_seasons=1), {"season": 1, "champion": "P1"})
    r = client.post(f"/projects/{pid}/competitions/fin/start")
    assert r.status_code == 409 and "season" in r.json()["detail"]


def test_season_two_replays_are_served():
    from party_server import competition_human as ch
    assert ch.REPLAY_DIR.match("bracket/s2/L1M1/g1") and ch.REPLAY_DIR.match("bracket/L1M1/g1")
    assert not ch.REPLAY_DIR.match("bracket/s2/L1M1/g1/x") and not ch.REPLAY_DIR.match("bracket/sx/L1M1/g1")


# --- Roster changes at a season boundary ---------------------------------------------------------

def _watch(cm, monkeypatch, during=None):
    """Record every build's timeout; `during(c, label, rnd)` runs before each build (a change made mid-season)."""
    timeouts, inner = {}, cm.build_entry

    def wrap(c, s, rnd, i, who, bb, timeout):
        if during:
            during(c, who["label"], rnd)
        timeouts[(who["label"], rnd)] = (timeout, who["kind"], who["model"])
        return inner(c, s, rnd, i, who, bb, timeout)
    monkeypatch.setattr(cm, "build_entry", wrap)
    return timeouts


def test_a_newcomer_added_mid_season_plays_the_next_season(repo, monkeypatch):
    cm = _load("compete")
    # P5 (strong) and P6 (its gate fails) are added while season 1's bots are building.
    plan = {"P1": [5, 6], "P2": [7, 7], "P3": [3, 3], "P4": [4, 4], "P5": [40], "P6": [None]}
    c = _comp(cm, repo, [plan[x] for x in ("P1", "P2", "P3", "P4")])
    _set(c, timeout_min=5)          # a newcomer's first build: max(5, the season review's 2) = 5 min

    def add_two(c, label, rnd):
        with lock:
            first = rnd == 1 and not once
            once.append(1)
        if first:
            s = c.spec()
            s["roster"] += [{"label": "P5", "kind": "claude", "model": "sonnet", "joined_season": 2},
                            {"label": "P6", "kind": "codex", "model": "astra", "joined_season": 2}]
            (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    lock, once = threading.Lock(), []
    fake_builds(cm, monkeypatch, plan)
    timeouts = _watch(cm, monkeypatch, add_two)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    # season 1 played with the four it started with
    assert sorted(st["competitors"]) == ["P1", "P2", "P3", "P4"] and st["levels"] == 2
    assert not any(lab in ("P5", "P6") for lab, _ in timeouts)
    _set(c, max_seasons=2, status="running")
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    p5, p6 = st["competitors"]["P5"], st["competitors"]["P6"]
    assert (p5["model"], p5["kind"], p6["model"], p6["kind"]) == ("sonnet", "claude", "astra", "codex")
    # a bracket of 8 with two byes; the newcomers seeded after the four returning bots, in roster order
    assert st["levels"] == 3 and (p5["seed"], p6["seed"]) == (5, 6)
    assert sorted(m["seed_b"] is None for m in st["seasons"][1]["tree"][0]["matches"]).count(True) == 2
    base = st["round_base"]
    # first builds in the season review window, for the longer of the two windows; the returning bots review
    assert timeouts[("P5", base + 1)] == (300, "claude", "sonnet") and timeouts[("P1", base + 1)][0] == 120
    p5_prompt = (c.dir / "rounds" / str(base + 1) / "P5" / "prompt.md").read_text()
    assert "FIRST BUILD (5 minutes)" in p5_prompt and "join this competition at season 2" in p5_prompt
    assert "seed 5" in p5_prompt and "REVIEW WINDOW" not in p5_prompt.split("## How you are scored")[0]
    p1_prompt = (c.dir / "rounds" / str(base + 1) / "P1" / "prompt.md").read_text()
    assert "SEASON 2's REVIEW WINDOW" in p1_prompt
    # the gate: P5 passed, P6 failed and plays with the random bot
    assert p5["bot"] and not p6.get("bot")
    ev = _events(c)
    assert "failed: no bot of its own, plays with the random bot" in ev
    assert "new this season, seeded after the returning bots: P5, P6" in ev
    # P5 (40) wins season 2; the bracket and the leaderboard list both newcomers
    assert st["champion"] == "P5"
    b = c.board()
    labels = {e["label"]: e for e in b["entries"]}
    assert {"P5", "P6"} <= set(labels) and labels["P5"]["model"] == "sonnet"
    assert any(h["label"] == "P5" and h["model"] == "sonnet" and h["season"] == 2 for h in b["history"])
    assert any(x["label"] == "P5" and x["titles"] == 1 for x in b["all_time"]["competitors"])


def test_bench_unbench_and_a_model_swap_at_season_boundaries(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5], "P2": [7], "P3": [3], "P4": [4]}
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    timeouts = _watch(cm, monkeypatch)
    cm.cmd_run(c)
    # between seasons: bench P4, swap P2 to claude:opus
    s = c.spec()
    s["roster"][3]["benched"] = True
    s["roster"][1].update(kind="claude", model="opus")
    s.update(max_seasons=2, status="running")
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    base2 = st["round_base"]
    assert st["competitors"]["P4"]["status"] == "benched" and "seed" not in st["competitors"]["P4"]
    assert st["levels"] == 2 and not any(lab == "P4" and r > base2 for lab, r in timeouts)
    assert all("P4" not in (m["a"], m["b"]) for lvl in st["tree"] for m in lvl["matches"])
    assert timeouts[("P2", base2 + 1)][1:] == ("claude", "opus")
    b = c.board()
    p4 = next(e for e in b["entries"] if e["label"] == "P4")
    assert "Sits out this season" in p4["summary"] and p4["score"] == 0
    # history keeps the model that played each season
    assert {h["model"] for h in b["history"] if h["label"] == "P2" and h["season"] == 1} == {"local:qwen"}
    assert {h["model"] for h in b["history"] if h["label"] == "P2" and h["season"] == 2} == {"opus"}
    assert "sitting out: P4" in _events(c)
    # season 3: P4 is back, and reviews (it has built before): no first build
    s = c.spec()
    s["roster"][3].pop("benched")
    s.update(max_seasons=3, status="running")
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert st["season"] == 3 and st["competitors"]["P4"]["status"] != "benched" and st["competitors"]["P4"]["seed"]
    p4p = (c.dir / "rounds" / str(st["round_base"] + 1) / "P4" / "prompt.md").read_text()
    assert "SEASON 3's REVIEW WINDOW" in p4p and "FIRST BUILD" not in p4p


def test_the_roster_messages_say_when_it_plays(client, project, env):
    pid = project["id"]
    roster = [{"label": f"P{i}", "kind": "gateway", "model": "local:qwen"} for i in (1, 2, 3)]
    # a bracket in the middle of season 3
    d = _folder(env, "duel", _spec("bracket", status="running", roster=roster, max_seasons=3, winner=None),
                {"season": 3, "champion": None, "phase": "playing", "level": 1})
    r = client.post(f"/projects/{pid}/competitions/duel/roster", json={"model": "sonnet"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["joins_text"] == "joins next season (season 4)" and j["joined_season"] == 4 and "joined" not in j
    assert j["wait"] == "Season 3 is in progress, so it won't play until season 4."
    assert j["competition"]["join"]["when"] == "joins next season (season 4)"
    ev = (d / "events.jsonl").read_text()
    assert "claude:sonnet joins next season (season 4). Season 3 is in progress, so it won't play until season 4." in ev
    assert "round" not in json.loads(ev.splitlines()[-1])["text"]
    r = client.patch(f"/projects/{pid}/competitions/duel/roster/P2", json={"benched": True})
    assert r.status_code == 200 and r.json()["from_text"] == "season 4"
    assert "sits out from season 4" in (d / "events.jsonl").read_text()
    # once the season is over and no more are wanted: Keep going
    (d / "bracket.json").write_text(json.dumps({"season": 3, "champion": "P1"}))
    j = client.get(f"/projects/{pid}/competitions/duel").json()
    assert j["join"]["wait"] == "Season 3 is over: season 4 starts when you Keep going."
    # an arena: playing round 2, then in the review window after round 2
    a = _folder(env, "brawl", _spec("arena", status="running", roster=roster, winner=None))
    (a / "arena.json").write_text(json.dumps({"built": True, "phase": "playing", "level": 2}))
    j = client.post(f"/projects/{pid}/competitions/brawl/roster", json={"model": "sonnet"}).json()
    assert (j["joins_text"], j["joined"]) == ("joins after round 2", 3)
    assert j["wait"] == "Round 2 is being played, so it won't play until round 3."
    (a / "arena.json").write_text(json.dumps({"built": True, "phase": "reviewing", "level": 2}))
    j = client.get(f"/projects/{pid}/competitions/brawl").json()
    assert j["join"]["when"] == "joins after round 3"
    assert j["join"]["wait"] == "The review window after round 2 has started, so it won't play until round 4."
    # anything else: the next round
    _folder(env, "plain", _spec("standard", status="running", roster=roster, round=4, winner=None))
    j = client.post(f"/projects/{pid}/competitions/plain/roster", json={"model": "sonnet"}).json()
    assert (j["joins_text"], j["joined"]) == ("joins from round 5", 5)


# --- The owner disqualifies a competitor ---------------------------------------------------------

def _dq(c, label):
    s = c.spec()
    next(r for r in s["roster"] if r["label"] == label)["dq"] = "disqualified by the owner"
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))


def test_the_owner_disqualifies_mid_season(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5], "P2": [7], "P3": [3], "P4": [40]}
    c = _comp(cm, repo, list(plan.values()))
    seen = fake_builds(cm, monkeypatch, plan)
    once = []

    def during(c, label, rnd):      # P4 (the strongest) goes out in the review window before the final
        if rnd == 2 and label == "P4" and not once:
            once.append(1)
            _dq(c, "P4")
    _watch(cm, monkeypatch, during)
    _set(c, max_seasons=2)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    final = st["seasons"][0]["tree"][-1]["matches"][0]
    assert final["walkover"] and final["winner"] == "P2" and not final["games"]
    # season 2: no seed, no build, not in the tree
    assert st["season"] == 2 and st["champion"] == "P2" and "seed" not in st["competitors"]["P4"]
    assert not any(lab == "P4" and r > 2 for lab, r in seen)
    assert all("P4" not in (m["a"], m["b"]) for lvl in st["tree"] for m in lvl["matches"])
    assert next(e for e in c.board()["entries"] if e["label"] == "P4")["dq"] is True


def test_the_owner_disqualifies_during_a_match(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5], "P2": [7], "P3": [3]}
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    event = c.event

    def spy(rnd, kind, who, text):
        event(rnd, kind, who, text)
        if kind == "game" and who == "L2M1" and text.startswith("g1"):
            _dq(c, "P2")
    c.event = spy
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    final = st["tree"][-1]["matches"][0]
    assert st["champion"] == "P1" and final["how"] == "disqualification" and len(final["games"]) == 1


def test_the_owner_disqualifies_a_past_champion(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5], "P2": [7], "P3": [3]}
    c = _comp(cm, repo, list(plan.values()))
    seen = fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    _dq(c, "P2")
    _set(c, max_seasons=2, status="running")
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert [x["champion"] for x in st["seasons"]] == ["P2", "P1"]        # its title stands
    assert not any(lab == "P2" and r > st["round_base"] for lab, r in seen)


def test_disqualify_endpoint(client, project, env):
    pid = project["id"]
    roster = [{"label": f"P{i}", "kind": "gateway", "model": "local:qwen"} for i in (1, 2, 3, 4)]
    d = _folder(env, "duel", _spec("bracket", status="running", roster=roster, winner=None),
                {"season": 1, "champion": None, "phase": "playing", "level": 1,
                 "competitors": {"P1": {"status": "in"}, "P2": {"status": "in"}, "P3": {"status": "out"},
                                 "P4": {"status": "out", "dq": "sandbox violation"}}})
    url = f"/projects/{pid}/competitions/duel/roster"
    r = client.post(f"{url}/P1/disqualify")
    assert r.status_code == 200, r.text
    assert yaml.safe_load((d / "competition.yaml").read_text())["roster"][0]["dq"] == "disqualified by the owner"
    live = {x["label"]: x for x in client.get(f"/projects/{pid}/competitions/duel").json()["live"]}
    assert live["P1"]["disqualified"] and live["P4"]["disqualified"] == "sandbox violation" and not live["P2"]["disqualified"]
    assert json.loads((d / "events.jsonl").read_text().splitlines()[-1])["kind"] == "dq"
    assert client.post(f"{url}/P1/disqualify").status_code == 409          # already
    assert client.post(f"{url}/P4/disqualify").status_code == 409          # the runner's own
    assert client.post(f"{url}/P9/disqualify").status_code == 404
    assert client.post(f"{url}/P3/disqualify").status_code == 409          # two must be left
    assert client.patch(f"{url}/P1", json={"benched": True}).status_code == 409
    assert client.post(url, json={"model": "sonnet"}).json()["label"] == "P5"
    assert client.post(f"{url}/P2/disqualify").status_code == 409          # the only one still in the season
    _folder(env, "brawl", _spec("arena", roster=roster))
    assert client.post(f"/projects/{pid}/competitions/brawl/roster/P1/disqualify").status_code == 409
