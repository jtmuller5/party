"""The compete runner's queue fixes (reuse of identical entries, the self-check command and its cap,
self-checks stopped with their build) and the "For You" feed (board_mode: feed)."""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

SRC = Path(__file__).resolve().parents[2] / "skills" / "compete" / "compete.py"


@pytest.fixture
def mod():
    spec = importlib.util.spec_from_file_location("compete_runner_queue_test", SRC)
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
    monkeypatch.delenv("COMPETE_LABEL", raising=False)
    monkeypatch.delenv("COMPETE_ROUND", raising=False)
    p = tmp_path / "proj"
    p.mkdir()
    sh(p, "init", "-q", "-b", "main")
    (p / "entry").mkdir()
    (p / "entry" / "start.sh").write_text("flags=base\n")
    (p / "harness").mkdir()
    (p / "harness" / "measure.sh").write_text("v1\n")
    sh(p, "add", "-A")
    sh(p, "commit", "-qm", "base")
    return p


def make(mod, repo, **spec):
    c = mod.Comp(str(repo), "q")
    c.dir.mkdir(parents=True)
    (c.dir / "brief.md").write_text("# Brief\n")
    (c.dir / "rubric.md").write_text("| Quality | 10 | good |\n")
    s = {"title": "Q", "status": "running", "round": 1, "max_rounds": 3, "target": 9, "base": "main", "timeout_min": 5,
         "harness": "mkdir -p {out} && echo measured >> " + str(repo.parent / "runs.txt") + " && echo ok > {out}/metrics.json",
         "measure_paths": ["entry"], "harness_paths": ["harness"],
         "roster": [{"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "claude", "model": "sonnet"},
                    {"label": "P3", "kind": "claude", "model": "haiku"}],
         "judges": [{"name": "J", "model": "opus"}], **spec}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    return c, s


def commit(c, label, text):
    wt = c.ensure_worktree(label, "main")
    (wt / "entry" / "start.sh").write_text(text)
    if sh(wt, "status", "--porcelain"):
        sh(wt, "add", "-A")
        sh(wt, "commit", "-qm", f"{label}")
    return wt


# --- reuse ------------------------------------------------------------------------------------

def test_reuse_key_hit_and_miss(mod, repo):
    c, s = make(mod, repo)
    w1, w2 = commit(c, "P1", "flags=fast\n"), commit(c, "P2", "flags=fast\n")
    (w2 / "notes.txt").write_text("not read by the harness\n")          # outside measure_paths
    k1, k2 = mod.reuse.key(c, s, w1), mod.reuse.key(c, s, w2)
    assert k1 and k1 == k2
    assert mod.reuse.find(c, k1, judged=True) is None                    # nothing measured yet
    out = c.dir / "rounds" / "1" / "P1" / "evidence"
    out.mkdir(parents=True)
    (out / "metrics.json").write_text(json.dumps({"label": "p1", "worktree": str(w1), "score": 7}))
    mod.reuse.record(c, k1, "judged", "P1", 1, out, 0)
    hit = mod.reuse.find(c, k2, judged=True)
    assert hit and hit["label"] == "P1" and hit["round"] == 1
    commit(c, "P2", "flags=faster\n")                                    # any change to what is measured: a miss
    assert mod.reuse.key(c, s, w2) != k1
    (w2 / "entry" / "start.sh").write_text("flags=fast\n")              # uncommitted, as a self-check sees it
    assert mod.reuse.key(c, s, w2) == k1
    (repo / "harness" / "measure.sh").write_text("v2\n")                # a changed harness never reuses
    assert mod.reuse.key(c, s, w1) != k1
    # A self-check's measurement serves self-checks only, a failed one nothing.
    mod.reuse.record(c, "k-self", "selfcheck", "P1", 1, out, 0)
    mod.reuse.record(c, "k-fail", "judged", "P1", 1, out, 1)
    assert mod.reuse.find(c, "k-self", judged=True) is None and mod.reuse.find(c, "k-self", judged=False)
    assert mod.reuse.find(c, "k-fail", judged=False) is None


def test_reused_evidence_names_the_new_entry_only(mod, repo):
    c, s = make(mod, repo)
    w1, w2 = commit(c, "P1", "x\n"), commit(c, "P2", "x\n")
    src = c.dir / "rounds" / "1" / "P1" / "evidence"
    src.mkdir(parents=True)
    (src / "metrics.json").write_text(json.dumps({"label": "p1", "worktree": str(w1), "tok_s": 55.0}))
    (src / "summary.md").write_text(f"# p1: measured\n- branch {c.branch('P1')}\n")
    dst = c.dir / "rounds" / "2" / "P2" / "evidence"
    mod.reuse.copy_evidence(c, src, dst, "P1", "P2")
    m = json.loads((dst / "metrics.json").read_text())
    assert m == {"label": "p2", "worktree": str(w2), "tok_s": 55.0}
    t = (dst / "summary.md").read_text()
    assert t.startswith("# p2: measured") and c.branch("P2") in t and "p1" not in t.lower().replace("compete/q/p2", "")
    assert "measured earlier" in (dst / "REUSED.md").read_text() and "P1" not in (dst / "REUSED.md").read_text()


FAKE_SAME = r'''
import json, os, re, subprocess, sys
prompt = sys.argv[sys.argv.index("-p") + 1]
if "blind judge" in prompt:
    labels = sorted(set(re.findall(r"^- (P\d+): folder", prompt, re.M)))
    v = {"entries": [{"label": l, "dq": False, "dq_reasons": [], "axes": {"Quality": {"score": 6, "why": "ok"}},
                      "summary": "fine", "nudges": []} for l in labels]}
    print(json.dumps({"type": "result", "result": json.dumps(v), "session_id": "j"}), flush=True)
else:
    open("entry/start.sh", "w").write("flags=identical\n")
    subprocess.run(["git", "commit", "-qam", "same"], check=True)
    print(json.dumps({"type": "result", "result": "done", "session_id": "s"}), flush=True)
'''


def test_an_identical_judged_entry_is_reused_not_measured(mod, repo, tmp_path, monkeypatch):
    fake = tmp_path / "claude_same.py"
    fake.write_text(FAKE_SAME)
    monkeypatch.setattr(mod, "claude_cmd", lambda prompt, model, kind, app, cwd, **kw: ([sys.executable, str(fake), "-p", prompt], dict(os.environ)))
    monkeypatch.setenv("COMPETE_MIN_FREE_GB", "0")
    monkeypatch.setattr(mod, "HARNESS_LOCK", tmp_path / "harness.lock")
    c, s = make(mod, repo)
    e1 = mod.build_entry(c, s, 1, 0, s["roster"][0], None, 120)
    e2 = mod.build_entry(c, s, 1, 1, s["roster"][1], None, 120)
    assert (repo.parent / "runs.txt").read_text().count("measured") == 1        # the harness ran once
    assert e1["harness_ok"] and e2["harness_ok"] and e2["reused"] == "P1"
    log = (c.dir / "rounds" / "1" / "P2" / "harness.log").read_text()
    assert log.splitlines()[1] == "exit 0" and "measured earlier" in log and "P1" not in log
    assert (c.dir / "rounds" / "1" / "P2" / "evidence" / "metrics.json").exists()
    ev = [json.loads(l) for l in (c.dir / "events.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "reused" and e["who"] == "P2" and "P1 round 1" in e["text"] for e in ev)
    rows = mod.score_entries(c, s, [e1, e2], [{"entries": [
        {"label": l, "dq": False, "axes": {"Quality": {"score": 6, "why": "ok"}}, "summary": "", "nudges": []}
        for l in ("P1", "P2")], "_judge": "J"}], 1, c.board())
    assert [r["score"] for r in rows] == [6.0, 6.0]                             # still judged, like any entry
    # With reuse off, it measures again.
    s2 = dict(s, reuse=False)
    mod.build_entry(c, s2, 1, 2, s["roster"][2], None, 120)
    assert (repo.parent / "runs.txt").read_text().count("measured") == 2


# --- the self-check command ---------------------------------------------------------------------

def selfcheck(mod, c, label="P1", rnd="1", monkeypatch=None):
    monkeypatch.setenv("COMPETE_LABEL", label)
    monkeypatch.setenv("COMPETE_ROUND", rnd)
    return mod.reuse.selfcheck(mod, c, deliver_inbox=lambda l, r: mod.inbox_text(c, l, r))


def test_one_selfcheck_per_build_and_reuse_is_free(mod, repo, monkeypatch, capsys):
    c, s = make(mod, repo, selfchecks_per_build=1)
    (c.dir / "rounds" / "1" / "P1").mkdir(parents=True)
    commit(c, "P1", "try-1\n")
    assert selfcheck(mod, c, monkeypatch=monkeypatch) == 0
    assert (c.dir / "rounds" / "1" / "P1" / "selfcheck" / "metrics.json").exists()
    assert selfcheck(mod, c, monkeypatch=monkeypatch) == 0                      # identical: reused, not counted
    assert "nothing was measured again" in capsys.readouterr().out
    assert (repo.parent / "runs.txt").read_text().count("measured") == 1
    commit(c, "P1", "try-2\n")
    assert selfcheck(mod, c, monkeypatch=monkeypatch) == 4                      # a second real one: refused
    assert "Refused: you have used your 1 self-check" in capsys.readouterr().out
    assert (repo.parent / "runs.txt").read_text().count("measured") == 1
    # Unlimited without the setting.
    spec = yaml.safe_load((c.dir / "competition.yaml").read_text())
    spec.pop("selfchecks_per_build")
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(spec))
    assert selfcheck(mod, c, monkeypatch=monkeypatch) == 0
    assert (repo.parent / "runs.txt").read_text().count("measured") == 2


def test_a_selfcheck_after_its_build_ended_does_not_run(mod, repo, monkeypatch):
    c, s = make(mod, repo)
    b = c.dir / "rounds" / "1" / "P1"
    b.mkdir(parents=True)
    (b / "submission.md").write_text("done")
    commit(c, "P1", "late\n")
    assert selfcheck(mod, c, monkeypatch=monkeypatch) == 3
    assert not (repo.parent / "runs.txt").exists()


def test_the_build_end_stops_its_selfchecks(mod, repo, tmp_path):
    c, s = make(mod, repo)
    b = c.dir / "rounds" / "1" / "P1"
    (b / ".selfchecks").mkdir(parents=True)
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    (b / ".selfchecks" / "1.json").write_text(json.dumps({"pid": p.pid, "pgid": p.pid}))
    assert mod.reuse.stop_selfchecks(b, grace=1) == 1
    p.wait(timeout=10)
    assert p.returncode in (-signal.SIGTERM, -signal.SIGKILL) and not list((b / ".selfchecks").glob("*.json"))


def test_raw_harness_runs_are_found(mod, tmp_path):
    log = tmp_path / "agent.log"
    calls = ["cd /p && python3 compete/harness.py /wt /out", "cat compete/harness.py",
             "python3 /x/compete.py selfcheck /p q"]
    log.write_text("\n".join(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": x}}]}}) for x in calls))
    hits = mod.reuse.raw_harness_calls({"harness": "python3 compete/harness.py {worktree} {out}"}, log)
    assert hits == [calls[0]]


def test_the_prompt_gives_the_selfcheck_command_and_the_cap(mod, repo):
    c, s = make(mod, repo, selfchecks_per_build=1)
    wt = commit(c, "P1", "x\n")
    out = c.dir / "rounds" / "1" / "P1"
    out.mkdir(parents=True)
    p = mod.competitor_prompt(c, s, "P1", 1, wt, out)
    assert f"compete.py selfcheck {c.project} q" in p and "You have 1 self-check this build" in p


# --- the feed ----------------------------------------------------------------------------------

class FakeClassifier:
    """Scores by a word in the post: 'urgent' 1.9, 'useful' 1.0, else 0.2."""

    def __init__(self):
        self.calls = 0

    def score(self, context, post):
        self.calls += 1
        sc = 1.9 if "urgent" in post else 1.0 if "useful" in post else 0.2
        return sc, "fake", 1


def board_with_posts(mod, c):
    bd = mod.Board(c.dir)
    ids = {}
    for author, cat, text in (("P2", "universal", "the meter rounds to 0.1"), ("P2", "kernels", "useful: kernel x is slow"),
                              ("P3", "kernels", "urgent: flag y corrupts output"), ("P3", "sampling", "nothing for you here")):
        p = bd.post(author, "finding", text, rnd=1, category=cat)
        ids[text.split(":")[0]] = p["id"]
    bd.moderate([])
    return bd, ids


def test_feed_scoring_thresholds_and_inbox(mod, repo):
    c, s = make(mod, repo, board_mode="feed", rolling=True)
    bd, ids = board_with_posts(mod, c)
    clf = FakeClassifier()
    rows = mod.feed_mod.score_posts(c, s, bd.posts(), ["P1", "P2"], classifier=clf, rnd=1)
    assert {(r["label"], r["post"]) for r in rows} >= {("P1", ids["useful"]), ("P2", ids["urgent"])}
    assert not any(r["label"] == "P2" and r["post"] == ids["useful"] for r in rows)    # never its own post
    n = clf.calls
    mod.feed_mod.score_posts(c, s, bd.posts(), ["P1", "P2"], classifier=clf, rnd=1)
    assert clf.calls == n                                                           # scored once per text
    posts = [p for p in bd.posts() if p["status"] == "visible"]
    uni, mine, sc = mod.feed_mod.feed_for(c, "P1", posts)
    assert [p["text"] for p in uni] == ["the meter rounds to 0.1"]
    assert [p["id"] for p in mine] == [ids["urgent"], ids["useful"]]                # 0.2 dropped, best first
    assert mod.feed_mod.counts(c, ["P1"])["P1"]["urgent"] == 1
    text = mod.inbox_text(c, "P1", 2)
    assert "URGENT" in text and "flag y corrupts output" in text
    assert mod.inbox_text(c, "P1", 2) == ""                                        # delivered once
    # A post the judge rewrites is scored again.
    bd2 = mod.Board(c.dir)
    allp = bd2.posts()
    for p in allp:
        if p["id"] == ids["useful"]:
            p["text"] = "useful: kernel x is slow below 4 rows"
    (c.dir / "board.jsonl").write_text("".join(json.dumps(p) + "\n" for p in allp))
    mod.feed_mod.score_posts(c, s, bd2.posts(), ["P1"], classifier=clf, rnd=2)
    assert clf.calls == n + 1


def test_feed_caps(mod, repo, monkeypatch):
    c, s = make(mod, repo, board_mode="feed")
    bd = mod.Board(c.dir)
    for i in range(20):
        bd.post(f"P{2 + i % 2}", "finding", f"useful {i}", rnd=i // 5, category="kernels")
    bd.moderate([])
    mod.feed_mod.score_posts(c, s, bd.posts(), ["P1"], classifier=FakeClassifier(), rnd=1)
    _, mine, _ = mod.feed_mod.feed_for(c, "P1", bd.posts())
    assert len(mine) == mod.feed_mod.FEED_POSTS
    monkeypatch.setattr(mod.feed_mod, "FEED_CHARS", 20)
    _, mine, _ = mod.feed_mod.feed_for(c, "P1", bd.posts())
    assert len(mine) == 2


def test_prompts_by_board_mode(mod, repo, monkeypatch):
    clf = FakeClassifier()
    monkeypatch.setattr(mod.feed_mod, "Classifier", lambda *a, **k: clf)
    c, s = make(mod, repo, board_mode="feed", rolling=True)
    bd, ids = board_with_posts(mod, c)
    wt = commit(c, "P1", "x\n")
    out = c.dir / "rounds" / "1" / "P1"
    out.mkdir(parents=True)
    p = mod.competitor_prompt(c, s, "P1", 1, wt, out)
    assert "kernel x is slow" in p and "URGENT" in p and "nothing for you here" not in p
    assert "inbox --as P1" in p and "list --as P1 --all" in p and "choose --as" not in p
    s_b = dict(s, board_mode="broadcast")
    p = mod.competitor_prompt(c, s_b, "P1", 1, wt, out)
    assert "nothing for you here" in p and "kernel x is slow" in p and "choose --as" not in p
    s_c = dict(s, board_mode="categories")
    p = mod.competitor_prompt(c, s_c, "P1", 1, wt, out)
    assert "choose --as P1" in p and "kernel x is slow" not in p and "the meter rounds to 0.1" in p


def test_feed_mode_board_cli_pull_and_credit(mod, repo, monkeypatch):
    c, s = make(mod, repo, board_mode="feed", rolling=True)
    bd, ids = board_with_posts(mod, c)
    board_py = SRC.parent / "board.py"
    env = dict(os.environ, COMPETE_LABEL="P1", COMPETE_ROUND="1")
    run = lambda *a: subprocess.run([sys.executable, str(board_py), str(c.dir), *a], env=env, capture_output=True, text=True)
    r = run("list", "--as", "P1", "--all")
    assert "nothing for you here" in r.stdout                                        # pull: any moderated post
    r = run("choose", "--as", "P1", "kernels")
    assert r.returncode and "feed mode" in r.stderr
    assert run("used", "--as", "P1", ids["useful"], "it helped").returncode == 0
    mod.feed_mod.score_posts(c, s, bd.posts(), ["P1"], classifier=FakeClassifier(), rnd=1)
    r = run("feed", "--as", "P1")
    assert "relevance 1.90/2" in r.stdout and "nothing for you here" not in r.stdout.split("Any other")[0]
    r = run("inbox", "--as", "P1")
    assert "flag y corrupts output" in r.stdout and "Nothing urgent" in run("inbox", "--as", "P1").stdout
    # A confirmed use of a non-universal post counts in feed mode (no category was chosen).
    (c.dir / "rounds" / "1" / "P1").mkdir(parents=True, exist_ok=True)
    entry = {"label": "P1", "model": "opus", "kind": "claude", "dir": str(c.dir / "rounds" / "1" / "P1"),
             "branch": c.branch("P1"), "sha": "x", "harness_ok": True, "category_rule": True, "round": 1}
    monkeypatch.setattr(mod.feed_mod, "Classifier", lambda *a, **k: FakeClassifier())
    mod.score_entries(c, s, [entry], [{"entries": [{"label": "P1", "dq": False, "axes": {"Quality": {"score": 5}}}],
                                       "confirmed_uses": [{"post": ids["useful"], "by": "P1"}], "_judge": "J"}], 1, c.board())
    assert any(x["kind"] == "confirmed" and x["post"] == ids["useful"] for x in mod.Board(c.dir).credits())


def test_classifier_decisions_then_gateway(mod):
    clf = mod.feed_mod.Classifier(decisions="http://d", gateway="http://g")
    seen = []

    def fake_post(url, body, headers=None):
        seen.append(url)
        if url == "http://d":
            return {"show": {"choice": "useful", "probabilities": {"irrelevant": 0.1, "useful": 0.6, "urgent": 0.3}}}
        return {"choices": [{"message": {"content": '{"relevance": 1.5}'}}]}
    clf._post = fake_post
    sc, src, _ = clf.score("ctx", "post")
    assert src == "decisions" and abs(sc - 1.2) < 1e-9                                # 0.6 + 2 * 0.3
    clf2 = mod.feed_mod.Classifier(decisions="http://d", gateway="http://g")

    def down(url, body, headers=None):
        if url == "http://d":
            raise OSError("down")
        assert headers == {"X-App": "compete-feed"} and body["chat_template_kwargs"] == {"enable_thinking": False}
        return {"choices": [{"message": {"content": '{"relevance": 1.5}'}}]}
    clf2._post = down
    assert clf2.score("ctx", "post")[:2] == (1.5, "gateway")
    clf2._post = lambda *a, **k: (_ for _ in ()).throw(OSError("all down"))
    clf2._down.clear()
    assert clf2.score("ctx", "post") == (None, None, 0)


def test_a_prompt_over_the_argument_limit_goes_through_stdin(mod, tmp_path):
    fake = tmp_path / "claude"
    fake.write_text("#!" + sys.executable + "\nimport json, sys\nassert '-p' in sys.argv and len(sys.argv) == 4, sys.argv\n"
                    "print(json.dumps({'type': 'result', 'result': str(len(sys.stdin.read())), 'session_id': 's'}))\n")
    fake.chmod(0o755)
    prompt = "x" * 200_000                                   # over Linux's 128 KiB per-argument limit
    res, session, error, *_ = mod.run_agent([str(fake), "-p", prompt, "--output-format", "stream-json"], dict(os.environ),
                                             tmp_path, tmp_path / "agent.log", 30)
    assert (res, session, error) == ("200000", "s", False)
    argv, f = mod.prompt_to_stdin(["python3", "-p", "x"])
    assert argv == ["python3", "-p", "x"] and f is None     # other commands are left alone


def test_after_a_restart_a_handed_in_entry_is_measured_not_rebuilt(mod, repo, tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "claude_cmd", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no agent may run")))
    monkeypatch.setenv("COMPETE_MIN_FREE_GB", "0")
    monkeypatch.setattr(mod, "HARNESS_LOCK", tmp_path / "harness.lock")
    c, s = make(mod, repo)
    commit(c, "P1", "handed in\n")
    out = c.dir / "rounds" / "4" / "P1"
    out.mkdir(parents=True)
    (out / "submission.md").write_text("done")
    (out / "diff.patch").write_text("+handed in\n")
    e = mod.build_entry(c, s, 4, 0, s["roster"][0], None, 120)
    assert e["harness_ok"] and (out / "harness.log").read_text().splitlines()[1] == "exit 0"
    assert (out / "submission.md").read_text() == "done"


def test_a_restart_waits_for_an_agent_still_in_the_worktree(mod, repo, tmp_path, monkeypatch):
    c, s = make(mod, repo)
    wt = commit(c, "P1", "x\n")
    poller = subprocess.Popen(["sleep", "30"], cwd=wt)                    # a script an agent left: not counted
    agent = tmp_path / "claude"
    agent.write_text("#!/bin/sh\nsleep 2\n")
    agent.chmod(0o755)
    p = subprocess.Popen([str(agent)], cwd=wt)
    time.sleep(0.2)
    assert p.pid in mod.leftover_runs(wt) and poller.pid not in mod.leftover_runs(wt)
    t = time.time()
    mod.wait_for_leftovers(c, 1, "P1", wt, 30, poll=0.2)
    assert p.poll() is not None and time.time() - t < 10
    ev = [json.loads(l) for l in (c.dir / "events.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "waiting" and str(p.pid) in e["text"] for e in ev)
    poller.kill()
