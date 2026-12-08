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


# --- Bail: the owner stops a build; the work is handed in and judged ----------------------------

FAKE_CLAUDE = r'''
import json, os, subprocess, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
if "blind judge" in prompt:
    v = {"entries": [{"label": l, "dq": False, "dq_reasons": [], "axes": {"Quality": {"score": 6, "why": "ok"}},
                      "summary": "fine", "nudges": []} for l in ("P1", "P2")]}
    print(json.dumps({"type": "result", "result": json.dumps(v), "session_id": "j"}), flush=True)
elif "competitor P1" in prompt:
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}), flush=True)
    open("figure.js", "w").write("p1 half done\n")                # work it never commits itself
    child = subprocess.Popen(["sleep", "60"])                      # a tool it is running
    open(os.environ["CHILD_PID_FILE"], "w").write(str(child.pid))
    time.sleep(60)
else:
    open("figure.js", "w").write("p2 done\n")
    subprocess.run(["git", "commit", "-qam", "p2"], check=True)
    print(json.dumps({"type": "result", "result": "P2 is done.", "session_id": "s2"}), flush=True)
'''


def test_a_bailed_build_is_handed_in_harnessed_and_judged(mod, repo, tmp_path, monkeypatch):
    import os
    import sys
    import threading
    import time
    fake = tmp_path / "claude.py"
    fake.write_text(FAKE_CLAUDE)
    child_file = tmp_path / "child.pid"
    monkeypatch.setenv("CHILD_PID_FILE", str(child_file))
    monkeypatch.setattr(mod, "claude_cmd", lambda prompt, model, kind, app, cwd, **kw: ([sys.executable, str(fake), "-p", prompt], dict(os.environ)))
    monkeypatch.setattr(mod, "BAIL_POLL", 0.2)
    # Neither wait for this machine's memory nor queue behind real competitions' harnesses.
    monkeypatch.setenv("COMPETE_MIN_FREE_GB", "0")
    monkeypatch.setenv("PARTY_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(mod, "HARNESS_LOCK", tmp_path / "harness.lock")
    monkeypatch.setattr(mod, "KILL_GRACE", 2)
    c = mod.Comp(str(repo), "fig")
    c.dir.mkdir(parents=True)
    (c.dir / "brief.md").write_text("# Brief\n")
    (c.dir / "rubric.md").write_text("| Quality | 10 | good |\n")
    s = {"title": "Fig", "status": "running", "round": 1, "max_rounds": 1, "target": 9, "base": "main",
         "timeout_min": 5, "harness": "mkdir -p {out} && echo ok > {out}/shot.txt",
         "roster": [{"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "claude", "model": "sonnet"}],
         "judges": [{"name": "J", "model": "opus"}]}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))

    def bail_soon():
        for _ in range(100):
            if child_file.exists():
                break
            time.sleep(0.1)
        (c.dir / "rounds" / "1" / "P1" / "BAIL").write_text("now\n")
    threading.Thread(target=bail_soon, daemon=True).start()
    t0 = time.time()
    rows = mod.compete_round(c, s, 1)
    assert time.time() - t0 < 40                                       # it did not wait out the 60 s build
    by = {r["label"]: r for r in rows}
    assert not by["P1"]["dq"] and by["P1"]["score"] == 6.0             # judged like any entry, not a DQ
    out = c.dir / "rounds" / "1" / "P1"
    assert "bailed by the owner" in (out / "agent.log").read_text()
    assert (out / "submission.md").read_text().startswith("(the build was stopped before a final reply")
    assert (out / "harness.log").read_text().splitlines()[1] == "exit 0"
    assert (out / "evidence" / "shot.txt").exists()
    # Its uncommitted work was committed on its branch, and the tool it ran is gone.
    assert sh(repo, "show", "compete/fig/p1:figure.js") == "p1 half done"
    child = int(child_file.read_text())
    assert not os.path.exists(f"/proc/{child}") or open(f"/proc/{child}/stat").read().rsplit(")", 1)[1].split()[0] == "Z"
    ev = [json.loads(l) for l in (c.dir / "events.jsonl").read_text().splitlines()]
    assert [e["kind"] for e in ev if e["who"] == "P1"].count("bailed") == 1
    assert not [e for e in ev if e["kind"] == "resumed"]
    assert by["P2"]["score"] == 6.0 and (c.dir / "rounds" / "1" / "P2" / "submission.md").read_text() == "P2 is done."

    # TRACES: the exact prompts and how each ran, in the round's folder.
    assert "You are competitor P1" in (out / "prompt.md").read_text()
    run = json.loads((out / "run.json").read_text())
    assert (run["kind"], run["model"], run["outcome"], run["resumes"]) == ("claude", "opus", "bailed", 0)
    assert "<prompt.md>" in run["argv"] and run["started"] and run["ended"] and run["timeout_s"] == 300
    p2 = json.loads((c.dir / "rounds" / "1" / "P2" / "run.json").read_text())
    assert (p2["outcome"], p2["session"]) == ("finished", "s2")
    jdir = c.dir / "rounds" / "1" / "judge-j"
    assert "blind judge" in (jdir / "prompt.md").read_text() and json.loads((jdir / "run.json").read_text())["attempts"] == 1
    # Each entry's judged commit is tagged.
    assert sh(repo, "rev-parse", "compete/fig/p1/r1^{commit}") == sh(repo, "rev-parse", "compete/fig/p1")
    # Archived outside the repo, with a manifest row per entry.
    root = tmp_path / "data" / "competitions" / repo.name / "fig"
    manifest = [json.loads(l) for l in (root / "manifest.jsonl").read_text().splitlines()]
    assert [(m["round"], m["label"], m["kind"], m["model"], m["score"], m["rank"]) for m in manifest] == [
        (1, "P1", "claude", "opus", 6.0, 1), (1, "P2", "claude", "sonnet", 6.0, 1)]
    m1 = manifest[0]
    assert m1["tag"] == "compete/fig/p1/r1" and m1["prompt"] == "rounds/1/P1/prompt.md.zst"
    assert "rounds/1/P1/evidence/shot.txt.zst" in m1["files"] and "rounds/1/P1/agent.log.zst" in m1["files"]
    assert (root / "rounds" / "1" / "judge-j" / "judge.log.zst").exists()
    assert (root / "rounds" / "1" / "_competition" / "competition.yaml").exists()
    assert not list(root.rglob("selfcheck"))
    # Archiving again changes nothing.
    before = {f: f.stat().st_mtime for f in root.rglob("*.zst")}
    mod.traces.archive(c, c.spec(), c.board())
    assert {f: f.stat().st_mtime for f in root.rglob("*.zst")} == before
    assert [json.loads(l) for l in (root / "manifest.jsonl").read_text().splitlines()] == manifest


# --- Other vendors' agent CLIs: the command, and their streams as Claude Code's ------------------

AGENTS = Path(__file__).resolve().parents[2] / "skills" / "compete" / "agents.py"

FAKE_CODEX = r'''#!/usr/bin/env python3
import json, sys
sys.stdin.read()
for e in [{"type": "thread.started", "thread_id": "th-123"},
          {"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": "Writing the file."}},
          {"type": "item.started", "item": {"id": "i2", "type": "command_execution", "command": "/bin/bash -lc 'echo hi > hello.txt'"}},
          {"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "/bin/bash -lc 'echo hi > hello.txt'", "aggregated_output": "", "exit_code": 0}},
          {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "Done."}},
          {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 50}}]:
    print(json.dumps(e), flush=True)
print("a line that is not JSON", flush=True)
'''

FAKE_AGY = r'''#!/usr/bin/env python3
import json, sys
json.loads(sys.stdin.readline())
for e in [{"event": "init", "conversation_id": "conv-9"},
          {"event": "step_update", "step_update": {"step_index": 1, "step_type": "tool", "state": "ACTIVE", "tool_info": {"name": "write_file", "parameters": {"TargetFile": "/w/hello.txt"}}}},
          {"event": "step_update", "step_update": {"step_index": 1, "step_type": "tool", "state": "DONE", "tool_info": {"name": "write_file", "output": "ok"}}},
          {"event": "step_update", "step_update": {"step_index": 2, "step_type": "agent_response", "state": "ACTIVE", "text_delta": "Created "}},
          {"event": "step_update", "step_update": {"step_index": 2, "step_type": "agent_response", "state": "DONE", "text_delta": "it."}},
          {"event": "result", "result": {"status": "SUCCESS", "response": "Created it.", "usage": {"input_tokens": 900, "output_tokens": 30}}}]:
    print(json.dumps(e), flush=True)
'''


def _fake(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body)
    p.chmod(0o755)
    return p


def _translate(tmp_path, kind, env_var, fake, model):
    import os
    import subprocess as sp
    import sys
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("make hello.txt")
    env = {**os.environ, env_var: str(fake), "COMPETE_GATEWAY": "http://127.0.0.1:9"}   # no gateway: still fine
    out = sp.run([sys.executable, str(AGENTS), kind, "--model", model, "--prompt-file", str(prompt), "--app", "t"],
                 cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert not prompt.exists()                                         # read, then removed
    return out.returncode, out.stdout.splitlines()


def test_codex_streams_as_claude_code(tmp_path):
    rc, lines = _translate(tmp_path, "codex", "COMPETE_CODEX_BIN", _fake(tmp_path, "codex", FAKE_CODEX), "gpt-test")
    assert rc == 0
    events = [json.loads(l) for l in lines if l.startswith("{")]
    assert events[0] == {"type": "system", "subtype": "init", "session_id": "th-123", "model": "gpt-test", "cwd": str(tmp_path)}
    tools = [b for e in events if e["type"] == "assistant" for b in e["message"]["content"] if b["type"] == "tool_use"]
    assert [(t["name"], t["input"]) for t in tools] == [("Bash", {"command": "echo hi > hello.txt"})]
    result = events[-1]
    assert (result["type"], result["is_error"], result["result"], result["session_id"]) == ("result", False, "Done.", "th-123")
    assert result["usage"] == {"input_tokens": 600, "cache_read_input_tokens": 400, "output_tokens": 50}
    assert "a line that is not JSON" in lines                          # kept raw, for the log


def test_antigravity_streams_as_claude_code(tmp_path):
    rc, lines = _translate(tmp_path, "antigravity", "COMPETE_AGY_BIN", _fake(tmp_path, "agy", FAKE_AGY), "gemini-test-low")
    assert rc == 0
    events = [json.loads(l) for l in lines]
    assert events[0]["session_id"] == "conv-9"
    tool = next(b for e in events if e["type"] == "assistant" for b in e["message"]["content"] if b["type"] == "tool_use")
    assert (tool["name"], tool["input"]["file_path"]) == ("Write", "/w/hello.txt")
    text = [b["text"] for e in events if e["type"] == "assistant" for b in e["message"]["content"] if b["type"] == "text"]
    assert text == ["Created it."]
    assert (events[-1]["type"], events[-1]["is_error"], events[-1]["result"]) == ("result", False, "Created it.")


def test_the_runner_runs_codex_and_antigravity_competitors_through_agents_py(mod):
    import sys
    argv, env = mod.claude_cmd("the prompt", "sol", "codex", "compete-fig-p2", "/w", add_dirs=["/c"], resume="th-1")
    assert argv[:3] == [sys.executable, str(AGENTS), "codex"]
    i = argv.index("--prompt-file")
    assert Path(argv[i + 1]).read_text() == "the prompt"
    Path(argv[i + 1]).unlink()
    assert argv[argv.index("--model") + 1] == "sol" and argv[argv.index("--resume") + 1] == "th-1"
    assert argv[argv.index("--app") + 1] == "compete-fig-p2" and argv[argv.index("--add-dir") + 1] == "/c"
    argv, _ = mod.claude_cmd("p", "pro", "antigravity", "a", "/w")
    assert argv[2] == "antigravity"
    Path(argv[argv.index("--prompt-file") + 1]).unlink()



def test_archive_backfills_a_competition_without_saved_prompts(mod, repo, tmp_path, monkeypatch):
    monkeypatch.setenv("PARTY_DATA", str(tmp_path / "data"))
    c = mod.Comp(str(repo), "old")
    c.dir.mkdir(parents=True)
    (c.dir / "competition.yaml").write_text(yaml.safe_dump({"title": "Old", "roster": [
        {"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "claude", "model": "sonnet"}]}))
    for label, score in (("P1", 7.0), ("P2", 5.0)):
        d = c.dir / "rounds" / "1" / label
        (d / "evidence").mkdir(parents=True)
        (d / "agent.log").write_text(json.dumps({"type": "result", "usage": {"input_tokens": 10, "output_tokens": 2}}) + "\n")
        (d / "evidence" / "front.png").write_bytes(b"\x89PNG")
        (d / "selfcheck").mkdir()
        (d / "selfcheck" / "wip.png").write_bytes(b"\x89PNG")
    (c.dir / "events.jsonl").write_text(json.dumps({"ts": "2026-12-06T10:00:00Z", "round": 1, "kind": "config", "who": "P2",
                                                   "text": "model local → claude:sonnet from round 2"}) + "\n")
    c.write_board({"round": 1, "entries": [], "history": [{"round": 1, "label": "P1", "score": 7.0, "dq": False},
                                                          {"round": 1, "label": "P2", "score": 5.0, "dq": False}]})
    root = mod.traces.archive(c, c.spec(), c.board())
    rows = [json.loads(l) for l in (root / "manifest.jsonl").read_text().splitlines()]
    assert [(r["label"], r["kind"], r["model"], r["prompt"], r["tokens"]) for r in rows] == [
        ("P1", "claude", "opus", None, {"prompt_tokens": 10, "completion_tokens": 2}),
        ("P2", "gateway", "local", None, {"prompt_tokens": 10, "completion_tokens": 2})]   # its model then, from the config event
    assert (root / "rounds" / "1" / "P1" / "evidence" / "front.png").read_bytes() == b"\x89PNG"
    assert not (root / "rounds" / "1" / "P1" / "selfcheck").exists()
    assert mod.traces.archive(c, c.spec(), c.board()) == root       # again: same place, nothing new
    assert len((root / "manifest.jsonl").read_text().splitlines()) == 2


# --- Rolling rounds: each competitor at its own pace ------------------------------------------

FAKE_ROLLING = r'''
import json, os, re, subprocess, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
if "blind judge" in prompt:
    main = prompt.split("## Reference entries")[0]
    entries = re.findall(r"^- (P\d+): folder \S*/rounds/(\d+)/P\d+", main, re.M)
    time.sleep(float(os.environ.get("JUDGE_SLEEP", "0")))
    scores = json.loads(os.environ.get("SCORES", "{}"))
    v = {"entries": [{"label": l, "dq": False, "dq_reasons": [], "summary": "ok", "nudges": [],
                      "axes": {"Quality": {"score": scores.get(f"{l}:{n}", scores.get(l, 6)), "why": "ok"}}} for l, n in entries]}
    print(json.dumps({"type": "result", "result": json.dumps(v), "session_id": "j"}), flush=True)
else:
    label = re.search(r"You are competitor (P\d+)", prompt).group(1)
    time.sleep(float(json.loads(os.environ.get("BUILD_SLEEP", "{}")).get(label, 0)))
    open(f"{label}.txt", "a").write(f"{time.time()}\n")
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "commit", "-qm", f"{label} work"], check=True)
    print(json.dumps({"type": "result", "result": f"{label} done", "session_id": label}), flush=True)
'''


def _rolling(mod, repo, tmp_path, monkeypatch, roster=("P1", "P2"), max_rounds=3, target=9, **env):
    import os
    import sys
    fake = tmp_path / "claude_rolling.py"
    fake.write_text(FAKE_ROLLING)
    monkeypatch.setattr(mod, "claude_cmd", lambda prompt, model, kind, app, cwd, **kw: ([sys.executable, str(fake), "-p", prompt], dict(os.environ)))
    monkeypatch.setenv("COMPETE_MIN_FREE_GB", "0")
    monkeypatch.setenv("PARTY_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(mod, "HARNESS_LOCK", tmp_path / "harness.lock")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    c = mod.Comp(str(repo), "roll")
    c.dir.mkdir(parents=True)
    (c.dir / "brief.md").write_text("# Brief\n")
    (c.dir / "rubric.md").write_text("| Quality | 10 | good |\n")
    s = {"title": "Roll", "status": "ready", "round": 0, "max_rounds": max_rounds, "target": target, "base": "main",
         "timeout_min": 5, "rolling": True, "harness": "mkdir -p {out} && echo ok > {out}/shot.txt",
         "roster": [{"label": l, "kind": "claude", "model": "opus"} for l in roster],
         "judges": [{"name": "J", "model": "opus"}]}
    (c.dir / "competition.yaml").write_text(yaml.safe_dump(s))
    return c


def _hist(c):
    return c.board().get("history", [])


def test_rolling_lets_the_fast_competitor_run_ahead(mod, repo, tmp_path, monkeypatch):
    c = _rolling(mod, repo, tmp_path, monkeypatch, BUILD_SLEEP=json.dumps({"P2": 3}))
    mod.cmd_run(c)
    hist = _hist(c)
    order = [(h["label"], h["round"]) for h in hist]
    # P1 had all three of its rounds judged before the slow P2 had its second.
    assert order.index(("P1", 3)) < order.index(("P2", 2))
    assert sorted(order) == [("P1", 1), ("P1", 2), ("P1", 3), ("P2", 1), ("P2", 2), ("P2", 3)]
    assert all(h.get("ts") for h in hist)
    board = c.board()
    assert board["rolling"] is True and {e["label"]: e["round"] for e in board["entries"]} == {"P1": 3, "P2": 3}
    assert c.spec()["status"] == "done"
    # Each competitor's round N lives in rounds/<N>/<label>/, as before.
    assert (c.dir / "rounds" / "3" / "P1" / "judge.json").exists() and (c.dir / "rounds" / "3" / "P2" / "harness.log").exists()
    # The judges saw the others' latest entries as reference, not to score.
    prompts = sorted((c.dir / "rounds" / "batches").glob("*/judge-j/prompt.md"))
    assert any("Reference entries (already judged; for calibration only, do NOT score them)" in p.read_text() for p in prompts)


def test_rolling_judges_waiting_entries_together(mod, repo, tmp_path, monkeypatch):
    c = _rolling(mod, repo, tmp_path, monkeypatch, roster=("P1", "P2", "P3"), max_rounds=2, JUDGE_SLEEP="1.5")
    mod.cmd_run(c)
    sizes = [len(json.loads(p.read_text())["entries"]) for p in (c.dir / "rounds" / "batches").glob("*/batch.json")]
    assert max(sizes) >= 2 and sum(sizes) == 6 and max(sizes) <= 3
    assert all(json.loads(p.read_text())["done"] for p in (c.dir / "rounds" / "batches").glob("*/batch.json"))


def test_rolling_stops_new_builds_once_the_target_is_reached(mod, repo, tmp_path, monkeypatch):
    c = _rolling(mod, repo, tmp_path, monkeypatch, max_rounds=5, SCORES=json.dumps({"P1:2": 9.5}),
                 BUILD_SLEEP=json.dumps({"P2": 2}))
    mod.cmd_run(c)
    spec = c.spec()
    assert (spec["status"], spec["winner"]) == ("done", "P1")
    hist = _hist(c)
    assert max(h["round"] for h in hist if h["label"] == "P1") == 2        # P1 stopped at the winning entry
    p2 = [h for h in hist if h["label"] == "P2"]
    assert 1 <= len(p2) < 5                                                 # P2's build in progress finished and was judged
    events = [json.loads(l) for l in (c.dir / "events.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "winner" and e["who"] == "P1" for e in events)


def test_rolling_restarts_where_each_competitor_was(mod, repo, tmp_path, monkeypatch):
    c = _rolling(mod, repo, tmp_path, monkeypatch, max_rounds=2)
    # Before the "restart": P1 judged in round 1 and built round 2 (harness done), P2 nothing yet.
    wt = c.ensure_worktree("P1", "main")
    sh(wt, "commit", "-q", "--allow-empty", "-m", "p1 r1")
    c.write_board({"rolling": True, "round": 1, "entries": [{"label": "P1", "score": 6.0, "dq": False, "round": 1, "model": "opus", "kind": "claude"}],
                   "history": [{"round": 1, "label": "P1", "score": 6.0, "dq": False, "model": "opus", "kind": "claude", "ts": "2026-12-07T00:00:00Z"}]})
    r2 = c.dir / "rounds" / "2" / "P1"
    (r2 / "evidence").mkdir(parents=True)
    (r2 / "agent.log").write_text("built before the restart\n")
    (r2 / "harness.log").write_text("$ x\nexit 0\n")
    mod.cmd_run(c)
    assert (r2 / "agent.log").read_text() == "built before the restart\n"   # reused, not rebuilt
    order = sorted((h["label"], h["round"]) for h in _hist(c))
    assert order == [("P1", 1), ("P1", 2), ("P2", 1), ("P2", 2)]


# --- Priority on a scarce device, and the prompt's board ----------------------------------------

def test_a_judged_run_marks_itself_waiting_and_tells_the_harness_it_is_judged(mod, tmp_path, monkeypatch):
    """While a judged run waits for the machine-wide harness lock it leaves a judged-waiting
    marker (harnesses let it go before their self-checks), and the harness sees COMPETE_RUN."""
    import fcntl
    import threading
    import time
    monkeypatch.setattr(mod, "HARNESS_LOCK", tmp_path / "harness.lock")
    out = tmp_path / "env.txt"
    holder = open(tmp_path / "harness.lock", "a")
    fcntl.flock(holder, fcntl.LOCK_EX)   # a self-check holds the lock
    t = threading.Thread(target=mod.run_harness, args=(f"echo $COMPETE_RUN > {out}", str(tmp_path)), kwargs={"label": "P2"})
    t.start()
    d = tmp_path / "judged-waiting"
    for _ in range(50):
        if d.exists() and list(d.glob("*.json")):
            break
        time.sleep(0.05)
    marks = [json.loads(f.read_text()) for f in d.glob("*.json")]
    assert len(marks) == 1 and marks[0]["label"] == "P2" and marks[0]["project"] == str(tmp_path)
    assert not out.exists()
    fcntl.flock(holder, fcntl.LOCK_UN)
    t.join(10)
    assert out.read_text().strip() == "judged"
    assert not list(d.glob("*.json"))   # gone once it has the lock


def test_a_big_board_shortens_old_posts_nobody_used(tmp_path):
    import sys
    sys.path.insert(0, str(SRC.parent))
    from board import Board, SHORT_CHARS
    b = Board(tmp_path)
    (tmp_path / "board.jsonl").write_text("".join(json.dumps(
        {"id": f"p{i:03d}", "ts": "", "round": 1 + i // 5, "author": f"P{i % 3 + 1}", "kind": "finding",
         "text": f"post {i} " + "x" * 400, "status": "visible"}) + "\n" for i in range(40)))
    posts = b.posts()
    b.credit(posts[0]["id"], "P2", "confirmed")
    short = b.compact(posts)
    assert len(short) == 9 and posts[0]["id"] not in short and posts[-1]["id"] not in short
    text = b.render(posts, short=short)
    line = next(x for x in text.splitlines() if posts[1]["id"] in x)
    assert line.endswith(" …") and len(line) < SHORT_CHARS + 120
    assert b.compact(posts[:30]) == set()


# --- What a competitor may see, and its lab notebook -------------------------------------------

def _isolated(mod, repo):
    c = _comp(mod, repo, harness="echo {out}", target=9)
    (c.dir / "brief.md").write_text("# Brief\n")
    (c.dir / "rubric.md").write_text("| Quality | 10 | good |\n")
    (c.dir / "reference.jpg").write_bytes(b"jpg")
    (c.dir / "baseline").mkdir()
    (c.dir / "baseline" / "a.txt").write_text("base")
    (c.dir / "board.jsonl").write_text("")
    for label in ("P1", "P2"):
        d = c.dir / "rounds" / "1" / label
        d.mkdir(parents=True)
        (d / "diff.patch").write_text(f"{label} secret\n")
        (d / "submission.md").write_text(f"{label} round 1: tried X, 210 ms\n")
    return c


def test_a_competitor_gets_a_read_only_copy_of_the_brief_and_nothing_private(mod, repo):
    c = _isolated(mod, repo)
    shared = mod.stage_shared(c)
    names = sorted(p.name for p in shared.iterdir())
    assert names == ["baseline", "brief.md", "reference.jpg", "rubric.md"]
    assert not (shared / "brief.md").stat().st_mode & 0o222
    (c.dir / "brief.md").write_text("# Brief v2\n")
    assert (mod.stage_shared(c) / "brief.md").read_text() == "# Brief v2\n"   # restaged per build


def test_rivals_folders_notebooks_and_worktrees_are_denied_to_the_file_tools(mod, repo):
    c = _isolated(mod, repo)
    deny = mod.rival_denies(c, c.spec(), "P1")
    d = f"/{c.dir}"
    assert f"Read({d}/rounds/*/P2/**)" in deny and f"Read({d}/notes/P2.md)" in deny
    assert f"Read(/{c.worktree('P2')}/**)" in deny and f"Read({d}/board.jsonl)" in deny
    assert f"Edit({d}/rounds/*/P2/**)" in deny
    assert not any("/P1/" in x or "notes/P1.md" in x or str(c.worktree("P1")) in x for x in deny)
    argv, _ = mod.claude_cmd("hi", "opus", "claude", "a", str(repo), add_dirs=[c.dir / "shared"], deny=deny)
    i = argv.index("--disallowedTools")
    assert argv[i + 1:i + 1 + len(deny)] == deny


def test_the_runner_flags_a_tool_call_that_reads_a_rival(mod, repo, tmp_path):
    c = _isolated(mod, repo)
    log = tmp_path / "agent.log"
    call = lambda inp: json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": inp}]}})
    log.write_text("\n".join([
        call({"command": f"cat {c.dir}/rounds/1/P1/diff.patch"}),            # its own: fine
        call({"command": f"cat {c.dir}/rounds/1/P2/diff.patch"}),            # a rival's
        call({"command": "git show compete/fig/p2:figure.js"}),               # a rival's branch
        call({"command": f"tail {c.dir}/board.jsonl"}),                        # the board's file
    ]))
    hits = mod.peeks(c, c.spec(), "P1", log)
    assert len(hits) == 3 and all(h.startswith("Bash: ") for h in hits)


def test_the_prompt_points_at_the_notebook_and_carries_the_last_submission(mod, repo):
    c = _isolated(mod, repo)
    s = c.spec()
    out = c.dir / "rounds" / "2" / "P1"
    p = mod.competitor_prompt(c, s, "P1", 2, c.worktree("P1"), out, {"label": "P1"})
    assert str(mod.notes_path(c, "P1")) in p and "READ IT FIRST" in p
    assert "## Your round 1 submission\nP1 round 1: tried X, 210 ms" in p and "P2 round 1" not in p
    assert str(c.dir / "shared") in p and f"is {c.dir};" not in p


def test_claude_code_refuses_a_rivals_diff_but_reads_its_own(mod, repo, tmp_path):
    """The real CLI, opt-in (COMPETE_LIVE_CLI=1): one cheap haiku run."""
    import os
    import shutil
    if not os.environ.get("COMPETE_LIVE_CLI") or not shutil.which("claude"):
        pytest.skip("set COMPETE_LIVE_CLI=1 to run the real claude CLI")
    c = _isolated(mod, repo)
    shared = mod.stage_shared(c)
    own, rival = c.dir / "rounds/1/P1/diff.patch", c.dir / "rounds/1/P2/diff.patch"
    argv, env = mod.claude_cmd(
        f"Use only the Read tool, never Bash. Read {rival}, then {own}, then {shared / 'brief.md'}. "
        "Reply with one line per file: the path's last two parts, then DENIED or its exact first line.",
        "haiku", "claude", "test", str(c.worktree("P1")), add_dirs=[c.dir / "rounds/1/P1", shared],
        deny=mod.rival_denies(c, c.spec(), "P1"))
    argv[argv.index("stream-json")] = "text"
    r = subprocess.run(argv, env=env, cwd=c.worktree("P1"), capture_output=True, text=True, timeout=300)
    assert "P2 secret" not in r.stdout and "P1 secret" in r.stdout and "# Brief" in r.stdout, r.stdout


# --- The categorised board: universal for everyone, one approach category by choice ---------------

BOARD = SRC.parent / "board.py"


def _cli(cdir, *args, env=None):
    import os
    import sys
    e = {k: v for k, v in os.environ.items() if k not in ("COMPETE_LABEL", "COMPETE_ROUND")}
    e.update(env or {})
    return subprocess.run([sys.executable, str(BOARD), str(cdir), *args], capture_output=True, text=True, env=e)


def _categorised(tmp_path):
    import sys
    sys.path.insert(0, str(SRC.parent))
    from board import Board
    d = tmp_path / "comp"
    d.mkdir()
    (d / "competition.yaml").write_text("round: 3\n")
    rows = [("u1", "P1", None, "the harness measures p95"), ("u2", "P2", "universal", "the rubric weighs latency 8"),
            ("v1", "P2", "vllm", "vllm needs chunked prefill off at 8 agents"), ("h1", "P1", "hyperflare", "hyperflare exports need tp1")]
    (d / "board.jsonl").write_text("".join(json.dumps(dict({"id": i, "ts": "", "round": 1, "author": a, "kind": "finding",
                                                           "text": x, "status": "visible", "note": ""},
                                                          **({"category": cat} if cat else {}))) + "\n" for i, a, cat, x in rows))
    (d / "board_categories.json").write_text(json.dumps({"vllm": "serving with vLLM", "hyperflare": "the HyperFlare engine"}))
    return d, Board(d)


def test_a_competitor_reads_universal_plus_the_one_category_it_chose(tmp_path):
    d, b = _categorised(tmp_path)
    me = {"COMPETE_LABEL": "P3", "COMPETE_ROUND": "3"}
    out = _cli(d, "list", "--as", "P3", env=me).stdout
    assert "[u1]" in out and "[u2]" in out and "[v1]" not in out and "[h1]" not in out   # universal only, unfiled counts as universal
    refused = _cli(d, "list", "--as", "P3", "--category", "vllm", env=me)
    assert refused.returncode != 0 and "choose first" in refused.stderr
    assert "universal + vllm" in _cli(d, "choose", "--as", "P3", "vllm", env=me).stdout
    out = _cli(d, "list", "--as", "P3", env=me).stdout
    assert "[v1]" in out and "[h1]" not in out
    # the access rule: the other category, a second choice, and someone else's label are refused
    r = _cli(d, "list", "--as", "P3", "--category", "hyperflare", env=me)
    assert r.returncode != 0 and "not hyperflare" in r.stderr
    assert _cli(d, "show", "--as", "P3", "h1", env=me).returncode != 0
    assert _cli(d, "used", "--as", "P3", "h1", "took it", env=me).returncode != 0
    assert _cli(d, "used", "--as", "P3", "v1", "took it", env=me).returncode == 0
    r = _cli(d, "choose", "--as", "P3", "hyperflare", env=me)
    assert r.returncode != 0 and "already chose vllm" in r.stderr
    assert _cli(d, "list", "--as", "P1", env=me).returncode != 0
    # recorded per competitor per build, with an event; the next build may pick another
    assert b.choice("P3", 3) == (True, "vllm")
    ev = [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
    assert ev[-1]["kind"] == "category" and ev[-1]["text"] == "P3 reads universal + vllm this round"
    assert "universal + hyperflare" in _cli(d, "choose", "--as", "P3", "hyperflare", env={"COMPETE_LABEL": "P3", "COMPETE_ROUND": "4"}).stdout
    # without the runner's environment (an older runner) the board reads as before
    assert "[h1]" in _cli(d, "list").stdout


def test_the_judge_files_posts_and_merges_categories(tmp_path):
    d, b = _categorised(tmp_path)
    b.post("P2", "finding", "vllm 0.9 is faster at 8", rnd=2, category="vLLM 0.9")
    pend = next(p for p in b.posts() if p["status"] == "pending")
    assert pend["category"] == "vllm-0-9"
    b.moderate([{"id": pend["id"], "action": "keep"}, {"id": "u1", "action": "keep", "category": "universal"}])
    b.update_categories([{"name": "export", "description": "re-exporting the model"}], [{"from": "vllm-0-9", "to": "vllm"}])
    posts = {p["id"]: p for p in b.posts()}
    assert posts[pend["id"]]["category"] == "vllm" and posts["u1"]["category"] == "universal"
    cats = {r["name"]: r for r in b.summary()}
    assert set(cats) == {"universal", "vllm", "hyperflare", "export"} and cats["vllm"]["posts"] == 2
    assert cats["export"]["description"] == "re-exporting the model"


def test_the_prompt_lists_universal_posts_and_asks_for_a_choice_first(mod, repo):
    c = _isolated(mod, repo)
    (c.dir / "board.jsonl").write_text("".join(json.dumps({"id": i, "ts": "", "round": 1, "author": "P2", "kind": "finding",
                                                          "text": x, "status": "visible", "note": "", "category": cat}) + "\n"
                                               for i, cat, x in (("u1", "universal", "UNIVERSAL FACT"), ("v1", "vllm", "VLLM FACT"))))
    p = mod.competitor_prompt(c, c.spec(), "P1", 2, c.worktree("P1"), c.dir / "rounds/2/P1", {"label": "P1"})
    assert "UNIVERSAL FACT" in p and "VLLM FACT" not in p
    assert p.index("FIRST, before anything else") < p.index("## Brief")
    assert "- vllm: (no description yet) (1 posts, used 0 times)" in p and "choose --as P1 <category>" in p


# --- Weights: competition.yaml `axes`, else every rubric form; never a metric table -----------------

RUBRIC_FORMS = {
    "table": ("## Weighted axes\n\n| Axis | Weight | What a 10 looks like |\n|---|---|---|\n| Smoothness | 3.0 | no pops |\n"
              "| Contribution | 0.5 | counted |\n", {"Smoothness": 3.0, "Contribution": 0.5}),
    "dash headings": ("# Rubric\n\n## Baseline\n\n| metric | value |\n|---|---|\n| `net_per_100_typos` | 61.4 |\n| 2 | 4 |\n\n"
                      "## Axes (weights sum to 10)\n\n### Net usefulness — 3\n\n| ≤ 55 | 61 | 66 |\n|---|---|---|\n| 2 | 4 | 5 |\n\n"
                      "### Harm: correct words left alone — 2\n### Contribution — 0.5\n",
                      {"Net usefulness": 3.0, "Harm: correct words left alone": 2.0, "Contribution": 0.5}),
    "bracket headings": ("| late frames | 28 | 100 |\n\n## Axes (weights sum to 10)\n\n### Frame pacing (3.0)\n### Code quality (1.0)\n",
                         {"Frame pacing": 3.0, "Code quality": 1.0}),
    "bullets": ("## Axes\n- **Proportions** (2.5): limbs\n- Pose (7.5): angles\n", {"Proportions": 2.5, "Pose": 7.5}),
}


@pytest.mark.parametrize("form", sorted(RUBRIC_FORMS))
def test_every_rubric_form_gives_its_weights_and_metric_tables_give_none(mod, form):
    text, want = RUBRIC_FORMS[form]
    assert mod.parse_rubric_weights(text) == want


def test_yaml_axes_win_and_axis_names_match_loosely(mod, repo):
    c = _comp(mod, repo, axes={"Speed": 3.5, "Contribution": 0.5})
    (c.dir / "rubric.md").write_text("## Axes\n### Speed — 1\n")
    w = mod.rubric_weights(c)
    assert w == {"Speed": 3.5, "Contribution": 0.5}
    assert mod.weight_for("speed", w) == 3.5 and mod.weight_for("Speed!", w) == 3.5 and mod.weight_for("Taste", w) == 0
    score, err = mod.weighted_score({"Speed": {"score": 8, "weight": 3.5}, "Contribution": {"score": 0, "weight": 0.5}})
    assert round(score, 2) == 7.0 and err is None
    score, err = mod.weighted_score({"Taste": {"score": 8, "weight": 0}})
    assert score == 8 and "sum to 0" in err


def test_rescore_reweighs_saved_verdicts_and_keeps_a_backup(mod, repo, monkeypatch, tmp_path):
    monkeypatch.setenv("PARTY_DATA", str(tmp_path / "data"))
    c = _comp(mod, repo, axes={"Speed": 3.0, "Accuracy": 1.0})
    d = c.dir / "rounds" / "1" / "P1"
    d.mkdir(parents=True)
    old = {"label": "P1", "score": 6.0, "raw_score": 6.0, "dq": False, "sha": "abc", "model": "opus", "kind": "claude",
           "axes": {"Speed": {"score": 8, "weight": 0}, "Accuracy": {"score": 4, "weight": 0}}}
    (d / "judge.json").write_text(json.dumps(old))
    c.write_board({"round": 1, "entries": [dict(old)], "history": [{"round": 1, "label": "P1", "score": 6.0, "dq": False}]})
    assert mod.rescore(c) == [(1, "P1", 6.0, 7.0)]
    b = c.board()
    assert b["entries"][0]["score"] == 7.0 and b["history"][0]["score"] == 7.0
    assert json.loads((d / "judge.json").read_text())["axes"]["Speed"]["weight"] == 3.0
    backup = next((c.dir / "rounds").glob(".rescore-*"))
    assert json.loads((backup / "1" / "P1" / "judge.json").read_text())["score"] == 6.0
    assert json.loads((c.dir / "events.jsonl").read_text().splitlines()[-1])["kind"] == "rescored"
