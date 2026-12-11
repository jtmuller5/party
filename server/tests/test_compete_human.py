"""Human-judged competitions (competition_human.py, skills/compete/human.py): the blind round,
the verdict file, the live preview route's confinement and CSP, the notification, and the
runner's wait (durable across a restart) turning a verdict into leaderboard rows."""
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

SKILL = Path(__file__).resolve().parents[2] / "skills" / "compete"


def _load(name):
    sys.path.insert(0, str(SKILL))
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SKILL / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _human_comp(env, status="awaiting_judge", rnd=1):
    d = env.project_dir / ".party" / "competitions" / "walk"
    d.mkdir(parents=True)
    spec = {"title": "Explain it", "status": status, "round": rnd, "max_rounds": 3, "target": 9.5,
            "harness": "true", "axes": {"Overall": 10.0},
            "roster": [{"label": "P1", "kind": "claude", "model": "opus"},
                       {"label": "P2", "kind": "claude", "model": "sonnet"},
                       {"label": "P3", "kind": "codex", "model": "astra"}],
            "judges": [{"name": "Me", "kind": "human"}]}
    (d / "competition.yaml").write_text(yaml.safe_dump(spec))
    r = d / "rounds" / str(rnd)
    for label, ok in (("P1", True), ("P2", True), ("P3", False)):
        ev = r / label / "evidence"
        (ev / "site" / "assets").mkdir(parents=True)
        (ev / "site" / "index.html").write_text("<script src='assets/app.js'></script>hello")
        (ev / "site" / "assets" / "app.js").write_text("console.log(1)")
        (ev / "shot1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (ev / "walk.webm").write_bytes(b"webm")
        (r / label / "harness.log").write_text(f"$ h\nexit {0 if ok else 1}\nout\n")
        (r / label / "submission.md").write_text("My write-up " + "x" * 3000)
    (r / "aliases.json").write_text(json.dumps({"A": "P2", "B": "P3", "C": "P1"}))
    (r / "awaiting.json").write_text(json.dumps({"round": rnd, "since": "2026-12-11T10:00:00Z",
                                                 "entries": ["P1", "P2", "P3"]}))
    (d.parent.parent.parent / "secret.txt").write_text("not yours")
    return d


def test_the_csp_matches_the_harness_copy():
    from party_server import competition_human as ch
    human = _load("human")
    assert ch.PREVIEW_CSP == human.PREVIEW_CSP
    assert "connect-src 'none'" in ch.PREVIEW_CSP and "frame-ancestors 'none'" in ch.PREVIEW_CSP


def test_the_round_is_blind_until_the_verdict(client, project, env):
    _human_comp(env)
    pid = project["id"]
    c = client.get(f"/projects/{pid}/competitions/walk").json()
    assert c["status"] == "awaiting_judge" and c["human_judge"] is True
    assert c["awaiting"] == {"round": 1, "since": "2026-12-11T10:00:00Z", "entries": 3}
    h = client.get(f"/projects/{pid}/competitions/walk/rounds/1/human").json()
    assert h["awaiting"] is True and [x["alias"] for x in h["cards"]] == ["A", "B", "C"]
    a, b, _ = h["cards"]
    assert "label" not in a and "model" not in a and "P2" not in json.dumps({k: v for k, v in a.items() if k != "images"})
    assert a["site"] is True and a["videos"] == ["walk.webm"] and a["images"] == ["rounds/1/P2/evidence/shot1.png"]
    assert a["writeup_cut"] and len(a["writeup"]) <= 1501
    assert b["dq"] is True and b["dq_reason"].startswith("The harness failed")


def test_a_verdict_is_written_by_label_and_reveals_the_models(client, project, env):
    d = _human_comp(env)
    pid = project["id"]
    url = f"/projects/{pid}/competitions/walk/rounds/1/verdict"
    # Every playable entry needs a score, in 0.5 steps.
    assert client.post(url, json={"scores": {"A": {"score": 7}}}).status_code == 400
    assert client.post(url, json={"scores": {"A": {"score": 7.3}, "C": {"score": 5}}}).status_code == 400
    assert client.post(url, json={"scores": {"Z": {"score": 7}}}).status_code == 400
    r = client.post(url, json={"scores": {"A": {"score": 7.5, "note": "Clear steps"}, "C": {"score": 8}},
                               "order": ["C", "A", "B"]})
    assert r.status_code == 200, r.text
    v = json.loads((d / "rounds" / "1" / "human_verdict.json").read_text())
    assert v["entries"] == {"P2": {"score": 7.5, "note": "Clear steps"}, "P1": {"score": 8.0, "note": ""}}
    assert v["order"] == ["P1", "P2", "P3"] and v["by"] == "Me" and v["at"]
    cards = {x["alias"]: x for x in r.json()["round"]["cards"]}
    assert (cards["A"]["label"], cards["A"]["model"], cards["A"]["score"]) == ("P2", "sonnet", 7.5)
    assert client.post(url, json={"scores": {"A": {"score": 7}, "C": {"score": 5}}}).status_code == 409


def test_the_preview_route_is_confined_signed_and_sandboxed(env, project):
    d = _human_comp(env)
    pid = project["id"]
    anon = TestClient(env.client().app)   # no bearer token
    authed = env.client()
    link = authed.post(f"/projects/{pid}/competitions/walk/rounds/1/A/preview").json()
    assert link["url"].endswith("/site/") and link["expires_in"] == 7200
    r = anon.get(link["url"])
    assert r.status_code == 200 and "hello" in r.text and r.headers["content-type"].startswith("text/html")
    assert r.headers["content-security-policy"].count("connect-src 'none'") == 1
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    js = anon.get(link["url"] + "assets/app.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert anon.get(link["videos"][0]).status_code == 200
    tok = link["url"].split("/")[2]
    # Nothing outside the entry's evidence folder: not a rival's, not the project's.
    (d / "rounds" / "1" / "P2" / "evidence" / "out").symlink_to(d.parent.parent.parent / "secret.txt")
    for bad in ("../harness.log", "../../P1/evidence/site/index.html", "%2e%2e/%2e%2e/%2e%2e/competition.yaml", "out"):
        assert anon.get(f"/previews/{tok}/{bad}").status_code in (401, 404), bad   # a client may fold ../ itself
    # A forged or expired token is refused, and other routes still need the bearer token.
    payload, sig = tok.split(".")
    assert anon.get(f"/previews/{payload}.{'A' * len(sig)}/site/").status_code in (401, 404)
    from party_server import competition_human as ch
    old = ch.make_token(env.config().token, pid, "walk", 1, "P2", minutes=-1)
    assert anon.get(f"/previews/{old}/site/").status_code == 404
    assert anon.get(f"/projects/{pid}/competitions/walk").status_code == 401


def test_one_notification_per_round(client, project, env):
    _human_comp(env)
    from party_server import competition_human as ch
    app = client.app.state.party
    assert ch.notify_once(app) == [f"competition:{project['id']}:walk:1"]
    assert ch.notify_once(app) == []
    [n] = [x for x in client.get("/notifications").json() if x["loop_id"].startswith("competition:")]
    assert n["title"] == "Round 1 ready to judge: 3 entries" and n["project_id"] == project["id"]
    # Dismissed in For you: it stays dismissed.
    assert client.delete(f"/notifications/{n['id']}").status_code == 200
    assert ch.notify_once(app) == []


def test_rolling_is_refused_with_a_human_judge(client, project, env):
    r = client.post(f"/projects/{project['id']}/competitions",
                    json={"title": "T", "competitors": [{"kind": "claude", "model": "opus"}, {"kind": "claude", "model": "sonnet"}],
                          "judge": "human", "rolling": True})
    assert r.status_code == 400
    r = client.post(f"/projects/{project['id']}/competitions",
                    json={"title": "T", "competitors": [{"kind": "claude", "model": "opus"}, {"kind": "claude", "model": "sonnet"}],
                          "judge": "human"})
    assert r.status_code == 200, r.text
    spec = yaml.safe_load((env.project_dir / ".party" / "competitions" / r.json()["slug"] / "competition.yaml").read_text())
    assert spec["judges"] == [{"name": "Me", "kind": "human", "focus": "everything"}] and spec["axes"] == {"Overall": 10.0}
    assert client.patch(f"/projects/{project['id']}/competitions/{r.json()['slug']}", json={"rolling": True}).status_code == 400


# --- The runner ---------------------------------------------------------------------------------

def sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(k, v)
    p = tmp_path / "proj"
    p.mkdir()
    sh(p, "init", "-q", "-b", "main")
    (p / "page.html").write_text("base\n")
    sh(p, "add", "-A")
    sh(p, "commit", "-qm", "base")
    return p


def _runner_comp(cm, repo):
    c = cm.Comp(str(repo), "walk")
    c.dir.mkdir(parents=True)
    s = {"title": "Walk", "status": "running", "round": 1, "max_rounds": 1, "target": 9.5, "base": "main",
         "harness": "true", "roster": [{"label": "P1", "kind": "claude", "model": "opus"},
                                       {"label": "P2", "kind": "claude", "model": "sonnet"}],
         "judges": [{"name": "Me", "kind": "human"}], "axes": {"Overall": 10.0}}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    for label, ok in (("P1", 0), ("P2", 0)):   # built before: each entry reuses its harness.log
        c.ensure_worktree(label, "main")
        out = c.dir / "rounds" / "1" / label
        (out / "evidence").mkdir(parents=True)
        (out / "evidence" / "a.png").write_bytes(b"png")
        (out / "harness.log").write_text(f"$ true\nexit {ok}\n")
    return c


def test_the_runner_waits_durably_then_scores_the_verdict(repo, monkeypatch):
    cm = _load("compete")
    human = sys.modules.get("human") or _load("human")
    monkeypatch.setattr(human, "POLL", 0.05)
    c = _runner_comp(cm, repo)
    rdir = c.dir / "rounds" / "1"
    # First run: it waits; STOP ends it (as a restart would), with the wait written down.
    t = threading.Thread(target=lambda: cm.cmd_run(c))
    t.start()
    for _ in range(200):
        if c.spec()["status"] == "awaiting_judge":
            break
        time.sleep(0.05)
    assert c.spec()["status"] == "awaiting_judge"
    al = json.loads((rdir / "aliases.json").read_text())
    assert sorted(al.values()) == ["P1", "P2"] and (rdir / "awaiting.json").exists()
    (c.dir / "STOP").write_text("")
    t.join(10)
    assert c.spec()["status"] == "stopped"
    # Restart: the same round, the same aliases, nothing rebuilt; the verdict scores it.
    t = threading.Thread(target=lambda: cm.cmd_run(c))
    t.start()
    for _ in range(200):
        if c.spec()["status"] == "awaiting_judge":
            break
        time.sleep(0.05)
    assert json.loads((rdir / "aliases.json").read_text()) == al
    (rdir / "human_verdict.json").write_text(json.dumps(
        {"entries": {"P1": {"score": 6.5, "note": "Too dense"}, "P2": {"score": 8, "note": "It clicked"}},
         "order": ["P2", "P1"], "by": "Me", "at": "2026-12-11T12:00:00Z"}))
    t.join(20)
    assert not t.is_alive()
    b = c.board()
    assert [(e["label"], e["score"], e["judge"], e["human_rank"]) for e in b["entries"]] == [
        ("P2", 8.0, "human", 1), ("P1", 6.5, "human", 2)]
    assert b["entries"][0]["axes"] == {"Overall": {"score": 8.0, "weight": 10.0, "why": "It clicked"}}
    assert b["entries"][0]["nudges"] == ["It clicked"]
    assert all(h["judge"] == "human" for h in b["history"])
    assert json.loads((rdir / "P2" / "judge.json").read_text())["judge"] == "human"
    assert c.spec()["status"] == "done"
    kinds = [json.loads(x)["kind"] for x in (c.dir / "events.jsonl").read_text().splitlines()]
    assert kinds.count("awaiting_judge") == 2 and "start" not in kinds


def test_rolling_with_a_human_judge_fails_at_start(repo):
    cm = _load("compete")
    c = _runner_comp(cm, repo)
    s = c.spec()
    s["rolling"] = True
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    with pytest.raises(RuntimeError):
        cm.cmd_run(c)
    assert c.spec()["status"] == "failed"


def test_the_preview_handler_itself_refuses_paths_out_of_the_folder(client, project, env):
    """httpx folds ../ before sending, so call the handler with the raw path too."""
    from fastapi import HTTPException
    from party_server import competition_human as ch
    _human_comp(env)
    app = client.app.state.party
    tok = ch.make_token(env.config().token, project["id"], "walk", 1, "P2")
    assert ch.serve_preview(tok, "site/index.html", app).status_code == 200
    for bad in ("../harness.log", "../../P1/evidence/site/index.html", "../../../../competition.yaml", "/etc/passwd"):
        with pytest.raises(HTTPException) as e:
            ch.serve_preview(tok, bad, app)
        assert e.value.status_code == 404, bad
