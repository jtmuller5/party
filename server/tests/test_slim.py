"""Small answers for a slow line (slim.py), and the lookup that made every read slow."""
import gzip
import time

from party_server import projects


def test_json_is_packed_and_an_unchanged_page_is_an_empty_304(client, tmp_path):
    for i in range(12):
        (tmp_path / f"p{i}").mkdir()
        assert client.post("/projects", json={"path": str(tmp_path / f"p{i}")}).status_code == 200
    r = client.get("/projects", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and len(r.json()) == 12
    assert int(r.headers["content-length"]) < len(r.content) / 2
    plain = client.get("/projects", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == r.json()
    again = client.get("/projects", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    client.patch(f"/projects/{r.json()[0]['id']}", json={"name": "Another"})
    changed = client.get("/projects", headers={"If-None-Match": r.headers["etag"]})
    assert changed.status_code == 200 and changed.headers["etag"] != r.headers["etag"]


def test_an_error_is_left_alone(client):
    r = client.get("/parties/nope")
    assert r.status_code == 404 and "etag" not in r.headers


def test_a_session_is_the_deepest_project_on_its_machine(tmp_path):
    real = tmp_path / "real"
    (real / "in").mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    a, b, c = ({"path": str(real), "machine": "one"}, {"path": str(real / "in"), "machine": "one"},
               {"path": str(tmp_path / "link"), "machine": "two"})
    where = projects.locator([a, b, c])
    assert where(str(real / "x" / "y"), "one") is a
    assert where(str(real / "in" / "deep") + "/", "one") is b
    assert where(str(real) + "ly", "one") is None
    assert where(str(real / "in"), "two") is c        # by where its link leads
    assert where("", "one") is None and where(None, None) is None


def test_many_sessions_ask_the_disk_once_a_project(monkeypatch):
    asked = []
    monkeypatch.setattr(projects, "_real", {})
    monkeypatch.setattr(projects.os.path, "realpath", lambda p: asked.append(p) or p)
    every = [{"path": f"/w/p{i}", "machine": "m"} for i in range(60)]
    began = time.process_time()
    where = projects.locator(every)
    assert all(where(f"/w/p{i % 60}/s{i}", "m") is every[i % 60] for i in range(2400))
    assert len(asked) == 60 and time.process_time() - began < 0.5
