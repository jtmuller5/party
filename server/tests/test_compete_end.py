"""End competition (competition_control.end): stops one competition now (its runner, its builds,
its harness runs) and marks it `ended`, leaving every other competition alone; idempotent;
final until Keep going; and the runner never restarts an ended competition."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from party_server import competition_control as cc

SAMPLE = Path(__file__).with_name("fixtures") / "competitions" / "sample"
SKILL = Path(__file__).resolve().parents[2] / "skills" / "compete"

# A runner: named compete.py and called as `compete.py run <project> <slug>`, so Party knows it.
# It starts a build (`claude -p` in P1's worktree, its own session, as the runner does) and a
# harness (a plain process naming P2's worktree), then waits.
RUNNER = r'''
import os, subprocess, sys, time
project, slug, claude = sys.argv[2], sys.argv[3], os.environ["FAKE_CLAUDE"]
p = os.path.dirname(project) + "/" + os.path.basename(project)
wt1, wt2 = f"{p}-{slug}-p1", f"{p}-{slug}-p2"
subprocess.Popen([claude, "-p", "build"], cwd=wt1, start_new_session=True)
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", wt2 + "/out"], start_new_session=True)
time.sleep(120)
'''
CLAUDE = "#!/usr/bin/env python3\nimport time\ntime.sleep(120)\n"


def _comp(env, slug, tmp):
    d = env.project_dir / ".party" / "competitions" / slug
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SAMPLE, d)
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps({"ts": "2026-12-06T22:00:00Z", "round": 2, "kind": "start", "who": "P1", "text": "claude:opus building"}) + "\n")
    for lab in ("p1", "p2"):
        Path(f"{env.project_dir}-{slug}-{lab}").mkdir()
    return d


def _start(env, d, slug, tmp):
    fake = tmp / "fake" / "compete.py"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text(RUNNER)
    proc = subprocess.Popen([sys.executable, str(fake), "run", str(env.project_dir), slug], start_new_session=True)
    (d / "runner.pid").write_text(f"{proc.pid}\n")
    return proc


def _ours(env, d, slug):
    return set(cc.competition_processes(str(env.project_dir), str(d), slug, cc.LABELS))


def _wait(f, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.1)
    return False


def _alive(pid):
    return os.path.exists(f"/proc/{pid}") and not cc._zombie(pid)


def test_end_stops_one_competition_now_and_leaves_the_others(client, project, env, monkeypatch, tmp_path):
    monkeypatch.setattr(cc, "_scopes", lambda p, s: [])          # no real systemd scopes in a test
    monkeypatch.setattr(cc, "KILL_GRACE", 3)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "claude").write_text(CLAUDE)
    (bindir / "claude").chmod(0o755)
    monkeypatch.setenv("FAKE_CLAUDE", str(bindir / "claude"))
    # Two competitions whose names start the same: ending `sample` must not touch `sample-b`.
    a = _comp(env, "sample", tmp_path)
    b = _comp(env, "sample-b", tmp_path)
    ra, rb = _start(env, a, "sample", tmp_path), _start(env, b, "sample-b", tmp_path)
    from party_server.loops import loop_notify
    with loop_notify._db() as conn:
        for slug in ("sample", "sample-b"):
            conn.execute("INSERT INTO loop_notifications (loop_id, loop_name, chat_id, kind, ok, title, body, created_at) "
                         "VALUES (?, ?, NULL, 'competition', 1, 'Round 2 ready to judge', '', ?)",
                         (f"competition:{project['id']}:{slug}:2", slug, time.time()))
        conn.commit()
    try:
        assert _wait(lambda: len(_ours(env, a, "sample")) == 3 and len(_ours(env, b, "sample-b")) == 3)
        theirs = _ours(env, b, "sample-b")
        mine = _ours(env, a, "sample")
        assert not mine & theirs
        base = f"/projects/{project['id']}/competitions/sample"
        r = client.post(f"{base}/end")
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["ended"] and not got["already"]
        assert set(got["stopped"]) >= mine
        assert _wait(lambda: not any(_alive(p) for p in mine))
        assert all(_alive(p) for p in theirs)                      # the other competition runs on
        ra.wait(timeout=5)
        assert rb.poll() is None
        spec = yaml.safe_load((a / "competition.yaml").read_text())
        assert spec["status"] == "ended" and spec["ended"]["round"] == 2
        assert yaml.safe_load((b / "competition.yaml").read_text())["status"] == "running"
        marker = json.loads((a / "ENDED").read_text())
        assert marker["reason"] == "ended by the owner" and marker["at"]
        assert (a / "STOP").exists() and not (a / "rounds" / "2" / "P1" / "BAIL").exists()
        assert (a / "leaderboard.json").read_text() == (SAMPLE / "leaderboard.json").read_text()   # board kept
        ended_ev = [json.loads(l) for l in (a / "events.jsonl").read_text().splitlines() if '"ended"' in l]
        assert len(ended_ev) == 1 and ended_ev[0]["text"] == "ended by the owner"
        c = got["competition"]
        assert (c["status"], c["runner"]["alive"], c["ended"]["round"]) == ("ended", False, 2)
        notes = [n["loop_id"] for n in client.get("/notifications").json() if n["loop_id"].startswith("competition:")]
        assert notes == [f"competition:{project['id']}:sample-b:2"]
        # Again: nothing more happens.
        r2 = client.post(f"{base}/end")
        assert r2.status_code == 200 and r2.json()["already"]
        assert len([l for l in (a / "events.jsonl").read_text().splitlines() if '"ended"' in l]) == 1
        # Final: Start refuses; listed with the finished ones.
        assert client.post(f"{base}/start").status_code == 409
        assert "sample" not in {x["slug"] for x in client.get("/competitions?active=1").json()}
    finally:
        for p in (ra, rb):
            try:
                os.killpg(p.pid, 9)
            except OSError:
                pass
        for pid in _ours(env, b, "sample-b") | _ours(env, a, "sample"):
            try:
                os.killpg(pid, 9)
            except OSError:
                pass


@pytest.mark.parametrize("status", ["stopped", "done", "awaiting_judge", "failed"])
def test_end_is_safe_on_one_that_is_not_running(client, project, env, monkeypatch, tmp_path, status):
    monkeypatch.setattr(cc, "_scopes", lambda p, s: [])
    d = _comp(env, "sample", tmp_path)
    spec = yaml.safe_load((d / "competition.yaml").read_text())
    spec["status"] = status
    (d / "competition.yaml").write_text(yaml.safe_dump(spec))
    r = client.post(f"/projects/{project['id']}/competitions/sample/end")
    assert r.status_code == 200, r.text
    assert r.json()["competition"]["status"] == "ended"


def test_keep_going_takes_an_ended_competition_back(client, project, env, monkeypatch, tmp_path):
    monkeypatch.setattr(cc, "_scopes", lambda p, s: [])
    d = _comp(env, "sample", tmp_path)
    spec = yaml.safe_load((d / "competition.yaml").read_text())
    spec["status"] = "stopped"
    (d / "competition.yaml").write_text(yaml.safe_dump(spec))
    base = f"/projects/{project['id']}/competitions/sample"
    assert client.post(f"{base}/end").status_code == 200
    fake = tmp_path / "compete.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(cc, "runner_argv", lambda p, s: [sys.executable, str(fake), "run", p, s])
    r = client.post(f"{base}/keep-going", json={"rounds": 1})
    assert r.status_code == 200, r.text
    try:
        assert not (d / "ENDED").exists()
        spec = yaml.safe_load((d / "competition.yaml").read_text())
        assert spec["status"] == "running" and "ended" not in spec
    finally:
        os.kill(r.json()["pid"], 9)


def test_the_runner_never_restarts_an_ended_competition(tmp_path):
    sys.path.insert(0, str(SKILL))
    s = importlib.util.spec_from_file_location("compete_end_under_test", SKILL / "compete.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    proj = tmp_path / "proj"
    c = m.Comp(str(proj), "x")
    c.dir.mkdir(parents=True)
    (c.dir / "competition.yaml").write_text(yaml.safe_dump({"title": "X", "status": "ended", "round": 1, "max_rounds": 3,
                                                            "target": 9, "roster": [], "judges": []}))
    (c.dir / "ENDED").write_text(json.dumps({"at": "2026-12-12T00:00:00Z", "reason": "ended by the owner"}))
    before = (c.dir / "competition.yaml").read_text()
    m.cmd_run(c)                                   # a reboot, or a runner started by hand
    assert (c.dir / "competition.yaml").read_text() == before
    assert c.stopped()
    # A runner still alive when it was ended cannot write anything but ended.
    c.save(status="stopped")
    assert c.spec()["status"] == "ended"
