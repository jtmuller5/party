"""The compete skill's runner (skills/compete/compete.py), at the git level: best ball resets
the other competitors' worktrees to one entry's code and tags what they had."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

SRC = Path(__file__).resolve().parents[2] / "skills" / "compete" / "compete.py"


@pytest.fixture
def mod():
    spec = importlib.util.spec_from_file_location("compete_runner_under_test", SRC)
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
    p.mkdir()
    sh(p, "init", "-q", "-b", "main")
    (p / "figure.js").write_text("base\n")
    sh(p, "add", "-A")
    sh(p, "commit", "-qm", "base")
    return p


def _comp(mod, repo, **spec):
    c = mod.Comp(str(repo), "fig")
    c.dir.mkdir(parents=True)
    s = {"title": "Fig", "status": "running", "round": 2, "max_rounds": 3, "base": "main",
         "roster": [{"label": "P1", "kind": "claude", "model": "opus"},
                    {"label": "P2", "kind": "claude", "model": "sonnet"},
                    {"label": "P3", "kind": "claude", "model": "haiku", "benched": True}], **spec}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    # Round 1: each built its own figure.
    for label, text in (("P1", "p1 figure\n"), ("P2", "p2 figure\n"), ("P3", "p3 figure\n")):
        wt = c.ensure_worktree(label, "main")
        (wt / "figure.js").write_text(text)
        sh(wt, "add", "-A")
        sh(wt, "commit", "-qm", f"{label} round 1")
    c.write_board({"round": 1, "entries": [
        {"label": "P2", "score": 7.3, "dq": False, "summary": "Best so far."},
        {"label": "P1", "score": 6.1, "dq": False, "summary": "Stiff."}], "history": []})
    return c


def active(s):
    return [w for w in s["roster"] if not w.get("benched")]


def test_best_ball_starts_everyone_from_the_leader_and_tags_their_own(mod, repo):
    c = _comp(mod, repo, best_ball=True)
    p1_head = sh(c.worktree("P1"), "rev-parse", "HEAD")
    p2_head = sh(c.worktree("P2"), "rev-parse", "HEAD")
    p3_head = sh(c.worktree("P3"), "rev-parse", "HEAD")
    # A stray change in P1's worktree is kept in its tag, not lost.
    (c.worktree("P1") / "notes.txt").write_text("half done\n")
    s = c.spec()
    rec = mod.best_ball(c, s, 2, active(s))
    assert (rec["source"], rec["manual"], rec["score"], rec["sha"]) == ("P2", False, 7.3, p2_head)
    assert rec["tags"] == {"P1": "compete/fig/p1/r2-own"}
    # P1 now holds P2's code; its own work (the stray file included) is under the tag.
    assert sh(c.worktree("P1"), "rev-parse", "HEAD") == p2_head
    assert (c.worktree("P1") / "figure.js").read_text() == "p2 figure\n"
    tagged = sh(repo, "rev-parse", "compete/fig/p1/r2-own")
    assert sh(repo, "rev-parse", f"{tagged}^") == p1_head
    assert sh(repo, "show", f"{tagged}:notes.txt") == "half done"
    # The leader and the benched competitor are untouched.
    assert sh(c.worktree("P2"), "rev-parse", "HEAD") == p2_head
    assert sh(c.worktree("P3"), "rev-parse", "HEAD") == p3_head
    # One event, one record; a restart reuses the record and resets nothing again.
    ev = [json.loads(l) for l in (c.dir / "events.jsonl").read_text().splitlines()]
    assert [(e["kind"], e["who"], e["text"]) for e in ev] == [("best_ball", "P2", "everyone starts round 2 from P2's entry (7.3)")]
    (c.worktree("P1") / "figure.js").write_text("p1 round 2 work\n")
    sh(c.worktree("P1"), "commit", "-qam", "round 2 work")
    again = mod.best_ball(c, c.spec(), 2, active(s))
    assert again == rec and (c.worktree("P1") / "figure.js").read_text() == "p1 round 2 work\n"
    # The prompt says so.
    note = mod.best_ball_note(rec, "P1")
    assert "starts from P2's entry, which scored 7.3 (the judge's summary: Best so far.)" in note
    assert "compete/fig/p1/r2-own" in note
    assert mod.best_ball_note(rec, "P2").endswith("stay ahead.")


def test_start_from_is_a_one_shot_choice(mod, repo):
    c = _comp(mod, repo, start_from="P1")
    p1_head = sh(c.worktree("P1"), "rev-parse", "HEAD")
    s = c.spec()
    rec = mod.best_ball(c, s, 2, active(s))
    assert (rec["source"], rec["manual"]) == ("P1", True)
    assert sh(c.worktree("P2"), "rev-parse", "HEAD") == p1_head
    assert "start_from" not in yaml.safe_load((c.dir / "competition.yaml").read_text())


def test_without_a_setting_or_once_builds_began_nothing_moves(mod, repo):
    c = _comp(mod, repo)
    s = c.spec()
    assert mod.best_ball(c, s, 2, active(s)) is None
    c2_head = sh(c.worktree("P1"), "rev-parse", "HEAD")
    spec = c.spec()
    spec["best_ball"] = True
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(spec))
    (c.dir / "rounds" / "2" / "P1").mkdir(parents=True)
    (c.dir / "rounds" / "2" / "P1" / "agent.log").write_text("{}\n")      # P1 already building round 2
    assert mod.best_ball(c, c.spec(), 2, active(s)) is None
    assert sh(c.worktree("P1"), "rev-parse", "HEAD") == c2_head
