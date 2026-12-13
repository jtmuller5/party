"""Competitions (competitions.py): a project's Kaggle-style boards, read from the folders
another process writes under `.party/competitions/<slug>/`. Party reads what is there,
forgives what is half-written, and serves evidence images from inside the folder only."""
import json
import os
import shutil

import pytest
from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE = Path(__file__).with_name("fixtures") / "competitions" / "sample"


def _comps(env) -> Path:
    d = env.project_dir / ".party" / "competitions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _with_sample(env, slug="sample") -> Path:
    dest = _comps(env) / slug
    shutil.copytree(SAMPLE, dest)
    return dest


def test_a_project_without_competitions_lists_none(client, project):
    assert client.get(f"/projects/{project['id']}/competitions").json() == []


def test_unknown_project_is_404(client):
    assert client.get("/projects/nope/competitions").status_code == 404
    assert client.get("/projects/nope/competitions/sample").status_code == 404


def test_the_list_has_each_competitions_card(client, project, env):
    _with_sample(env)
    [c] = client.get(f"/projects/{project['id']}/competitions").json()
    assert c["slug"] == "sample" and c["title"] == "Most accurate stick figure"
    assert c["goal"].startswith("Draw a stick figure")
    assert (c["status"], c["round"], c["max_rounds"], c["target"]) == ("running", 2, 3, 9.0)
    # The best score wins the card, whatever order the file kept.
    assert c["top"] == {"label": "P1", "model": "opus", "score": 8.6, "dq": False}
    assert c["entries"] == 3 and c["updated"] == "2026-12-06T18:00:00Z" and c["winner"] is None


def test_one_competition_in_full_is_ranked_with_deltas(client, project, env):
    _with_sample(env)
    c = client.get(f"/projects/{project['id']}/competitions/sample").json()
    assert c["spec"]["roster"][0] == {"label": "P1", "kind": "claude", "model": "opus"}
    assert c["spec"]["started"] == "2026-12-06 16:00:00+00:00"  # yaml's time, as a string
    assert c["brief"].startswith("# The brief") and "Proportions" in c["rubric"]
    rows = c["leaderboard"]["entries"]
    assert [(e["rank"], e["label"]) for e in rows] == [(1, "P1"), (2, "P2"), (3, "P3")]
    assert [e["delta"] for e in rows] == [0.7, -0.3, -6.0]  # the DQ counts as 0
    assert rows[0]["axes"]["Proportions"]["why"] == "Matches the reference."
    # The half-written line in events.jsonl is passed over.
    assert [e["kind"] for e in c["events"]] == ["start", "judged", "round", "judged"]


def test_a_competition_in_setup_has_only_its_yaml(client, project, env):
    d = _comps(env) / "fresh"
    d.mkdir()
    (d / "competition.yaml").write_text("title: Fresh\nstatus: setup\nround: 0\nmax_rounds: 3\n")
    [c] = client.get(f"/projects/{project['id']}/competitions").json()
    assert (c["title"], c["status"], c["round"], c["top"]) == ("Fresh", "setup", 0, None)
    full = client.get(f"/projects/{project['id']}/competitions/fresh").json()
    assert full["leaderboard"] is None and full["events"] == [] and full["brief"] == ""


def test_half_written_files_read_as_absent(client, project, env):
    d = _comps(env) / "broken"
    d.mkdir()
    (d / "competition.yaml").write_text("title: [unclosed\n  status: ru")
    (d / "leaderboard.json").write_text('{"round": 1, "entries": [{"label": "P1"')
    [c] = client.get(f"/projects/{project['id']}/competitions").json()
    assert (c["title"], c["status"], c["top"]) == ("broken", "setup", None)
    full = client.get(f"/projects/{project['id']}/competitions/broken").json()
    assert full["leaderboard"] is None and full["spec"] == {}
    # A yaml that is not a mapping, and an unknown status.
    (d / "competition.yaml").write_text("- just\n- a list\n")
    assert client.get(f"/projects/{project['id']}/competitions/broken").json()["status"] == "setup"
    (d / "competition.yaml").write_text("status: exploded\n")
    assert client.get(f"/projects/{project['id']}/competitions/broken").json()["status"] == "setup"


def test_only_the_last_hundred_events(client, project, env):
    d = _comps(env) / "chatty"
    d.mkdir()
    (d / "events.jsonl").write_text("".join(json.dumps({"round": 1, "kind": "note", "text": str(i)}) + "\n" for i in range(250)))
    ev = client.get(f"/projects/{project['id']}/competitions/chatty").json()["events"]
    assert len(ev) == 100 and ev[0]["text"] == "150" and ev[-1]["text"] == "249"


def test_unknown_or_odd_slugs_are_404(client, project, env):
    _with_sample(env)
    pid = project["id"]
    assert client.get(f"/projects/{pid}/competitions/missing").status_code == 404
    # A bare ".." is collapsed by the client before it is sent; encoded, it reaches the route.
    assert client.get(f"/projects/{pid}/competitions/%2E%2E").status_code == 404
    assert client.get(f"/projects/{pid}/competitions/a..b").status_code == 404
    assert client.get(f"/projects/{pid}/competitions/%2E%2E%2Fsecrets").status_code == 404


def test_evidence_is_served_as_an_image(client, project, env):
    _with_sample(env)
    pid = project["id"]
    c = client.get(f"/projects/{pid}/competitions/sample").json()
    path = c["leaderboard"]["entries"][0]["evidence"][0]
    r = client.get(f"/projects/{pid}/competitions/sample/evidence", params={"path": path})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")


def test_evidence_never_leaves_the_competitions_folder(client, project, env):
    d = _with_sample(env)
    pid = project["id"]
    (env.project_dir / "secret.png").write_bytes(b"\x89PNG not yours")
    (d / "rounds" / "2" / "P1" / "evidence" / "notes.txt").write_text("text, not an image")
    (d / "rounds" / "2" / "P1" / "evidence" / "link.png").symlink_to(env.project_dir / "secret.png")
    url = f"/projects/{pid}/competitions/sample/evidence"
    for bad in ["../../../secret.png", "/etc/passwd", str(env.project_dir / "secret.png"),
                "rounds/../../../../secret.png", "rounds/2/P1/evidence/link.png",
                "competition.yaml", "rounds/2/P1/evidence/notes.txt", "", "rounds/2/P1/evidence/nope.png",
                "~/secret.png", "rounds/2/P1/evidence/front.png\x00.txt"]:
        assert client.get(url, params={"path": bad}).status_code == 404, bad


def test_competitions_need_the_token(env, project):
    bare = TestClient(env.clients[0].app)
    assert bare.get(f"/projects/{project['id']}/competitions").status_code == 401
    assert bare.get(f"/projects/{project['id']}/competitions/sample/evidence?path=x.png").status_code == 401


# --- The round in progress: live state, the activity feed, self-checks, past rounds -----

def _line(**o) -> str:
    return json.dumps(o) + "\n"


def _agent_log(steps_done=True) -> str:
    lines = [
        _line(type="system", subtype="init", model="opus", written_at="2026-12-06T22:00:00Z"),
        _line(type="assistant", timestamp="2026-12-06T22:00:01Z", message={"id": "m1", "content": [
            {"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Reading the viewer first."}]}),
        _line(type="assistant", timestamp="2026-12-06T22:00:02Z", message={"id": "m1", "content": [
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "viewer/index.html"}}]}),
        _line(type="user", timestamp="2026-12-06T22:00:03Z", message={"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "<html>" + "x" * 2000}]}),
        _line(type="system", subtype="thinking_tokens", estimated_tokens=5),
        "this line is not json\n",
        _line(type="assistant", timestamp="2026-12-06T22:01:00Z", message={"id": "m2", "content": [
            {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "python3 shoot.py\necho done", "description": "Run it"}}]}),
        _line(type="user", timestamp="2026-12-06T22:01:30Z", message={"content": [
            {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "exit 1"}], "is_error": True}]}),
    ]
    if steps_done:
        lines += [
            _line(type="assistant", timestamp="2026-12-06T22:02:00Z", message={"id": "m3", "content": [{"type": "text", "text": "Submitted."}]}),
            _line(type="result", subtype="success", result="Submitted.", written_at="2026-12-06T22:02:01Z"),
        ]
    return "".join(lines)


def _round(d: Path, rnd: int, label: str) -> Path:
    base = d / "rounds" / str(rnd) / label
    base.mkdir(parents=True, exist_ok=True)
    return base


def test_the_live_state_of_each_competitor_comes_from_the_events(client, project, env):
    d = _comps(env) / "live"
    d.mkdir()
    (d / "competition.yaml").write_text(
        "title: Live\nstatus: running\nround: 1\nmax_rounds: 2\n"
        "roster:\n  - {label: P1, kind: claude, model: opus}\n  - {label: P2, kind: gateway, model: local}\n"
        "  - {label: P3, kind: claude, model: sonnet}\n  - {label: P4, kind: claude, model: haiku}\n")
    ev = [{"round": 1, "kind": "start", "who": w, "text": "building", "ts": "2026-12-06T22:00:00Z"} for w in ("P1", "P2", "P3")]
    ev += [{"round": 1, "kind": "submitted", "who": "P1", "text": "abc1234", "ts": "2026-12-06T22:30:00Z"},
           {"round": 1, "kind": "harness", "who": "P1", "text": "exit 0", "ts": "2026-12-06T22:31:00Z"},
           {"round": 1, "kind": "submitted", "who": "P3", "text": "def5678 (no new commits)", "ts": "2026-12-06T22:30:00Z"},
           {"round": 1, "kind": "harness", "who": "P3", "text": "exit 2", "ts": "2026-12-06T22:32:00Z"}]
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    (_round(d, 1, "P2") / "agent.log").write_text(_agent_log(False))
    sc = _round(d, 1, "P2") / "selfcheck"
    sc.mkdir()
    shutil.copy(SAMPLE / "rounds/2/P1/evidence/front.png", sc / "front.png")
    (sc / "metrics.json").write_text("{}")
    c = client.get(f"/projects/{project['id']}/competitions/live").json()
    live = {x["label"]: x for x in c["live"]}
    assert (live["P1"]["state"], live["P1"]["sha"]) == ("harness_ok", "abc1234")
    assert (live["P2"]["state"], live["P2"]["selfchecks"], live["P2"]["model"]) == ("building", 1, "local")
    assert live["P2"]["active_at"] and live["P1"]["active_at"] is None
    assert (live["P3"]["state"], live["P3"]["sha"]) == ("harness_failed", "def5678")
    assert live["P4"]["state"] == "waiting"
    assert c["rounds"] == [1]


def test_a_competitors_round_reads_its_log_as_steps(client, project, env):
    d = _with_sample(env)
    (_round(d, 2, "P1") / "agent.log").write_text(_agent_log())
    r = client.get(f"/projects/{project['id']}/competitions/sample/rounds/2/P1").json()
    assert (r["label"], r["model"], r["round"], r["current"]) == ("P1", "opus", 2, True)
    a = r["activity"]
    assert a["exists"] and a["finished"] and (a["turns"], a["tool_calls"]) == (3, 2)
    assert a["last_step_at"] == "2026-12-06T22:02:01Z"
    kinds = [(s["kind"], s.get("tool", ""), s["text"][:30]) for s in a["steps"]]
    assert kinds == [  # newest first; the reply shown once, as the final step
        ("final", "", "Submitted."),
        ("result", "Bash", "exit 1"),
        ("tool", "Bash", "python3 shoot.py"),
        ("raw", "", "this line is not json"),                          # not JSON: shown as it is
        ("result", "Read", "<html>xxxxxxxxxxxxxxxxxxxxxxxx"),
        ("tool", "Read", "viewer/index.html"),
        ("text", "", "Reading the viewer first."),
    ]
    assert a["steps"][1]["error"] is True and len(a["steps"][4]["text"]) <= 240
    assert r["evidence"] == ["rounds/2/P1/evidence/front.png", "rounds/2/P1/evidence/side.png"]
    assert client.get(f"/projects/{project['id']}/competitions/sample/rounds/2/P1?limit=2").json()["activity"]["steps"][0]["kind"] == "final"


def test_the_log_is_read_as_it_grows_and_a_half_line_waits(client, project, env):
    d = _with_sample(env)
    log = _round(d, 2, "P2") / "agent.log"
    full = _agent_log()
    cut = full.index('"Submitted."') - 30      # mid-line, in the last assistant message
    log.write_text(full[:cut])
    url = f"/projects/{project['id']}/competitions/sample/rounds/2/P2"
    a = client.get(url).json()["activity"]
    assert not a["finished"] and a["tool_calls"] == 2 and a["steps"][0]["kind"] == "result"
    with open(log, "a") as f:
        f.write(full[cut:])
    a = client.get(url).json()["activity"]
    assert a["finished"] and a["turns"] == 3 and a["tool_calls"] == 2
    log.write_text(_agent_log(False))   # replaced by a shorter one: read again
    a = client.get(url).json()["activity"]
    assert not a["finished"] and a["tool_calls"] == 2


def test_a_competitor_without_a_log_and_past_rounds(client, project, env):
    d = _with_sample(env)
    sc = _round(d, 2, "P3") / "selfcheck"
    sc.mkdir()
    shutil.copy(SAMPLE / "rounds/2/P1/evidence/front.png", sc / "wip.png")
    (_round(d, 1, "P1") / "judge.json").write_text(json.dumps({"label": "P1", "score": 7.9, "axes": {"Pose": {"score": 7}}}))
    pid = project["id"]
    r = client.get(f"/projects/{pid}/competitions/sample/rounds/2/P3").json()
    assert r["activity"]["exists"] is False and r["activity"]["steps"] == []
    assert r["selfcheck"] == ["rounds/2/P3/selfcheck/wip.png"] and r["verdict"] is None
    img = client.get(f"/projects/{pid}/competitions/sample/evidence", params={"path": r["selfcheck"][0]})
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    past = client.get(f"/projects/{pid}/competitions/sample/rounds/1/P1").json()
    assert past["current"] is False and past["verdict"]["score"] == 7.9
    assert past["evidence"] == ["rounds/1/P1/evidence/front.png"]
    assert client.get(f"/projects/{pid}/competitions/sample").json()["rounds"] == [1, 2]
    # The lab notebook: the round's own copy once built, the live file while it builds.
    assert past["notes"] == "" and r["notes"] == ""
    (d / "notes").mkdir()
    (d / "notes" / "P3.md").write_text("# P3's lab notebook\nlive\n")
    (_round(d, 1, "P1") / "notes.md").write_text("# P1's lab notebook\nafter round 1\n")
    assert "live" in client.get(f"/projects/{pid}/competitions/sample/rounds/2/P3").json()["notes"]
    assert "after round 1" in client.get(f"/projects/{pid}/competitions/sample/rounds/1/P1").json()["notes"]
    assert client.get(f"/projects/{pid}/competitions/sample/rounds/2/P9").status_code == 404
    assert client.get(f"/projects/{pid}/competitions/sample/rounds/2/%2E%2E").status_code == 404
    assert client.get(f"/projects/{pid}/competitions/sample/rounds/x/P1").status_code == 422


# --- Feedback: your notes to the competitors and the judges ----------------------------

def _feedback_comp(env, status="running", rnd=1, events=()):
    d = _comps(env) / "fb"
    d.mkdir(exist_ok=True)
    (d / "competition.yaml").write_text(
        f"title: FB\nstatus: {status}\nround: {rnd}\nmax_rounds: 3\n"
        "roster:\n  - {label: P1, kind: claude, model: opus}\n  - {label: P2, kind: gateway, model: local}\n")
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    return d


def test_feedback_is_appended_as_the_runner_reads_it(client, project, env):
    d = _feedback_comp(env)
    url = f"/projects/{project['id']}/competitions/fb/feedback"
    assert client.get(url).json() == {"targets": ["all", "judge", "P1", "P2"], "notes": []}
    r = client.post(url, json={"to": "P1", "text": "  Loosen the shoulders.  "})
    assert r.status_code == 200 and r.json()["text"] == "Loosen the shoulders." and r.json()["index"] == 0
    client.post(url, json={"to": "judge", "text": "Weigh smoothness more."})
    client.post(url, json={"to": "all", "text": "x" * 5000})
    lines = (d / "feedback.jsonl").read_text().split("\n")
    assert lines[-1] == "" and len(lines) == 4
    first = json.loads(lines[0])
    assert set(first) == {"ts", "to", "text"} and first["to"] == "P1" and first["ts"].endswith("Z")
    assert len(json.loads(lines[2])["text"]) == 4000
    notes = client.get(url).json()["notes"]
    assert [n["to"] for n in notes] == ["all", "judge", "P1"] and [n["index"] for n in notes] == [2, 1, 0]


def test_feedback_is_refused_to_strangers_and_empty(client, project, env):
    _feedback_comp(env)
    url = f"/projects/{project['id']}/competitions/fb/feedback"
    assert client.post(url, json={"to": "P9", "text": "hi"}).status_code == 400
    assert client.post(url, json={"to": "P1", "text": "   "}).status_code == 400
    assert client.post(url, json={"to": "P1"}).status_code == 422
    assert client.post(f"/projects/{project['id']}/competitions/nope/feedback", json={"to": "all", "text": "hi"}).status_code == 404


def test_a_hand_edited_file_without_its_last_newline_still_gets_one_line_a_note(client, project, env):
    d = _feedback_comp(env)
    (d / "feedback.jsonl").write_text('{"ts": "2026-12-06T10:00:00Z", "to": "all", "text": "by hand"}\nnot json\n{"ts": "2026-12-06T10:01:00Z", "to": "P2", "text": "no newline"}')
    client.post(f"/projects/{project['id']}/competitions/fb/feedback", json={"to": "P1", "text": "mine"})
    notes = client.get(f"/projects/{project['id']}/competitions/fb/feedback").json()["notes"]
    assert [n["text"] for n in notes] == ["mine", "no newline", "by hand"]


def test_where_a_note_applies(client, project, env):
    from party_server.competition_feedback import applies
    spec = {"status": "running", "round": 2, "max_rounds": 3}
    ev = [{"round": 1, "kind": "start", "ts": "2026-12-06T10:00:00Z"},
          {"round": 1, "kind": "judging", "ts": "2026-12-06T11:00:00Z"},
          {"round": 2, "kind": "start", "ts": "2026-12-06T12:00:00Z"}]
    # Sent during round 1's build: round 2's builds and round 1's judging saw it.
    assert applies({"ts": "2026-12-06T10:30:00Z", "to": "all"}, spec, ev) == {"builds": 2, "judging": 1, "seen": True}
    # Sent while round 2 builds: round 3's builds, round 2's judging (not started yet).
    assert applies({"ts": "2026-12-06T12:30:00Z", "to": "P1"}, spec, ev) == {"builds": 3, "judging": None, "seen": False}
    assert applies({"ts": "2026-12-06T12:30:00Z", "to": "judge"}, spec, ev) == {"builds": None, "judging": 2, "seen": False}
    # In the last round's build: no builds left.
    last = {**spec, "round": 3}
    ev3 = ev + [{"round": 3, "kind": "start", "ts": "2026-12-06T13:00:00Z"}]
    assert applies({"ts": "2026-12-06T13:30:00Z", "to": "all"}, last, ev3) == {"builds": None, "judging": 3, "seen": False}
    # Before the first round, and after the end.
    assert applies({"ts": "2026-12-06T09:00:00Z", "to": "all"}, {"status": "setup", "round": 0}, []) == {"builds": 1, "judging": 1, "seen": False}
    assert applies({"ts": "2026-12-06T14:00:00Z", "to": "all"}, {**last, "status": "done"}, ev3) == {"builds": None, "judging": None, "seen": False}


def test_a_note_can_be_taken_back(client, project, env):
    d = _feedback_comp(env)
    url = f"/projects/{project['id']}/competitions/fb/feedback"
    a = client.post(url, json={"to": "P1", "text": "one"}).json()
    client.post(url, json={"to": "P2", "text": "two"})
    assert client.delete(f"{url}/0", params={"ts": "1999-01-01T00:00:00Z"}).status_code == 409
    assert client.delete(f"{url}/5").status_code == 404
    assert client.delete(f"{url}/0", params={"ts": a["ts"]}).json()["deleted"]["text"] == "one"
    assert [json.loads(l)["text"] for l in (d / "feedback.jsonl").read_text().splitlines()] == ["two"]
    assert not [p for p in d.iterdir() if p.name.startswith(".feedback.") and p.name.endswith(".tmp")]


# --- The findings board: posts, uses, likes ---------------------------------------------

def _board_client(env):
    return env.client()


def _board_project(c, env):
    return c.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()


def test_the_board_lists_posts_with_their_tallies_and_moderation(env):
    c = _board_client(env)
    p = _board_project(c, env)
    _with_sample(env)
    b = c.get(f"/projects/{p['id']}/competitions/sample/board").json()
    assert [x["id"] for x in b["posts"]] == ["e5e5e5", "d4d4d4", "c3c3c3", "b2b2b2", "a1a1a1"]
    by = {x["id"]: x for x in b["posts"]}
    a = by["a1a1a1"]
    assert (a["author"], a["author_model"], a["kind"], a["status"]) == ("P1", "opus", "finding", "visible")
    assert (a["likes"], a["liked"], a["used"], a["confirmed"]) == (1, True, 2, 2)   # P2 and P1 confirmed, P3 claimed
    uses = {u["by"]: u for u in a["uses"]}
    assert uses["P2"]["claimed"] and uses["P2"]["confirmed"] and uses["P2"]["how"] == "Dropped the z flip."
    assert uses["P3"]["claimed"] and not uses["P3"]["confirmed"]
    assert by["b2b2b2"]["status"] == "rewritten" and by["b2b2b2"]["original"].startswith("My moving average")
    assert (by["b2b2b2"]["likes"], by["b2b2b2"]["liked"]) == (0, False)   # liked, then unliked
    assert by["c3c3c3"]["status"] == "removed" and by["c3c3c3"]["note"].startswith("About another entry")
    assert by["d4d4d4"]["judge"] and by["d4d4d4"]["kind"] == "open_problem"
    # Only the owner likes posts: a like under any name (an older line) is theirs.
    assert (by["d4d4d4"]["likes"], by["d4d4d4"]["liked"]) == (1, True)
    assert by["e5e5e5"]["status"] == "pending"
    # Confirmed uses by others, each (post, user) once; P1 confirming its own post does not count.
    assert b["contribution"] == {"P1": 1, "P2": 1, "P3": 0}
    # No categories yet: every post reads as universal.
    assert {x["category"] for x in b["posts"]} == {"universal"} and not any(x["filed"] for x in b["posts"])
    assert [r["name"] for r in b["categories"]] == ["universal"] and b["picks"] == {}


def test_the_board_has_categories_with_counts_uses_and_each_competitors_pick(env):
    c = _board_client(env)
    p = _board_project(c, env)
    d = _with_sample(env)
    raw = (d / "board.jsonl").read_text()
    (d / "board.jsonl").write_text(raw.replace('"id": "a1a1a1",', '"id": "a1a1a1", "category": "smoothing",'))
    (d / "board_categories.json").write_text(json.dumps({"smoothing": "filtering the joints", "ik": ""}))
    (d / "board_choices.jsonl").write_text(json.dumps({"round": 1, "label": "P2", "category": "ik"}) + "\n"
                                           + json.dumps({"round": 2, "label": "P2", "category": "smoothing"}) + "\n")
    b = c.get(f"/projects/{p['id']}/competitions/sample/board").json()
    by = {x["id"]: x for x in b["posts"]}
    assert by["a1a1a1"]["category"] == "smoothing" and by["a1a1a1"]["filed"]
    cats = {r["name"]: r for r in b["categories"]}
    assert b["categories"][0]["name"] == "universal"
    assert (cats["smoothing"]["posts"], cats["smoothing"]["uses"], cats["smoothing"]["description"]) == (1, 1, "filtering the joints")
    assert cats["ik"]["posts"] == 0
    assert b["picks"] == {"P2": {"round": 2, "category": "smoothing"}}


def test_a_board_that_is_not_there_is_empty(client, project, env):
    d = _comps(env) / "bare"
    d.mkdir()
    (d / "competition.yaml").write_text("title: Bare\nroster:\n  - {label: P1, model: opus}\n")
    assert client.get(f"/projects/{project['id']}/competitions/bare/board").json() == {
        "posts": [], "contribution": {"P1": 0}, "picks": {}, "mode": "categories", "feed": {},
        "categories": [{"name": "universal", "description": "the task, the measurement, the harness, the rubric or "
                        "the environment: useful to any approach", "posts": 0, "uses": 0}]}


def test_likes_are_appended_and_folded(env):
    c = _board_client(env)
    p = _board_project(c, env)
    d = _with_sample(env)
    url = f"/projects/{p['id']}/competitions/sample/board"
    before = (d / "credits.jsonl").read_text()
    assert c.post(f"{url}/e5e5e5/like").json() == {"id": "e5e5e5", "liked": True, "likes": 1}
    assert c.post(f"{url}/e5e5e5/like").json()["likes"] == 1          # already liked: nothing added
    assert c.delete(f"{url}/d4d4d4/like").json() == {"id": "d4d4d4", "liked": False, "likes": 0}
    assert c.delete(f"{url}/d4d4d4/like").json()["likes"] == 0
    after = (d / "credits.jsonl").read_text()
    assert after.startswith(before) and after.endswith("\n")           # only appended
    added = [json.loads(l) for l in after[len(before):].splitlines()]
    assert [(x["post"], x["by"], x["kind"]) for x in added] == [("e5e5e5", "owner", "like"), ("d4d4d4", "owner", "unlike")]
    assert set(added[0]) == {"ts", "round", "post", "by", "kind", "how"}
    assert c.post(f"{url}/nope/like").status_code == 404


# --- Created, started and stopped from Party ----------------------------------------------

import subprocess as _sp
import sys as _sys
import time as _time

import yaml as _yaml

from party_server import competition_control as cc


def test_the_options_are_claude_and_the_gateways_local_models(client, project, monkeypatch):
    monkeypatch.setattr(cc, "_gateway_models", lambda g: [
        {"id": "claude:opus", "kind": "cli", "label": "Opus"}, {"id": "gemini:pro", "kind": "cli"},
        {"id": "local", "kind": "openai", "label": "Local"},
        {"id": "role:smart", "kind": "openai", "provider": "role"},
        {"id": "local:qwen38", "kind": "openai", "provider": "local", "unavailable": "Not being served"}])
    o = client.get(f"/projects/{project['id']}/competitions-options").json()
    assert {"kind": "claude", "model": "opus", "label": "Opus", "group": "Claude"} in o["competitors"]
    assert {"kind": "gateway", "model": "local", "label": "Local", "context": None, "group": "Local"} in o["competitors"]
    assert {"kind": "antigravity", "model": "pro", "label": "gemini:pro", "group": "Gemini"} in o["competitors"]
    # A role duplicates a local server, and an unserved model cannot compete.
    assert not any(x["model"] in ("role:smart", "local:qwen38") for x in o["competitors"])
    assert not any(x["model"] == "gemini:pro" for x in o["competitors"])
    assert [j["model"] for j in o["judges"]] == ["opus", "sonnet", "fable", "haiku", "human"]
    assert o["defaults"]["judge"] == "fable"


def _create(client, project, **kw):
    body = {"title": "Most accurate human model!", "build": "A body the viewer draws from 22 joints.",
            "judge_by": "smoothness, movement accuracy, muscle highlighting",
            "competitors": [{"kind": "claude", "model": "opus"}, {"kind": "claude", "model": "sonnet"}],
            "judge": "fable", "rounds": 2, "target": 8.5, "minutes": 45, **kw}
    return client.post(f"/projects/{project['id']}/competitions", json=body)


def test_create_scaffolds_the_folder_and_starts_the_setup_chat(client, project, env):
    r = _create(client, project)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["slug"] == "most-accurate-human-model" and got["setup_chat"]
    d = _comps(env) / got["slug"]
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert (spec["status"], spec["round"], spec["max_rounds"], spec["target"], spec["timeout_min"]) == ("setup", 0, 2, 8.5, 45)
    assert spec["roster"] == [{"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "claude", "model": "sonnet"}]
    assert spec["judges"][0]["model"] == "fable" and "smoothness" in spec["judges"][0]["focus"]
    assert spec["setup_chat"] == got["setup_chat"]
    assert "22 joints" in (d / "brief.md").read_text() and "muscle highlighting" in (d / "rubric.md").read_text()
    chat = client.get(f"/chats/{got['setup_chat']}").json()
    first = chat["messages"][0]["text"] if chat.get("messages") else ""
    assert "compete skill" in first and "status: ready" in first and got["slug"] in first
    c = client.get(f"/projects/{project['id']}/competitions/{got['slug']}").json()
    assert (c["status"], c["setup_chat"], c["runner"]["alive"]) == ("setup", got["setup_chat"], False)
    assert _create(client, project).json()["slug"] == "most-accurate-human-model-2"


def test_create_refuses_a_bad_form(client, project):
    assert _create(client, project, title="  ").status_code == 400
    assert _create(client, project, competitors=[{"kind": "claude", "model": "opus"}]).status_code == 400
    assert _create(client, project, competitors=[{"kind": "claude", "model": "gpt"}, {"kind": "claude", "model": "opus"}]).status_code == 400
    assert _create(client, project, competitors=[{"kind": "gateway", "model": "nope"}, {"kind": "claude", "model": "opus"}]).status_code == 400
    assert _create(client, project, judge="local").status_code == 400


def test_start_runs_a_detached_runner_once_and_stop_and_add_round(client, project, env, monkeypatch):
    slug = _create(client, project).json()["slug"]
    d = _comps(env) / slug
    base = f"/projects/{project['id']}/competitions/{slug}"
    assert client.post(f"{base}/start").status_code == 409                  # still setting up
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec.update(status="ready", harness="python3 shoot.py {worktree} {out}")
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    # A stand-in runner: sleeps, and its command line looks like compete.py run <project> <slug>.
    fake = env.tmp / "compete.py"
    fake.write_text("import sys, time\nprint('runner', sys.argv[1:], flush=True)\ntime.sleep(30)\n")
    monkeypatch.setattr(cc, "runner_argv", lambda p, s: [_sys.executable, str(fake), "run", p, s])
    r = client.post(f"{base}/start")
    assert r.status_code == 200, r.text
    pid = r.json()["pid"]
    try:
        assert int((d / "runner.pid").read_text()) == pid
        assert client.get(base).json()["runner"] == {"alive": True, "pid": pid, "stopping": False}
        assert client.post(f"{base}/start").status_code == 409             # one runner at a time
        assert os.getsid(pid) == pid                                        # its own session
        for _ in range(50):
            if "runner" in (d / "rounds" / "run.log").read_text():
                break
            _time.sleep(0.1)
        assert "started from Party" in (d / "rounds" / "run.log").read_text()
        assert client.post(f"{base}/stop").json()["stopping"] is True and (d / "STOP").exists()
        assert client.get(base).json()["runner"]["stopping"] is True
        assert client.post(f"{base}/add-round").json()["max_rounds"] == 3
        assert _yaml.safe_load((d / "competition.yaml").read_text())["max_rounds"] == 3
    finally:
        os.kill(pid, 9)
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
    assert client.get(base).json()["runner"]["alive"] is False


def test_evidence_thumbnails_are_made_once_and_kept_in_rounds(client, project, env):
    import io
    from PIL import Image
    d = _with_sample(env)
    big = d / "rounds" / "2" / "P1" / "selfcheck"
    big.mkdir(parents=True)
    Image.new("RGBA", (1260, 1560), (10, 20, 30, 255)).save(big / "sheet.png")
    url = f"/projects/{project['id']}/competitions/sample/evidence"
    r = client.get(url, params={"path": "rounds/2/P1/selfcheck/sheet.png", "w": 300})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (320, 396)          # 300 rounds up to 320
    cached = list((d / "rounds" / ".thumbs").glob("*.jpg"))
    assert len(cached) == 1
    assert client.get(url, params={"path": "rounds/2/P1/selfcheck/sheet.png", "w": 310}).content == r.content
    assert len(list((d / "rounds" / ".thumbs").glob("*.jpg"))) == 1
    # Already small: the original, as it is.
    small = client.get(url, params={"path": "rounds/2/P1/evidence/front.png", "w": 320})
    assert small.headers["content-type"] == "image/png"
    # The folder rule still holds with w.
    assert client.get(url, params={"path": "../../../secret.png", "w": 320}).status_code == 404


def test_each_step_has_a_stable_number(client, project, env):
    d = _with_sample(env)
    log = _round(d, 2, "P1") / "agent.log"
    full = _agent_log()
    cut = full.index('"Submitted."') - 30
    log.write_text(full[:cut])
    url = f"/projects/{project['id']}/competitions/sample/rounds/2/P1"
    first = client.get(url).json()["activity"]["steps"]
    with open(log, "a") as f:
        f.write(full[cut:])
    after = client.get(url).json()["activity"]["steps"]
    ns = [s["n"] for s in after]
    assert ns == sorted(ns, reverse=True) and len(set(ns)) == len(ns)
    assert {s["n"]: s["text"] for s in first}.items() <= {s["n"]: s["text"] for s in after}.items()


# --- Judging, live -----------------------------------------------------------------------

def _judge_log_lines(d, finished=False) -> str:
    ev = d / "rounds" / "2"
    lines = [
        _line(type="assistant", timestamp="2026-12-06T22:10:00Z", message={"id": "j1", "content": [
            {"type": "text", "text": "Scoring the entries blind."},
            {"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": str(ev / "P1" / "evidence" / "front.png")}}]}),
        _line(type="user", timestamp="2026-12-06T22:10:01Z", message={"content": [
            {"type": "tool_result", "tool_use_id": "r1", "content": [{"type": "image"}]}]}),
        # Relative to the round's folder, where the judge works; and the same image again.
        _line(type="assistant", timestamp="2026-12-06T22:11:00Z", message={"id": "j2", "content": [
            {"type": "tool_use", "id": "r2", "name": "Read", "input": {"file_path": "P2/evidence/front.png"}},
            {"type": "tool_use", "id": "r3", "name": "Read", "input": {"file_path": str(ev / "P1" / "evidence" / "front.png")}},
            {"type": "tool_use", "id": "r4", "name": "Read", "input": {"file_path": str(ev / "P1" / "submission.md")}}]}),
    ]
    if finished:
        lines.append(_line(type="result", subtype="success", result="{}", written_at="2026-12-06T22:20:00Z"))
    return "".join(lines)


def _judging_sample(env, status="judging"):
    d = _with_sample(env)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec["status"] = status
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps({"ts": "2026-12-06T22:09:00Z", "round": 2, "kind": "judging", "who": "Judge", "text": "scoring entries"}) + "\n")
    jd = d / "rounds" / "2" / "judge-judge"
    jd.mkdir(parents=True)
    (jd / "judge.log").write_text(_judge_log_lines(d))
    return d


def test_judging_shows_each_judges_progress_through_the_evidence(client, project, env):
    d = _judging_sample(env)
    url = f"/projects/{project['id']}/competitions/sample"
    j = client.get(f"{url}/rounds/2/judging").json()
    assert j["round"] == 2 and j["active"] and not j["done"]
    [judge] = j["judges"]
    assert (judge["name"], judge["model"], judge["started_at"]) == ("Judge", "judge", "2026-12-06T22:09:00Z")
    assert judge["exists"] and not judge["finished"] and judge["active_at"]
    pr = judge["progress"]
    assert {e["label"]: (e["seen"], e["total"]) for e in pr["entries"]} == {"P1": (1, 2), "P2": (1, 1)}
    assert (pr["seen"], pr["total"]) == (2, 3)
    assert [s["kind"] for s in judge["steps"]] == ["tool", "tool", "tool"]   # its latest three
    # The board carries it while judging.
    assert client.get(url).json()["judging"]["judges"][0]["progress"]["seen"] == 2
    # A judge's own feed, in a competitor round's shape.
    f = client.get(f"{url}/rounds/2/judge/judge").json()
    assert (f["label"], f["kind"], f["state"]) == ("Judge", "judge", "judging")
    assert f["activity"]["tool_calls"] == 4 and f["progress"]["seen"] == 2
    assert client.get(f"{url}/rounds/2/judge/nobody").status_code == 404


def test_after_judging_the_round_is_done_and_the_board_drops_the_panel(client, project, env):
    d = _judging_sample(env, status="running")
    (d / "rounds" / "2" / "judge-judge" / "judge.log").write_text(_judge_log_lines(d, finished=True))
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps({"ts": "2026-12-06T22:21:00Z", "round": 2, "kind": "scored", "who": "P1", "text": "8.60"}) + "\n")
    url = f"/projects/{project['id']}/competitions/sample"
    j = client.get(f"{url}/rounds/2/judging").json()
    assert j["done"] and not j["active"] and j["judges"][0]["finished"]
    assert client.get(url).json()["judging"] is None
    assert client.get(f"{url}/rounds/2/judge/Judge").json()["state"] == "scored"
    # A round with no judging yet: the spec's judge, nothing read.
    j1 = client.get(f"{url}/rounds/1/judging").json()
    assert [(x["name"], x["exists"], x["progress"]["total"]) for x in j1["judges"]] == [("Judge", False, 0)]


# --- After the end: keep going, ship the winner -------------------------------------------

def test_a_done_competition_can_keep_going(client, project, env, monkeypatch):
    d = _with_sample(env)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec.update(status="done", round=3, max_rounds=3, winner="P1")
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    base = f"/projects/{project['id']}/competitions/sample"
    assert client.post(f"{base}/start").status_code == 409                  # no rounds left
    fake = env.tmp / "compete.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(cc, "runner_argv", lambda p, s: [_sys.executable, str(fake), "run", p, s])
    r = client.post(f"{base}/keep-going", json={"rounds": 2})
    assert r.status_code == 200, r.text
    pid = r.json()["pid"]
    try:
        assert r.json()["max_rounds"] == 5
        spec = _yaml.safe_load((d / "competition.yaml").read_text())
        assert (spec["max_rounds"], spec["status"], spec.get("winner")) == (5, "running", None)
        # The fresh state comes back with it: running, no winner, its runner alive.
        c = r.json()["competition"]
        assert (c["status"], c["winner"], c["max_rounds"], c["runner"]["alive"]) == ("running", None, 5, True)
        assert client.post(f"{base}/keep-going", json={"rounds": 1}).status_code == 409   # already running
    finally:
        os.kill(pid, 9)
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


def test_ship_the_winner_starts_a_chat_with_its_branch(client, project, env):
    d = _with_sample(env)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec.update(status="done", winner="P1")
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    r = client.post(f"/projects/{project['id']}/competitions/sample/ship-winner")
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["label"], got["branch"]) == ("P1", "compete/sample/p1")
    text = client.get(f"/chats/{got['chat_id']}").json()["messages"][0]["text"]
    assert "Open a pull request from compete/sample/p1 to main" in text and "aaa1111" in text
    assert "merge it and ship it right away" in text and "Don't wait for my approval" in text
    assert "without my approval" not in text
    # Remembered on the competition, and back with it.
    sh = _yaml.safe_load((d / "competition.yaml").read_text())["shipping"]
    assert (sh["chat"], sh["label"], sh["sha"], sh["branch"]) == (got["chat_id"], "P1", "aaa1111", "compete/sample/p1")
    assert got["competition"]["shipping"]["chat"] == got["chat_id"]
    assert client.get(f"/projects/{project['id']}/competitions/sample").json()["shipping"]["label"] == "P1"


# --- Joining and sitting out mid-competition --------------------------------------------------

def test_a_competitor_joins_from_the_next_round(client, project, env, monkeypatch):
    d = _with_sample(env)
    monkeypatch.setattr(cc, "_gateway_models", lambda g: [
        {"id": "local:small", "kind": "openai", "context": 32768, "max_output": 4000},
        {"id": "local:big", "kind": "openai", "context": 200000, "max_output": 16000}])
    url = f"/projects/{project['id']}/competitions/sample/roster"
    r = client.post(url, json={"model": "local:small"})
    assert r.status_code == 200, r.text
    assert {k: v for k, v in r.json().items() if k not in ("competition", "joins_season", "joins_text", "wait")} == {"label": "P4", "kind": "gateway", "model": "local:small", "context": 32768,
                        "max_output": 4000, "lean": True, "joined": 3, "joins": 3}
    assert r.json()["joins_text"] == "joins from round 3"
    r = client.post(url, json={"model": "local:big", "max_output": 32000}).json()
    assert (r["label"], r.get("lean"), r["max_output"]) == ("P5", None, 32000)
    assert client.post(url, json={"model": "claude:sonnet"}).json()["label"] == "P6"
    assert client.post(url, json={"model": "gpt-9"}).status_code == 400
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert [x["label"] for x in spec["roster"]] == ["P1", "P2", "P3", "P4", "P5", "P6"]
    assert spec["roster"][5] == {"label": "P6", "kind": "claude", "model": "sonnet", "joined": 3}
    ev = [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines() if l.strip().startswith("{") and '"joined"' in l]
    assert ev[0]["who"] == "P4" and ev[0]["text"] == "gateway:local:small joins from round 3"
    live = {x["label"]: x for x in client.get(f"/projects/{project['id']}/competitions/sample").json()["live"]}
    assert live["P4"]["joined"] == 3 and live["P1"]["joined"] is None
    for m in ("opus", "haiku", "opus", "haiku", "opus", "haiku"):
        assert client.post(url, json={"model": m}).status_code == 200
    assert client.post(url, json={"model": "opus"}).status_code == 409             # 12 at most


def test_a_hand_added_competitor_gets_its_round_from_the_event(client, project, env):
    d = _with_sample(env)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec["roster"].append({"label": "P5", "kind": "gateway", "model": "local:qwen"})
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps({"round": 2, "kind": "joined", "who": "P5", "text": "gateway:local:qwen joins from round 3"}) + "\n")
    live = {x["label"]: x for x in client.get(f"/projects/{project['id']}/competitions/sample").json()["live"]}
    assert live["P5"]["joined"] == 3


def test_duplicate_labels_are_refused(client, project, env):
    d = _with_sample(env)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec["roster"].append({"label": "P1", "kind": "claude", "model": "opus"})
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    assert client.post(f"/projects/{project['id']}/competitions/sample/roster", json={"model": "opus"}).status_code == 409


def test_benching_sits_one_out_and_back(client, project, env):
    d = _with_sample(env)
    url = f"/projects/{project['id']}/competitions/sample/roster"
    got = client.patch(f"{url}/P3", json={"benched": True}).json()
    assert (got["label"], got["benched"], got["from"]) == ("P3", True, 3)
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert spec["roster"][2]["benched"] is True
    assert client.patch(f"{url}/P2", json={"benched": True}).status_code == 409    # two must keep playing
    r = client.get(f"/projects/{project['id']}/competitions/sample/rounds/2/P3").json()
    assert r["benched"] is True
    assert client.patch(f"{url}/P3", json={"benched": False}).json()["benched"] is False
    assert "benched" not in _yaml.safe_load((d / "competition.yaml").read_text())["roster"][2]
    def parsed(line):
        try:
            return json.loads(line)
        except ValueError:
            return None
    kinds = [e["kind"] for e in map(parsed, (d / "events.jsonl").read_text().splitlines()) if e]
    assert kinds[-2:] == ["benched", "unbenched"]
    assert client.patch(f"{url}/P9", json={"benched": True}).status_code == 404


def test_the_runner_skips_benched_competitors(tmp_path):
    import importlib.util
    src = Path(__file__).resolve().parents[2] / "skills" / "compete" / "compete.py"
    spec = importlib.util.spec_from_file_location("compete_under_test", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    c = mod.Comp(str(tmp_path), "x")
    s = {"roster": [{"label": "P1", "kind": "claude", "model": "opus", "benched": True}]}
    try:
        mod.compete_round(c, s, 1)
    except RuntimeError as e:
        assert "benched" in str(e)
    else:
        raise AssertionError("an all-benched round should refuse to run")
    assert "if not w.get(\"benched\")" in src.read_text()



# --- Competitor config, competition settings, best ball by hand ---------------------------

def test_a_competitor_changes_model_from_the_next_round(client, project, env, monkeypatch):
    d = _with_sample(env)
    monkeypatch.setattr(cc, "_gateway_models", lambda g: [{"id": "local:qwen", "kind": "openai", "context": 131072, "max_output": 8000}])
    url = f"/projects/{project['id']}/competitions/sample/roster/P2"
    got = client.patch(url, json={"model": "claude:sonnet"}).json()
    assert got["changes"] == ["model local → claude:sonnet"] and got["from"] == 3
    assert got["entry"] == {"label": "P2", "kind": "claude", "model": "sonnet"}
    got = client.patch(url, json={"model": "local:qwen", "lean": True, "max_output": 16000}).json()
    assert got["entry"] == {"label": "P2", "kind": "gateway", "model": "local:qwen", "context": 131072, "max_output": 16000, "lean": True}
    assert got["changes"] == ["model claude:sonnet → local:qwen", "max output 8000 → 16000", "lean on"]
    assert client.patch(url, json={"context": 10}).status_code == 400
    assert client.patch(url, json={"lean": True}).json()["changes"] == []            # nothing new
    texts = [json.loads(l)["text"] for l in (d / "events.jsonl").read_text().splitlines() if '"config"' in l]
    assert texts == ["model local → claude:sonnet from round 3",
                     "model claude:sonnet → local:qwen; max output 8000 → 16000; lean on from round 3"]
    # The board still knows P2's earlier rounds; the live row shows its model now.
    live = {x["label"]: x for x in client.get(f"/projects/{project['id']}/competitions/sample").json()["live"]}
    assert live["P2"]["model"] == "local:qwen"


def test_competition_settings_apply_from_the_next_round(client, project, env):
    d = _with_sample(env)
    url = f"/projects/{project['id']}/competitions/sample"
    got = client.patch(url, json={"timeout_min": 90, "target": 8.5, "max_rounds": 4, "best_ball": True}).json()
    assert got["changes"] == ["minutes per round 60 → 90", "target 9.0 → 8.5", "rounds 3 → 4", "best ball on"]
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert (spec["timeout_min"], spec["target"], spec["max_rounds"], spec["best_ball"]) == (90, 8.5, 4, True)
    assert client.patch(url, json={"timeout_min": 5}).status_code == 400
    assert client.patch(url, json={"timeout_min": 241}).status_code == 400
    assert client.patch(url, json={"target": 11}).status_code == 400
    assert client.patch(url, json={"max_rounds": 1}).status_code == 400          # 2 played already
    assert client.patch(url, json={"best_ball": False}).json()["changes"] == ["best ball off"]
    assert "best_ball" not in _yaml.safe_load((d / "competition.yaml").read_text())


def test_everyone_can_start_next_round_from_one_entry(client, project, env):
    d = _with_sample(env)
    url = f"/projects/{project['id']}/competitions/sample/start-from"
    got = client.post(url, json={"label": "P2"}).json()
    assert (got["start_from"], got["round"], got["competition"]["spec"]["start_from"]) == ("P2", 3, "P2")
    assert _yaml.safe_load((d / "competition.yaml").read_text())["start_from"] == "P2"
    assert client.get(f"/projects/{project['id']}/competitions/sample").json()["spec"]["start_from"] == "P2"
    assert client.post(url, json={"label": "P9"}).status_code == 400
    assert client.delete(url).json()["start_from"] is None
    assert "start_from" not in _yaml.safe_load((d / "competition.yaml").read_text())


def test_a_new_competition_can_play_best_ball(client, project, env):
    slug = _create(client, project, best_ball=True).json()["slug"]
    assert _yaml.safe_load((_comps(env) / slug / "competition.yaml").read_text())["best_ball"] is True


def test_a_new_competition_can_start_with_research_and_shows_the_map(client, project, env):
    import json as _json
    slug = _create(client, project, research=True, research_model="local:qwen", research_kind="gateway").json()["slug"]
    d = _comps(env) / slug
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert (spec["research"], spec["research_model"], spec["research_kind"]) == (True, "local:qwen", "gateway")
    assert _create(client, project, research=True, research_model="x", research_kind="nope").status_code == 400
    url = f"/projects/{project['id']}/competitions/{slug}"
    assert client.get(url).json()["research"] is None          # no map until the researcher writes it
    (d / "research.md").write_text("# The idea space\n\n## A1 Cache it\n")
    (d / "research.json").write_text(_json.dumps({"approaches": [{"id": "A1", "name": "Cache it"}, {"id": "A2", "name": "Batch it"}]}))
    (d / "research_assignments.json").write_text(_json.dumps({"P1": "A1", "P2": "A2"}))
    got = client.get(url).json()["research"]
    assert got["map"].startswith("# The idea space") and got["approaches"] == 2
    assert got["assignments"] == {"P1": {"id": "A1", "name": "Cache it"}, "P2": {"id": "A2", "name": "Batch it"}}


# --- Bail, from the server: works on a runner that never looks for BAIL ----------------------

OLD_RUNNER = r'''
import os, subprocess, sys, time
# Like an older runner: claude -p runs in the runner's own process group, and nobody polls BAIL.
wt, claude = sys.argv[1], sys.argv[2]
p = subprocess.Popen([claude, "-p", "You are competitor P1"], cwd=wt)
open(os.environ["CLAUDE_PID_FILE"], "w").write(str(p.pid))
p.wait()
open(os.environ["CLAUDE_PID_FILE"] + ".done", "w").write("handed in\n")   # it carries on to the harness
time.sleep(60)
'''

FAKE_CLAUDE_BIN = "#!/usr/bin/env python3\nimport subprocess, time\nsubprocess.Popen(['sleep', '60'])\ntime.sleep(60)\n"


def test_bail_stops_the_build_and_never_the_runner(client, project, env, monkeypatch):
    import subprocess as sp
    import time as tm
    d = _with_sample(env)
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps({"ts": "2026-12-06T22:00:00Z", "round": 2, "kind": "start", "who": "P1", "text": "claude:opus building"}) + "\n")
    wt = Path(cc.worktree(str(env.project_dir), "sample", "P1"))
    wt.mkdir()
    bindir = env.tmp / "bin"
    bindir.mkdir()
    (bindir / "claude").write_text(FAKE_CLAUDE_BIN)
    (bindir / "claude").chmod(0o755)
    runner_py = env.tmp / "old_runner.py"
    runner_py.write_text(OLD_RUNNER)
    pidfile = env.tmp / "claude.pid"
    monkeypatch.setenv("CLAUDE_PID_FILE", str(pidfile))
    monkeypatch.setattr(cc, "BAIL_WAIT", 0.3)
    monkeypatch.setattr(cc, "KILL_GRACE", 3)
    runner = sp.Popen([_sys.executable, str(runner_py), str(wt), str(bindir / "claude")], start_new_session=True)
    try:
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text():
                break
            tm.sleep(0.05)
        claude = int(pidfile.read_text())
        tm.sleep(0.3)
        assert os.getpgid(claude) == runner.pid                                    # the runner's group
        url = f"/projects/{project['id']}/competitions/sample/rounds/2/P1/bail"
        r = client.post(url)
        assert r.status_code == 200, r.text
        assert r.json() == {"bailing": "P1", "round": 2, "builds": [claude]}
        assert (d / "rounds" / "2" / "P1" / "BAIL").exists()
        for _ in range(100):
            if Path(f"{pidfile}.done").exists():
                break
            tm.sleep(0.1)
        assert Path(f"{pidfile}.done").exists()                                    # claude ended, the runner went on
        assert runner.poll() is None                                               # and is still alive
        for _ in range(50):
            bailed = [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines() if '"bailed"' in l]
            if bailed:
                break
            tm.sleep(0.1)
        assert len(bailed) == 1 and bailed[0]["who"] == "P1" and bailed[0]["text"].startswith("stopped by the owner")
        # Refused for one that is not building, and for a round not being built.
        assert client.post(f"/projects/{project['id']}/competitions/sample/rounds/2/P2/bail").status_code == 409
        assert client.post(f"/projects/{project['id']}/competitions/sample/rounds/1/P1/bail").status_code == 409
    finally:
        try:
            os.killpg(runner.pid, 9)
        except OSError:
            pass
        runner.wait()


def test_every_projects_competitions_and_only_the_active_ones(client, project, env):
    _with_sample(env)                                   # running
    done = _with_sample(env, "finished")
    spec = done / "competition.yaml"
    spec.write_text(spec.read_text().replace("status: running", "status: done"))
    got = client.get("/competitions").json()
    assert {c["slug"] for c in got} == {"sample", "finished"}
    assert all(c["project_id"] == project["id"] and c["project_name"] == project["name"] for c in got)
    assert [c["slug"] for c in client.get("/competitions?active=1").json()] == ["sample"]


# --- Restarting the server never stops a competition -----------------------------------------

def test_runners_start_in_their_own_systemd_scope_when_there_is_one(monkeypatch):
    monkeypatch.setattr(cc.shutil, "which", lambda name: "/usr/bin/systemd-run" if name == "systemd-run" else "/usr/bin/python3")
    monkeypatch.setattr(cc, "_user_bus", lambda: True)
    monkeypatch.setattr(cc.sys, "platform", "linux")
    argv, unit = cc.spawn_argv("/home/me/projects/app", "fig")
    assert argv[:6] == ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}"]
    assert unit.startswith("compete-app-fig-")
    assert argv[6] == "--" and argv[7:] == cc.runner_argv("/home/me/projects/app", "fig")
    # No user systemd (macOS, a container): the plain spawn.
    monkeypatch.setattr(cc, "_user_bus", lambda: False)
    assert cc.spawn_argv("/home/me/projects/app", "fig") == (cc.runner_argv("/home/me/projects/app", "fig"), None)
    monkeypatch.setattr(cc, "_user_bus", lambda: True)
    monkeypatch.setattr(cc.sys, "platform", "darwin")
    assert cc.spawn_argv("/home/me/projects/app", "fig")[1] is None


@pytest.mark.skipif(not (shutil.which("systemd-run") and cc._user_bus()), reason="needs a user systemd")
def test_a_started_runner_lives_outside_the_servers_cgroup(client, project, env, monkeypatch):
    slug = _create(client, project).json()["slug"]
    d = _comps(env) / slug
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec.update(status="ready", harness="true")
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    fake = env.tmp / "compete.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(cc, "runner_argv", lambda p, s: [_sys.executable, str(fake), "run", p, s])
    r = client.post(f"/projects/{project['id']}/competitions/{slug}/start").json()
    pid = r["pid"]
    try:
        assert r["scope"] and r["note"] is None
        for _ in range(30):
            cg = Path(f"/proc/{pid}/cgroup").read_text()
            if r["scope"] in cg:
                break
            _time.sleep(0.1)
        assert f"/{r['scope']}.scope" in cg                                     # its own scope
        assert Path(f"/proc/{os.getpid()}/cgroup").read_text() != cg            # not the server's
        assert client.get(f"/projects/{project['id']}/competitions/{slug}").json()["runner"]["alive"] is True
    finally:
        os.kill(pid, 9)
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


# --- Other vendors' agent CLIs, more competitors, auto-start ------------------------------------

GW_WITH_AGENTS = [
    {"id": "claude:opus", "kind": "cli", "label": "Opus (latest)"},
    {"id": "codex:sol", "kind": "cli", "label": "GPT Sol · Codex", "provider": "codex"},
    {"id": "codex:luna", "kind": "cli", "label": "GPT Luna · Codex", "provider": "codex"},
    {"id": "gemini:pro", "kind": "cli", "label": "Gemini Pro · Antigravity", "provider": "antigravity"},
    {"id": "local", "kind": "openai", "label": "Local", "provider": "local"},
]


def test_the_picker_offers_codex_and_gemini_grouped_by_provider(client, project, monkeypatch):
    monkeypatch.setattr(cc, "_gateway_models", lambda g: GW_WITH_AGENTS)
    comp = client.get(f"/projects/{project['id']}/competitions-options").json()["competitors"]
    assert {"kind": "codex", "model": "sol", "label": "GPT Sol · Codex", "group": "Codex"} in comp
    assert {"kind": "antigravity", "model": "pro", "label": "Gemini Pro · Antigravity", "group": "Gemini"} in comp
    assert [c["group"] for c in comp] == sorted([c["group"] for c in comp], key=["Claude", "Codex", "Gemini", "Local"].index)
    judges = client.get(f"/projects/{project['id']}/competitions-options").json()["judges"]
    assert all(j["model"] in cc.CLAUDE_ALIASES + (cc.HUMAN,) for j in judges)   # judges stay Claude (or you)


def test_up_to_eight_competitors_of_any_kind_and_auto_start_on_by_default(client, project, env, monkeypatch):
    monkeypatch.setattr(cc, "_gateway_models", lambda g: GW_WITH_AGENTS)
    six = [{"kind": "claude", "model": "opus"}, {"kind": "codex", "model": "sol"}, {"kind": "codex", "model": "luna"},
           {"kind": "antigravity", "model": "pro"}, {"kind": "gateway", "model": "local"}, {"kind": "claude", "model": "haiku"}]
    r = _create(client, project, competitors=six)
    assert r.status_code == 200, r.text
    d = _comps(env) / r.json()["slug"]
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert [x["label"] for x in spec["roster"]] == ["P1", "P2", "P3", "P4", "P5", "P6"]
    assert spec["roster"][1] == {"label": "P2", "kind": "codex", "model": "sol"}
    assert spec["auto_start"] is True
    assert _create(client, project, competitors=six * 3).status_code == 400              # 18 > 12
    assert _create(client, project, competitors=[{"kind": "codex", "model": "nova"}, {"kind": "claude", "model": "opus"}]).status_code == 400
    off = _create(client, project, auto_start=False).json()["slug"]
    assert "auto_start" not in _yaml.safe_load((_comps(env) / off / "competition.yaml").read_text())
    # A Codex competitor can join, or be swapped in.
    url = f"/projects/{project['id']}/competitions/{r.json()['slug']}/roster"
    assert client.post(url, json={"model": "gemini:pro"}).json()["kind"] == "antigravity"
    got = client.patch(f"{url}/P5", json={"model": "codex:luna"}).json()
    assert got["entry"] == {"label": "P5", "kind": "codex", "model": "luna"} and got["changes"] == ["model local → codex:luna"]
    # The setup chat is told the competition starts on its own.
    chat = client.get(f"/chats/{r.json()['setup_chat']}").json()
    assert "the competition starts on its own" in chat["messages"][0]["text"]


def test_a_ready_competition_starts_on_its_own_once(client, project, env, monkeypatch):
    slug = _create(client, project).json()["slug"]
    d = _comps(env) / slug
    fake = env.tmp / "compete.py"
    fake.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(cc, "runner_argv", lambda p, s: [_sys.executable, str(fake), "run", p, s])
    app = client.app.state.party
    assert cc.auto_start_once(app) == []                                     # still in setup
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    spec.update(status="ready", harness="true")
    (d / "competition.yaml").write_text(_yaml.safe_dump(spec))
    started = cc.auto_start_once(app)
    pid = int((d / "runner.pid").read_text())
    try:
        assert started == [f"{project['id']}/{slug}"]
        assert _yaml.safe_load((d / "competition.yaml").read_text())["status"] == "running"
        ev = [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]
        assert [(e["kind"], e["text"]) for e in ev] == [("autostart", "started automatically after setup")]
        assert cc.auto_start_once(app) == []                                 # running now: once only
    finally:
        os.kill(pid, 9)
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


# --- Models across competitions ---------------------------------------------------------------

def _models_fixture(env):
    """Two competitions. In "alpha", P2 played the gateway's `local` in rounds 1-2 and was
    switched to Claude Sonnet from round 3 (older history rows carry no model); P3 was
    disqualified in round 2. In "beta" (newer rows with models), opus meets sonnet again."""
    root = _comps(env)
    a = root / "alpha"
    a.mkdir()
    (a / "competition.yaml").write_text(_yaml.safe_dump({
        "title": "Alpha", "status": "done", "round": 3, "max_rounds": 3, "winner": "P1",
        "roster": [{"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "claude", "model": "sonnet"},
                   {"label": "P3", "kind": "gateway", "model": "local:qwen"}]}))
    hist = [(1, "P1", 7.0, False), (1, "P2", 5.0, False), (1, "P3", 6.0, False),
            (2, "P1", 8.0, False), (2, "P2", 6.0, False), (2, "P3", 0.0, True),
            (3, "P1", 8.5, False), (3, "P2", 9.0, False), (3, "P3", 6.0, False)]
    (a / "leaderboard.json").write_text(json.dumps({"round": 3, "updated": "2026-12-06T10:00:00Z", "entries": [],
        "history": [{"round": r, "label": l, "score": sc, "dq": dq} for r, l, sc, dq in hist]}))
    ev = [{"ts": "2026-12-06T08:00:00Z", "round": 2, "kind": "config", "who": "P2", "text": "model local → claude:sonnet from round 3"}]
    for r, hour in ((1, 1), (2, 3), (3, 5)):
        ev += [{"ts": f"2026-12-06T0{hour}:00:00Z", "round": r, "kind": "start", "who": "P1", "text": "building"},
               {"ts": f"2026-12-06T0{hour}:30:00Z", "round": r, "kind": "submitted", "who": "P1", "text": "abc"},
               {"ts": f"2026-12-06T0{hour + 1}:00:00Z", "round": r, "kind": "scored", "who": "P1", "text": "8.00"}]
    (a / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    log = a / "rounds" / "1" / "P1"
    log.mkdir(parents=True)
    (log / "agent.log").write_text(json.dumps({"type": "result", "result": "done", "usage": {
        "input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}}) + "\n")
    b = root / "beta"
    b.mkdir()
    (b / "competition.yaml").write_text(_yaml.safe_dump({"title": "Beta", "status": "running", "round": 1, "max_rounds": 2,
        "roster": [{"label": "P1", "kind": "claude", "model": "sonnet"}, {"label": "P2", "kind": "claude", "model": "opus"}]}))
    (b / "leaderboard.json").write_text(json.dumps({"round": 1, "updated": "2026-12-07T10:00:00Z", "entries": [], "history": [
        {"round": 1, "label": "P1", "score": 7.5, "dq": False, "model": "sonnet", "kind": "claude"},
        {"round": 1, "label": "P2", "score": 7.0, "dq": False, "model": "opus", "kind": "claude"}]}))


def test_models_across_competitions(client, project, env):
    _models_fixture(env)
    got = client.get("/competitions/models").json()
    assert (got["competitions"], got["rounds"]) == (2, 4)
    m = {x["key"]: x for x in got["models"]}
    assert set(m) == {"claude/opus", "claude/sonnet", "gateway/local", "gateway/local:qwen"}
    # P2 in alpha was `local` for rounds 1-2 (from the config event) and sonnet from round 3.
    assert m["gateway/local"]["rounds"] == 2 and m["claude/sonnet"]["rounds"] == 2
    o = m["claude/opus"]
    assert (o["rounds"], o["competitions"], o["wins"], o["competitions_won"], o["dqs"]) == (4, 2, 2, 1, 0)
    # Beat share: round 1 beat both (1), round 2 beat both (1), round 3 beat qwen not sonnet (.5), beta lost (0).
    assert o["beat"] == 0.625
    assert o["avg_score"] == round((7 + 8 + 8.5 + 7) / 4, 2)
    assert o["improvement"] == 1.0                                          # 7 → 8 → 8.5 in alpha
    assert o["tokens_per_round"] == {"prompt": 1000, "completion": 50, "rounds_measured": 1}
    assert o["minutes_per_round"] == 30.0
    q = m["gateway/local:qwen"]
    assert (q["dqs"], q["dq_rate"], q["avg_score"], q["avg_score_with_dqs"]) == (1, 0.3333, 6.0, 4.0)
    assert [x["key"] for x in got["models"]][:2] == ["claude/sonnet", "claude/opus"]   # best beat % first (sonnet won both)
    alpha = next(c for c in o["per_competition"] if c["slug"] == "alpha")
    assert alpha["won"] and [(r["round"], r["rank"]) for r in alpha["rounds"]] == [(1, 1), (2, 1), (3, 2)]
    # Filters.
    assert client.get("/competitions/models?slug=beta").json()["rounds"] == 1
    assert client.get("/competitions/models?since=2026-12-07").json()["competitions"] == 1
    assert client.get(f"/competitions/models?project={project['id']}").json()["competitions"] == 2
    assert client.get("/competitions/models?project=nope").json()["models"] == []


def test_head_to_head(client, project, env):
    _models_fixture(env)
    h = client.get("/competitions/models/head-to-head", params={"a": "claude/opus", "b": "claude/sonnet"}).json()
    assert (h["meetings"], h["a_wins"], h["b_wins"], h["ties"], h["a_share"]) == (2, 0, 2, 0, 0.0)
    h = client.get("/competitions/models/head-to-head", params={"a": "claude/opus", "b": "gateway/local"}).json()
    assert (h["meetings"], h["a_wins"]) == (2, 2)
    assert client.get("/competitions/models/head-to-head", params={"a": "x", "b": "x"}).status_code == 400


# --- Traces: the archive, read and downloaded ------------------------------------------------

def _archive(env, slug, rows, files=()):
    root = env.tmp / "party-data" / "competitions" / env.project_dir.name / slug
    root.mkdir(parents=True)
    (root / "manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes(b"x" * 10)
    return root


def test_models_read_the_archives_manifest_when_there_is_one(client, project, env):
    _models_fixture(env)
    _archive(env, "alpha", [{"round": 3, "label": "P2", "kind": "claude", "model": "sonnet", "score": 9.0, "dq": False,
                             "tokens": {"prompt_tokens": 777, "completion_tokens": 7}, "minutes": 12.5}])
    got = client.get("/competitions/models").json()
    assert got["traces"].endswith("/party-data/competitions")
    s = next(m for m in got["models"] if m["key"] == "claude/sonnet")
    alpha = next(c for c in s["per_competition"] if c["slug"] == "alpha")
    assert alpha["rounds"][0]["tokens"] == {"prompt_tokens": 777, "completion_tokens": 7} and alpha["rounds"][0]["minutes"] == 12.5


def test_traces_download_as_a_link_that_needs_no_token(env, project):
    c = env.clients[0]
    _with_sample(env)
    url = f"/projects/{project['id']}/competitions/sample/traces"
    assert c.post(url, json={}).status_code == 404                          # nothing archived yet
    _archive(env, "sample", [{"round": 1, "label": "P1"}],
             files=["rounds/1/P1/agent.log.zst", "rounds/1/P1/evidence/front.png", "rounds/2/P2/agent.log.zst"])
    got = c.post(url, json={}).json()
    assert got["name"] == f"{env.project_dir.name}-sample.zip" and got["url"].startswith("/downloads/")
    bare = TestClient(c.app)
    r = bare.get(got["url"])                                                 # no token: the link is the secret
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sorted(names) == sorted([f"{env.project_dir.name}-sample/manifest.jsonl", f"{env.project_dir.name}-sample/rounds/1/P1/agent.log.zst",
                                    f"{env.project_dir.name}-sample/rounds/1/P1/evidence/front.png", f"{env.project_dir.name}-sample/rounds/2/P2/agent.log.zst"])
    one = c.post(url, json={"round": 1, "label": "P1"}).json()
    names = zipfile.ZipFile(io.BytesIO(bare.get(one["url"]).content)).namelist()
    assert all("/rounds/1/P1/" in n or n.endswith("manifest.jsonl") for n in names) and len(names) == 3
    assert c.post(url, json={"label": "P1"}).status_code == 400
    assert c.post(url, json={"round": 9}).status_code == 404
    assert bare.get("/downloads/" + "x" * 32 + ".zip").status_code == 404
    assert bare.get("/downloads/short.zip").status_code == 401                # not a link's shape: the token is needed


# --- Rolling rounds in Party -----------------------------------------------------------------------

def _rolling_fixture(env):
    d = _comps(env) / "roll"
    (d / "rounds" / "batches" / "2").mkdir(parents=True)
    (d / "competition.yaml").write_text(_yaml.safe_dump({"title": "Roll", "status": "running", "rolling": True, "round": 3,
        "max_rounds": 5, "target": 9, "judges": [{"name": "Fable", "model": "fable"}],
        "roster": [{"label": "P1", "kind": "claude", "model": "opus"}, {"label": "P2", "kind": "gateway", "model": "local"}]}))
    hist = [("P1", 1, 7.0, "2026-12-07T01:00:00Z"), ("P2", 1, 6.0, "2026-12-07T01:00:00Z"),
            ("P1", 2, 8.0, "2026-12-07T01:30:00Z"), ("P1", 3, 5.0, "2026-12-07T02:00:00Z")]
    (d / "leaderboard.json").write_text(json.dumps({"rolling": True, "round": 3, "entries": [], "history": [
        {"label": l, "round": r, "score": sc, "dq": False, "model": "opus" if l == "P1" else "local",
         "kind": "claude" if l == "P1" else "gateway", "ts": ts} for l, r, sc, ts in hist]}))
    ev = [{"round": 3, "kind": "start", "who": "P1", "text": "building"}, {"round": 3, "kind": "submitted", "who": "P1", "text": "abc"},
          {"round": 3, "kind": "harness", "who": "P1", "text": "exit 0"},
          {"round": 2, "kind": "start", "who": "P2", "text": "building"}]
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    (d / "rounds" / "batches" / "2" / "batch.json").write_text(json.dumps({"entries": [{"label": "P1", "round": 3}], "started": "2026-12-07T01:59:00Z", "done": False}))
    ev3 = d / "rounds" / "3" / "P1" / "evidence"
    ev3.mkdir(parents=True)
    (ev3 / "a.png").write_bytes(b"\x89PNG")
    (ev3 / "b.png").write_bytes(b"\x89PNG")
    jd = d / "rounds" / "batches" / "2" / "judge-fable"
    jd.mkdir()
    (jd / "judge.log").write_text(json.dumps({"type": "assistant", "timestamp": "2026-12-07T02:00:00Z", "message": {"id": "m", "content": [
        {"type": "tool_use", "id": "t", "name": "Read", "input": {"file_path": str(ev3 / "a.png")}}]}}) + "\n")
    return d


def test_a_rolling_competition_shows_each_competitors_own_round(client, project, env):
    _rolling_fixture(env)
    c = client.get(f"/projects/{project['id']}/competitions/roll").json()
    assert c["rolling"] is True and c["judged"] == {"P1": 3, "P2": 1}
    live = {x["label"]: x for x in c["live"]}
    assert (live["P1"]["round"], live["P1"]["state"]) == (3, "judging")          # in the open batch
    assert (live["P2"]["round"], live["P2"]["state"]) == (2, "building")
    j = c["judging"]
    assert j["rolling"] and j["entries"] == [{"label": "P1", "round": 3}]
    assert j["judges"][0]["progress"] == {"seen": 1, "total": 2, "entries": [{"label": "P1", "seen": 1, "total": 2}]}
    assert j["batch"] == 2
    page = client.get(f"/projects/{project['id']}/competitions/roll/rounds/3/judge/Fable?batch=2").json()
    assert page["state"] == "judging" and page["batch"] == [{"label": "P1", "round": 3}] and page["progress"]["seen"] == 1
    p1 = client.get(f"/projects/{project['id']}/competitions/roll/rounds/3/P1").json()
    assert p1["current"] and p1["state"] == "judging"
    j3 = client.get(f"/projects/{project['id']}/competitions/roll/rounds/3/judging").json()
    assert j3["active"] and j3["judges"][0]["progress"]["entries"] == [{"label": "P1", "seen": 1, "total": 2}]
    assert client.get(f"/projects/{project['id']}/competitions/roll/rounds/1/judging").json()["active"] is False


def test_rolling_beat_compares_with_the_others_latest_at_the_time(client, project, env):
    _rolling_fixture(env)
    m = {x["key"]: x for x in client.get("/competitions/models?slug=roll").json()["models"]}
    # P1: r1 (7) vs P2's 6 → beat; r2 (8) vs P2's latest (6) → beat; r3 (5) vs 6 → lost. P2's r1 vs P1's r1: lost.
    assert m["claude/opus"]["beat"] == round(2 / 3, 4) and m["gateway/local"]["beat"] == 0.0


def test_rolling_is_a_setting(client, project, env):
    slug = _create(client, project, rolling=True).json()["slug"]
    assert _yaml.safe_load((_comps(env) / slug / "competition.yaml").read_text())["rolling"] is True
    got = client.patch(f"/projects/{project['id']}/competitions/{slug}", json={"rolling": False}).json()
    assert got["rolling"] is False and "rolling rounds off" in got["changes"]
    _rolling_fixture(env)   # running
    assert client.patch(f"/projects/{project['id']}/competitions/roll", json={"rolling": False}).status_code == 409


def test_an_axis_scored_with_no_weight_is_flagged(client, project, env):
    d = _with_sample(env)
    pid = project["id"]
    assert client.get(f"/projects/{pid}/competitions/sample").json()["unweighted_axes"] == []
    b = json.loads((d / "leaderboard.json").read_text())
    b["entries"][0]["axes"]["Taste"] = {"score": 9, "weight": 0, "why": "a name the rubric does not have"}
    (d / "leaderboard.json").write_text(json.dumps(b))
    assert client.get(f"/projects/{pid}/competitions/sample").json()["unweighted_axes"] == ["Taste"]


def test_the_board_shows_who_the_feed_routed_each_post_to(env):
    c = _board_client(env)
    p = _board_project(c, env)
    d = _with_sample(env)
    b = c.get(f"/projects/{p['id']}/competitions/sample/board").json()
    assert b["mode"] == "categories" and b["feed"] == {} and all(x["routed"] == [] for x in b["posts"])
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    (d / "competition.yaml").write_text(_yaml.safe_dump(dict(spec, board_mode="feed")))
    rows = [{"post": "a1a1a1", "label": "P2", "score": 1.9}, {"post": "a1a1a1", "label": "P3", "score": 0.3},
            {"post": "b2b2b2", "label": "P2", "score": 0.4}, {"post": "b2b2b2", "label": "P2", "score": 1.1},   # newest wins
            {"post": "a1a1a1", "label": "P3", "score": 0.9}]
    (d / "feed.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    b = c.get(f"/projects/{p['id']}/competitions/sample/board").json()
    by = {x["id"]: x for x in b["posts"]}
    assert b["mode"] == "feed"
    assert by["a1a1a1"]["routed"] == [{"label": "P2", "score": 1.9, "urgent": True}, {"label": "P3", "score": 0.9, "urgent": False}]
    assert by["b2b2b2"]["routed"] == [{"label": "P2", "score": 1.1, "urgent": False}]
    assert b["feed"]["P2"] == {"posts": 2, "urgent": 1} and b["feed"]["P3"] == {"posts": 1, "urgent": 0}


def test_settings_set_the_board_mode_and_the_selfcheck_cap(env):
    c = _board_client(env)
    p = _board_project(c, env)
    d = _with_sample(env)
    url = f"/projects/{p['id']}/competitions/sample"
    r = c.patch(url, json={"board_mode": "feed", "selfchecks_per_build": 1}).json()
    assert r["board_mode"] == "feed" and r["selfchecks_per_build"] == 1
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert spec["board_mode"] == "feed" and spec["selfchecks_per_build"] == 1
    assert c.patch(url, json={"board_mode": "everything"}).status_code == 400
    r = c.patch(url, json={"board_mode": "categories", "selfchecks_per_build": 0}).json()
    spec = _yaml.safe_load((d / "competition.yaml").read_text())
    assert "board_mode" not in spec and "selfchecks_per_build" not in spec and r["selfchecks_per_build"] is None
