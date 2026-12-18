"""Bracket competitions (skills/compete/bracket.py and competition_bracket.py): seeding, byes, best-of
matches with replays of drawn games, walkovers and disqualification for sandbox violations, review
windows that see only their own games, the leaderboard and the replay preview route.

The game here is a stub: a bot is `STRENGTH = n` and the stronger one wins; equal strengths draw;
a negative strength is a sandbox violation. The build is faked (no agent runs)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).resolve().parents[2] / "skills" / "compete"

MATCH_STUB = r'''
import argparse, json, pathlib, re
ap = argparse.ArgumentParser()
ap.add_argument("--game"); ap.add_argument("a"); ap.add_argument("b"); ap.add_argument("--seed", type=int)
ap.add_argument("--out"); ap.add_argument("--names", default="A,B")
x = ap.parse_args()
def strength(p):
    return int(re.search(r"STRENGTH = (-?\d+)", pathlib.Path(p).read_text()).group(1))
sa, sb = strength(x.a), strength(x.b)
names = x.names.split(",")
viol = {"A": ["socket.connect: "] if sa < 0 else [], "B": ["socket.connect: "] if sb < 0 else []}
w = "A" if sa > sb else "B" if sb > sa else None
if viol["A"] and not viol["B"]: w = "B"
if viol["B"] and not viol["A"]: w = "A"
st = {s: {"hp": 50, "shots": 3, "hits": 1, "damage_dealt": 20 + max(0, v), "damage_taken": 10, "pickups": 0, "faults": 0,
          "timeouts": 0, "avg_ms": 0.1, "max_ms": 0.2} for s, v in (("A", sa), ("B", sb))}
res = {"winner": w, "reason": "kill" if w else "time: draw", "ticks": 100, "seed": x.seed, "stats": st,
       "names": {"A": names[0], "B": names[1]}, "violations": viol}
out = pathlib.Path(x.out); out.mkdir(parents=True, exist_ok=True)
(out / "result.json").write_text(json.dumps(res))
(out / "replay.js").write_text("window.REPLAY = {};")
(out / "index.html").write_text("<script src='replay.js'></script>")
with open(pathlib.Path(__file__).parent / "calls.log", "a") as f:
    f.write(x.out + "\n")
'''

# The game project's recorder: writes game.mp4 + poster.jpg beside each replay (the real one draws frames).
RECORD_STUB = r'''
import pathlib, sys
args = sys.argv[1:]
dirs = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] not in ("--game", "--speed"))]
for d in dirs:
    (pathlib.Path(d) / "game.mp4").write_bytes(b"mp4")
    (pathlib.Path(d) / "poster.jpg").write_bytes(b"jpg")
    with open(pathlib.Path(__file__).parent / "records.log", "a") as f:
        f.write(d + "\n")
'''


def _load(name):
    sys.path.insert(0, str(SKILL))
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SKILL / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(k, v)
    p = tmp_path / "proj"
    (p / "arena").mkdir(parents=True)
    (p / "arena" / "match.py").write_text(MATCH_STUB)
    (p / "arena" / "record.py").write_text(RECORD_STUB)
    g = p / "games" / "duel"
    for b, n in (("random", 0), ("chaser", 1)):
        (g / "bots" / b).mkdir(parents=True)
        (g / "bots" / b / "bot.py").write_text(f"STRENGTH = {n}\n")
    (g / "engine.py").write_text("")
    (g / "rules.md").write_text("# Duel rules\nBe strong.\n")
    (g / "game.yaml").write_text(yaml.safe_dump({"name": "duel", "title": "Duel", "summary": "Strength wins",
                                                 "baselines": ["random", "chaser"]}))
    sh(p, "init", "-q", "-b", "main")
    sh(p, "add", "-A")
    sh(p, "commit", "-qm", "base")
    return p


def _comp(cm, repo, strengths, review=None):
    c = cm.Comp(str(repo), "duel")
    c.dir.mkdir(parents=True)
    roster = [{"label": f"P{i}", "kind": "gateway", "model": "local:qwen"} for i in range(1, len(strengths) + 1)]
    s = {"title": "Duel", "status": "ready", "round": 0, "max_rounds": 1, "base": "main", "format": "bracket",
         "game": "duel", "best_of": 3, "timeout_min": 1, "review_min": 1, "harness": "true", "roster": roster}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    return c


def fake_builds(cm, monkeypatch, plan):
    """plan[label] = list of strengths per build (None: the gate fails). Commits bot/bot.py like an agent would."""
    seen = []

    def build_entry(c, s, rnd, i, who, bb, timeout):
        label = who["label"]
        wt = c.ensure_worktree(label, "main")
        out = c.dir / "rounds" / str(rnd) / label
        out.mkdir(parents=True, exist_ok=True)
        # the prompt is built as the real build would build it
        (out / "prompt.md").write_text(cm.competitor_prompt(c, s, label, rnd, wt, out, who))
        steps = plan[label]
        v = steps[min(len(seen_for(label)), len(steps) - 1)]
        seen.append((label, rnd))
        if v is not None:
            (wt / "bot").mkdir(exist_ok=True)
            (wt / "bot" / "bot.py").write_text(f"STRENGTH = {v}\n")
            (wt / "notes.txt").write_text("outside bot/")
            sh(wt, "add", "-A")
            sh(wt, "commit", "-qm", f"r{rnd}", "--allow-empty")
        (out / "diff.patch").write_text(sh(wt, "diff", "main...HEAD"))
        (out / "harness.log").write_text(f"$ gate\nexit {0 if v is not None and v != 0 else 1}\n")
        if v == 99:      # this build peeked at a rival
            (out / "peeks.json").write_text(json.dumps(["Bash: compete/duel/p1"]))
        return {"label": label, "model": who["model"], "kind": who["kind"], "dir": str(out), "branch": c.branch(label),
                "sha": sh(wt, "rev-parse", "--short", "HEAD"), "harness_ok": v is not None and v != 0}

    def seen_for(label):
        return [x for x in seen if x[0] == label]

    monkeypatch.setattr(cm, "build_entry", build_entry)
    return seen


def test_a_full_bracket_of_eight(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5, 9], "P2": [7], "P3": [3], "P4": [None], "P5": [6, 20], "P6": [4], "P7": [2], "P8": [8, 8]}
    c = _comp(cm, repo, list(plan.values()))
    seen = fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert c.spec()["status"] == "done" and st["phase"] == "champion"
    # P4 failed the gate: plays as the random bot (strength 0), seeded last
    assert st["competitors"]["P4"]["seed"] == 8 and not st["competitors"]["P4"].get("bot")
    # seeds from the qualifier: all real bots beat both baselines, so the damage margin (strength here) decides
    seeds = {lab: st["competitors"][lab]["seed"] for lab in plan}
    assert [lab for lab, _ in sorted(seeds.items(), key=lambda x: x[1])] == ["P8", "P2", "P5", "P1", "P6", "P3", "P7", "P4"]
    first = st["tree"][0]["matches"]
    assert [(m["a"], m["b"]) for m in first] == [("P8", "P4"), ("P1", "P6"), ("P2", "P7"), ("P5", "P3")]
    assert first[0]["winner"] == "P8" and len(first[0]["games"]) == 2       # best of 3: two straight wins
    # sides alternate, and nobody's bot is in the match folders
    assert [g["A"] for g in first[0]["games"]] == ["P8", "P4"]
    assert not list((c.dir / "bracket").rglob("bot.py"))
    # reviews: only the survivors build again, each with its own games only
    assert sorted(x for x in seen if x[1] == 2) == [("P1", 2), ("P2", 2), ("P5", 2), ("P8", 2)]
    p8 = (c.dir / "rounds" / "2" / "P8" / "prompt.md").read_text()
    assert "REVIEW WINDOW" in p8 and "L1M1" in p8 and "L1M4" not in p8 and "Duel rules" in p8
    assert sorted(p.name for p in (c.dir / "rounds" / "2" / "P8" / "matches").iterdir()) == ["L1M1"]
    # P5 got stronger in its review and won; P1 (9 after its review) beat P8 (8) in the semis
    assert st["champion"] == "P5"
    final = st["tree"][2]["matches"][0]
    assert {final["a"], final["b"]} == {"P5", "P1"}
    b = c.board()
    top = b["entries"][0]
    assert (top["label"], top["score"], top["placement"], top["wins"], top["losses"]) == ("P5", 10.0, "1", 3, 0)
    rest = {e["label"]: (e["placement"], e["score"]) for e in b["entries"]}
    assert rest["P1"] == ("2", 8.0) and rest["P8"][0] == "3-4" and rest["P4"] == ("5-8", 4.0)
    assert {h["round"] for h in b["history"]} == {1, 2, 3} and all(h["model"] == "local:qwen" for h in b["history"])
    kinds = [json.loads(x)["kind"] for x in (c.dir / "events.jsonl").read_text().splitlines()]
    assert "winner" in kinds and "note" in kinds     # notes.txt outside bot/ is noted, not used
    # every game played (qualifier and matches) was recorded as it finished, once
    played = sorted({p.parent for p in (c.dir / "bracket").rglob("result.json")})
    assert played and all((d / "game.mp4").exists() and (d / "poster.jpg").exists() for d in played)
    rec = (repo / "arena" / "records.log").read_text().split()
    assert len(rec) == len(set(rec)) == len(played)


def test_the_backfill_records_only_what_is_missing(repo, monkeypatch):
    br = _load("bracket")
    folder = repo / ".party" / "competitions" / "old"
    for d in ("bracket/L1M1/g1", "bracket/L1M1/g2", "bracket/qualifier/P1-random-1"):
        (folder / d).mkdir(parents=True)
        (folder / d / "replay.js").write_text("window.REPLAY = {};")
    (folder / "bracket/L1M1/g2/game.mp4").write_bytes(b"old")
    total, done = br.record_all(repo, folder, {"game": "duel"})
    assert (total, done) == (3, 3)
    assert (folder / "bracket/L1M1/g2/game.mp4").read_bytes() == b"old"
    assert len((repo / "arena" / "records.log").read_text().split()) == 2
    # a project without a recorder: nothing to do, nothing fails
    (repo / "arena" / "record.py").unlink()
    (folder / "bracket/L1M1/g1/game.mp4").unlink()
    assert br.record_all(repo, folder, {"game": "duel"}) == (3, 2)


def test_draws_replay_violations_disqualify_and_byes(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [5], "P2": [5], "P3": [-1]}     # P3: a sandbox violation in its first game
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert st["competitors"]["P3"]["dq"].startswith("sandbox violation")
    assert st["levels"] == 2 and any(m.get("bye") for m in st["tree"][0]["matches"])
    final = st["tree"][1]["matches"][0]
    # P1 and P2 draw every game: best_of + 3 games, then level on damage, the higher seed wins
    assert {final["a"], final["b"]} == {"P1", "P2"} and len(final["games"]) == 6
    assert final["how"].startswith("level on games and damage")
    assert c.spec()["status"] == "done" and c.board()["entries"][-1]["dq"]


def test_a_restart_never_replays_a_finished_game(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [3], "P2": [2]}
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    calls = (repo / "arena" / "calls.log").read_text().splitlines()
    st = json.loads((c.dir / "bracket.json").read_text())
    st["tree"][0]["matches"][0].update(done=False, winner=None)
    st.pop("champion")
    (c.dir / "bracket.json").write_text(json.dumps(st))
    cm.cmd_run(c)
    assert (repo / "arena" / "calls.log").read_text().splitlines() == calls
    assert c.spec()["winner"] == "P1"


def test_the_fence_covers_the_bracket(repo):
    cm = _load("compete")
    c = _comp(cm, repo, [[1], [1]])
    s = c.spec()
    denies = cm.rival_denies(c, s, "P1")
    assert any("/bracket/**" in d for d in denies) and any(d.endswith("bracket.json)") for d in denies)
    log = c.dir / "agent.log"
    log.write_text(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": f"cat {c.dir}/bracket/L1M1/g1/result.json"}}]}}) + "\n")
    assert cm.peeks(c, s, "P1", log)
    assert "bracket" in cm.PRIVATE


def test_seed_order_and_games_list(repo):
    br = _load("bracket")
    assert br.seed_order(8) == [1, 8, 4, 5, 2, 7, 3, 6]
    assert br.seed_order(4) == [1, 4, 2, 3]
    assert br.list_games(repo) == [{"name": "duel", "title": "Duel", "summary": "Strength wins"}]


# --- Party: create, options, the board, replays -------------------------------------------------

def _game(env):
    g = env.project_dir / "games" / "tanks"
    (g / "bots" / "random").mkdir(parents=True)
    (g / "engine.py").write_text("")
    (g / "game.yaml").write_text("title: Tanks\nsummary: A tank duel\n")
    (env.project_dir / "games" / "notagame").mkdir()


def test_create_a_bracket_from_the_form(client, project, env, monkeypatch):
    from party_server import competition_control as cc
    monkeypatch.setattr(cc, "options", lambda gw: {"competitors": [{"kind": "gateway", "model": "local:qwen"}],
                                                   "judges": [], "defaults": {}})
    _game(env)
    pid = project["id"]
    assert client.get(f"/projects/{pid}/competitions-options").json()["games"] == [
        {"name": "tanks", "title": "Tanks", "summary": "A tank duel", "max_players": 2}]
    body = {"title": "Tank duel", "competitors": [{"kind": "gateway", "model": "local:qwen"}] * 8,
            "format": "bracket", "game": "tanks", "best_of": 3, "minutes": 60, "review_minutes": 30}
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, game="chess")).status_code == 400
    assert client.post(f"/projects/{pid}/competitions", json=dict(body, best_of=2)).status_code == 400
    r = client.post(f"/projects/{pid}/competitions", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"slug": "tank-duel", "setup_chat": None}      # no setup chat: the game is the spec
    d = env.project_dir / ".party" / "competitions" / "tank-duel"
    spec = yaml.safe_load((d / "competition.yaml").read_text())
    assert spec["status"] == "ready" and spec["auto_start"] and spec["format"] == "bracket" and spec["game"] == "tanks"
    assert spec["harness"] == "python3 arena/gate.py --game tanks {worktree} {out}" and spec["harness_lock"] is False
    assert spec["max_rounds"] == 3 and spec["review_min"] == 30 and [w["label"] for w in spec["roster"]][-1] == "P8"
    assert "bracket/" in (d / ".gitignore").read_text() and "best of 3" in (d / "brief.md").read_text()
    assert not env.runs()      # no chat started
    got = client.get(f"/projects/{pid}/competitions/tank-duel").json()
    assert got["format"] == "bracket" and got["bracket"]["phase"] == "building" and got["bracket_tree"] is None


def test_the_board_shows_the_tree_and_replays_play_sandboxed(client, project, env):
    from fastapi.testclient import TestClient
    pid = project["id"]
    d = env.project_dir / ".party" / "competitions" / "duel"
    g = d / "bracket" / "L1M1" / "g1"
    g.mkdir(parents=True)
    (g / "index.html").write_text("<script src='replay.js'></script>viewer")
    (g / "replay.js").write_text("window.REPLAY = {};")
    (d / "rounds" / "1" / "P2").mkdir(parents=True)
    (d / "rounds" / "1" / "P2" / "secret.py").write_text("STRENGTH = 9")
    (d / "competition.yaml").write_text(yaml.safe_dump({"title": "Duel", "status": "running", "format": "bracket",
                                                        "game": "tanks", "roster": []}))
    tree = {"phase": "playing", "level": 1, "levels": 2, "game": "tanks",
            "tree": [{"level": 1, "name": "Semifinals", "matches": [{"id": "L1M1", "a": "P1", "b": "P2", "games": [
                {"n": 1, "A": "P1", "B": "P2", "winner": "P1", "dir": "bracket/L1M1/g1"}]}]}]}
    (d / "bracket.json").write_text(json.dumps(tree))
    got = client.get(f"/projects/{pid}/competitions/duel").json()
    assert got["bracket"] == {"phase": "playing", "level": 1, "levels": 2, "level_name": "Semifinals", "game": "tanks",
                              "champion": None, "season": 1, "max_seasons": 1}
    assert got["bracket_tree"]["tree"][0]["matches"][0]["games"][0]["dir"] == "bracket/L1M1/g1"
    for bad in ("rounds/1/P2", "bracket/../rounds/1", "bracket/L1M1/../../rounds", "/etc", "bracket/L1M1/g9"):
        assert client.post(f"/projects/{pid}/competitions/duel/bracket/replay", json={"dir": bad}).status_code in (400, 404), bad
    link = client.post(f"/projects/{pid}/competitions/duel/bracket/replay", json={"dir": "bracket/L1M1/g1"}).json()
    anon = TestClient(env.client().app)
    r = anon.get(link["url"])
    assert r.status_code == 200 and "viewer" in r.text and "connect-src 'none'" in r.headers["content-security-policy"]
    tok = link["url"].split("/")[2]
    assert anon.get(f"/previews/{tok}/replay.js").status_code == 200
    for bad in ("../../../rounds/1/P2/secret.py", "../g2/index.html", "%2e%2e/%2e%2e/%2e%2e/competition.yaml"):
        assert anon.get(f"/previews/{tok}/{bad}").status_code in (401, 404), bad
    assert link["video"] is None and link["poster"] is None
    # once recorded: the MP4 plays from the same link, seekable (a Range request answers 206)
    (g / "game.mp4").write_bytes(bytes(range(256)) * 40)
    (g / "poster.jpg").write_bytes(b"\xff\xd8poster")
    link = client.post(f"/projects/{pid}/competitions/duel/bracket/replay", json={"dir": "bracket/L1M1/g1"}).json()
    assert link["video"].endswith("/game.mp4") and link["poster"].endswith("/poster.jpg")
    v = anon.get(link["video"], headers={"Range": "bytes=0-99"})
    assert v.status_code == 206 and v.headers["content-type"] == "video/mp4" and len(v.content) == 100
    row = client.get(f"/projects/{pid}/competitions/duel").json()["bracket_tree"]["tree"][0]["matches"][0]["games"][0]
    assert row["video"] is True and row["poster"] == "bracket/L1M1/g1/poster.jpg"
    # a token for a folder outside bracket/ is refused even when signed
    from party_server import competition_human as ch
    forged = ch.make_token(env.config().token, pid, "duel", ch.REPLAY_ROUND, "rounds/1/P2")
    assert anon.get(f"/previews/{forged}/secret.py").status_code == 404


def test_a_peek_at_a_rival_disqualifies(repo, monkeypatch):
    cm = _load("compete")
    plan = {"P1": [3], "P2": [99]}       # P2 is strongest but read P1's branch
    c = _comp(cm, repo, list(plan.values()))
    fake_builds(cm, monkeypatch, plan)
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert st["competitors"]["P2"]["dq"].startswith("read a rival's")
    assert st["champion"] == "P1" and st["tree"][0]["matches"][0].get("walkover")


def test_a_draw_is_worth_a_loss(repo, monkeypatch):
    cm = _load("compete")
    c = _comp(cm, repo, [[5], [3]])
    fake_builds(cm, monkeypatch, {"P1": [5], "P2": [3]})
    br = cm.bracket.Bracket
    real = br.game_row

    def drawn(res, n, a, b, rel):
        row = real(res, n, a, b, rel)
        if "/qualifier/P1-" in rel:
            row["winner"] = None
        return row
    monkeypatch.setattr(br, "game_row", staticmethod(drawn))
    cm.cmd_run(c)
    st = json.loads((c.dir / "bracket.json").read_text())
    assert st["qualifier"]["points"]["P1"] == 0
    p = (c.dir / "rounds" / "1" / "P1" / "prompt.md").read_text()
    assert "Treat a draw exactly as you treat a loss" in p and "0 for a draw or a loss" in p
