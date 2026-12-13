"""Seasons for bracket competitions (skills/compete/bracket.py) and Keep going per format (competition_control.py):
a finished bracket plays season 2 (everyone reviews, re-seeded by placement, a new champion), a restart with
nothing to do announces nothing, and Keep going and Add a round raise seasons for a bracket and rounds for
the others. (An arena keeping going: test_compete_arena.py.)

Same stub game as test_compete_bracket.py: a bot is `STRENGTH = n` and the stronger one wins."""
import json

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
