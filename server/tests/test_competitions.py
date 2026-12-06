"""Competitions (competitions.py): a project's Kaggle-style boards, read from the folders
another process writes under `.party/competitions/<slug>/`. Party reads what is there,
forgives what is half-written, and serves evidence images from inside the folder only."""
import json
import shutil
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
