import json
import os
import subprocess

import pytest

from conftest import wait_for
from party_server import detect
from party_server.roots import find_projects


def mk(base, rel, files=None, git=False):
    d = base / rel
    d.mkdir(parents=True, exist_ok=True)
    for name, text in (files or {}).items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)
    if git:
        (d / ".git").mkdir(exist_ok=True)
    return d


@pytest.fixture
def tree(env):
    """A projects folder with a mix of repos, manifests and plain folders."""
    t = env.tmp / "code"
    mk(t, "flutter_app", {"pubspec.yaml": "name: my_app\n"}, git=True)
    mk(t, "rn", {"package.json": json.dumps({"name": "@acme/rn-app", "dependencies": {"react-native": "0.83"}})})
    mk(t, "web", {"package.json": json.dumps({"dependencies": {"next": "15"}})})
    mk(t, "api", {"pyproject.toml": '[project]\nname = "api"\ndependencies = ["fastapi"]\n'})
    mk(t, "notes", {"README.md": "hi"}, git=True)
    mk(t, "plain", {"x.txt": "no manifest"})
    mk(t, "group/inner", {"go.mod": "module x\nrequire github.com/gin-gonic/gin v1\n"})
    mk(t, "group/deeper/third", {"Cargo.toml": '[package]\nname="t"\n[dependencies]\naxum = "0.7"\n'})
    mk(t, "node_modules/pkg", {"package.json": "{}"})
    mk(t, ".hidden", {"package.json": "{}"})
    mk(t, "flutter_app/packages/sub", {"pubspec.yaml": "name: sub\n"})   # nested: not separate
    mk(t, "skipme", {"package.json": "{}"})
    return t


def test_detection(tree):
    assert detect.kind_of(str(tree / "flutter_app")) == "app"
    assert detect.kind_of(str(tree / "rn")) == "app"
    assert detect.kind_of(str(tree / "web")) == "site"
    assert detect.kind_of(str(tree / "api")) == "service"
    assert detect.kind_of(str(tree / "group/inner")) == "service"
    assert detect.kind_of(str(tree / "group/deeper/third")) == "service"
    assert detect.kind_of(str(tree / "notes")) == "files"
    mk(tree, "dock", {"Dockerfile": "FROM x", "go.mod": "module y"})
    mk(tree, "static", {"index.html": "<html>"})
    mk(tree, "ios", {"App.xcodeproj/project.pbxproj": ""})
    assert detect.kind_of(str(tree / "dock")) == "service"
    assert detect.kind_of(str(tree / "static")) == "site"
    assert detect.kind_of(str(tree / "ios")) == "app" and detect.is_project(str(tree / "ios"))
    assert detect.name_of(str(tree / "flutter_app")) == "my_app"
    assert detect.name_of(str(tree / "rn")) == "rn-app"
    assert detect.name_of(str(tree / "notes")) == "notes"
    assert detect.color_for("/a") == detect.color_for("/a")


def test_find_projects_rules(tree):
    rel = lambda paths: sorted(os.path.relpath(p, tree) for p in paths)
    assert rel(find_projects(str(tree), 1, "git", [])) == ["api", "flutter_app", "notes", "rn", "skipme", "web"]
    assert rel(find_projects(str(tree), 2, "git", ["skip*"])) == [
        "api", "flutter_app", "group/inner", "notes", "rn", "web"]
    assert "group/deeper/third" in rel(find_projects(str(tree), 3, "git", []))
    anyp = rel(find_projects(str(tree), 3, "any", []))
    assert "plain" in anyp and "group" in anyp and "group/inner" not in anyp
    assert not any(p.startswith(("node_modules", ".hidden")) for p in anyp)
    # A symlink loop is visited once.
    os.symlink(tree, tree / "group" / "loop")
    assert rel(find_projects(str(tree), 3, "git", [])).count("api") == 1


def test_add_root_discovers_projects(client, env, tree):
    r = client.post("/roots", json={"path": str(tree), "depth": 2, "exclude": ["skipme"]})
    assert r.status_code == 200, r.text
    root = r.json()
    assert root["id"].startswith("r_") and root["depth"] == 2 and root["mode"] == "git"
    assert root["found"] == 6 and root["last_scan"] and root["exclude"] == ["skipme"]
    projects = {p["path"]: p for p in client.get("/projects").json()}
    assert set(projects) == {str(tree / n) for n in ("api", "flutter_app", "group/inner", "notes", "rn", "web")}
    fa = projects[str(tree / "flutter_app")]
    assert (fa["name"], fa["kind"], fa["source"], fa["missing"]) == ("my_app", "app", f"root:{root['id']}", False)
    assert fa["color"] == detect.color_for(str(tree / "flutter_app"))
    assert client.get("/roots").json()[0]["id"] == root["id"]
    assert client.post("/roots", json={"path": str(tree)}).status_code == 409


@pytest.mark.parametrize("body,code", [
    ({"path": "/etc"}, 403), ({"path": "/nonexistent/x"}, 400), ({"path": "TREE", "depth": 4}, 400),
    ({"path": "TREE", "depth": 0}, 400), ({"path": "TREE", "mode": "all"}, 400)])
def test_add_root_validation(client, tree, body, code):
    body = {**body, "path": body["path"].replace("TREE", str(tree))}
    assert client.post("/roots", json=body).status_code == code


def test_manual_wins_and_archive_sticks(client, env, tree):
    manual = client.post("/projects", json={"name": "Mine", "path": str(tree / "api")}).json()
    root = client.post("/roots", json={"path": str(tree)}).json()
    paths = [p["path"] for p in client.get("/projects").json()]
    assert paths.count(str(tree / "api")) == 1
    assert client.get(f"/projects/{manual['id']}").json()["project"]["source"] == "manual"
    # Archiving a found project hides it for good.
    web = next(p for p in client.get("/projects").json() if p["path"] == str(tree / "web"))
    client.patch(f"/projects/{web['id']}", json={"archived": True})
    client.post(f"/roots/{root['id']}/scan")
    assert str(tree / "web") not in [p["path"] for p in client.get("/projects").json()]
    assert [p["id"] for p in client.get("/projects?archived=1").json()] == [web["id"]]
    # Adding a found path by hand adopts it: same id, now manual, unarchived.
    r = client.post("/projects", json={"path": str(tree / "web"), "name": "Web"})
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["source"], r.json()["archived"], r.json()["name"]) == (
        web["id"], "manual", False, "Web")
    assert client.post("/projects", json={"path": str(tree / "web")}).status_code == 409


def test_missing_and_new_folders(client, env, tree):
    root = client.post("/roots", json={"path": str(tree)}).json()
    (tree / "notes").rename(env.tmp / "notes-away")
    mk(tree, "fresh", git=True)
    client.post(f"/roots/{root['id']}/scan")
    projects = {p["path"]: p for p in client.get("/projects").json()}
    assert projects[str(tree / "notes")]["missing"] is True
    assert str(tree / "fresh") in projects
    (env.tmp / "notes-away").rename(tree / "notes")
    client.post(f"/roots/{root['id']}/scan")
    projects = {p["path"]: p for p in client.get("/projects").json()}
    assert projects[str(tree / "notes")]["missing"] is False
    assert len([p for p in projects if p == str(tree / "notes")]) == 1


def test_delete_root(client, env, tree):
    root = client.post("/roots", json={"path": str(tree)}).json()
    api = next(p for p in client.get("/projects").json() if p["path"] == str(tree / "api"))
    client.post("/chats", json={"project_id": api["id"]})
    assert client.delete(f"/roots/{root['id']}").status_code == 204
    assert client.get("/projects").json() == []
    archived = client.get("/projects?archived=1").json()
    assert [(p["id"], p["source"]) for p in archived] == [(api["id"], "manual")]
    assert client.get("/roots").json() == []
    assert client.delete(f"/roots/{root['id']}").status_code == 404
    assert client.post(f"/roots/{root['id']}/scan").status_code == 404


def test_roots_seeded_from_config_once_and_scanned_on_start(env, tree):
    c = env.client(roots=[str(tree)])
    wait_for(lambda: len(c.get("/projects").json()) == 6)
    root = c.get("/roots").json()[0]
    assert root["path"] == str(tree)
    mk(tree, "later", git=True)
    c2 = env.client(roots=[str(tree)])
    wait_for(lambda: any(p["path"] == str(tree / "later") for p in c2.get("/projects").json()))
    c2.delete(f"/roots/{root['id']}")
    c3 = env.client(roots=[str(tree)])
    assert c3.get("/roots").json() == []  # a deleted seeded root stays deleted


def test_manual_project_detects_name_and_kind(client, tree):
    p = client.post("/projects", json={"path": str(tree / "rn")}).json()
    assert (p["name"], p["kind"], p["source"]) == ("rn-app", "app", "manual")
    p = client.post("/projects", json={"path": str(tree / "plain")}).json()
    assert (p["name"], p["kind"]) == ("plain", "files")


def test_fs_dirs(client, env, tree):
    client.post("/projects", json={"path": str(tree / "api")})
    r = client.get(f"/fs/dirs?path={tree}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["path"] == str(tree) and d["parent"] == str(env.tmp)
    by = {x["name"]: x for x in d["dirs"]}
    assert ".hidden" not in by and "node_modules" in by
    assert by["notes"]["is_git"] and by["notes"]["is_project"]
    assert by["rn"]["is_project"] and not by["rn"]["is_git"]
    assert not by["plain"]["is_project"] and by["plain"]["registered"] is None
    assert by["api"]["registered"].startswith("p_")
    assert ".hidden" in {x["name"] for x in client.get(f"/fs/dirs?path={tree}&hidden=1").json()["dirs"]}
    assert client.get(f"/fs/dirs?path={env.tmp}").json()["parent"] is None  # top of an allowed path
    for bad in ("/etc", "/proc", "/", str(env.tmp) + "/../.."):
        assert client.get(f"/fs/dirs?path={bad}").status_code == 403, bad
    os.symlink("/proc", tree / "proc-link")
    assert client.get(f"/fs/dirs?path={tree / 'proc-link'}").status_code == 403
    assert client.get(f"/fs/dirs?path={tree / 'nope'}").status_code == 404
    home = client.get("/fs/dirs").json()
    assert home["path"] == os.path.expanduser("~") and home["parent"] is None


def git_init(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)


def test_suggestions(client, env, tree):
    repo = mk(env.tmp, "repo")
    git_init(repo)
    mk(repo, "src/deep")
    loose = mk(env.tmp, "loose")
    proj = client.post("/projects", json={"path": str(tree / "api")}).json()
    hook = lambda sid, cwd, machine="testbox": client.post("/agents/hook", json={
        "session_id": sid, "hook_event_name": "SessionStart", "cwd": str(cwd), "machine": machine})
    hook("a", repo / "src" / "deep")
    hook("b", repo)
    hook("c", loose)
    hook("d", tree / "api")                         # under a project
    hook("e", repo, machine="elsewhere")            # another machine
    hook("f", env.tmp / "gone")                     # folder does not exist
    s = client.get("/projects/suggestions").json()
    assert [(x["path"], x["sessions"], x["is_git"]) for x in s] == [
        (str(loose), 1, False), (str(repo), 2, True)]
    assert s[1]["name"] == "repo" and s[1]["kind"] == "files" and s[1]["last_seen"] > 0
    assert client.post("/projects/suggestions/dismiss", json={"path": str(loose)}).status_code == 204
    assert [x["path"] for x in client.get("/projects/suggestions").json()] == [str(repo)]
    client.post("/projects", json={"path": str(repo)})
    assert client.get("/projects/suggestions").json() == []
    assert client.get(f"/projects/{proj['id']}").status_code == 200  # route order intact
