import hashlib
import json
import random
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from conftest import TOKEN
from party_server import publish
from party_server.app import create_app


def apk(n: int = 1, size: int = 3000) -> bytes:
    return b"PK\x03\x04" + bytes([n % 256]) * size


def post(client, build, data=None, version="0.1.0", **fields):
    data = apk(build) if data is None else data
    return client.post("/releases/android", files={"file": ("app.apk", data)},
                       data={"build": str(build), "version": version, **fields})


def test_none_yet(client):
    assert client.get("/releases/android/latest").status_code == 404
    assert client.get("/releases/android/5.apk").status_code == 404


def test_publish_and_download(client, env):
    data = apk(7)
    r = post(client, 100, data, notes="First", sha256=hashlib.sha256(data).hexdigest())
    assert r.status_code == 200, r.text
    rel = r.json()
    assert rel["build"] == 100 and rel["version"] == "0.1.0" and rel["size"] == len(data)
    assert rel["sha256"] == hashlib.sha256(data).hexdigest() and rel["notes"] == "First"
    assert rel["published_at"] > 0
    assert client.get("/releases/android/latest").json() == rel
    d = client.get("/releases/android/100.apk")
    assert d.status_code == 200 and d.content == data
    assert d.headers["content-type"] == "application/vnd.android.package-archive"
    assert d.headers["content-length"] == str(len(data))
    folder = env.tmp / "releases" / "android"
    assert sorted(p.name for p in folder.iterdir()) == ["latest.json", "party-100.apk"]  # no temp files


def test_query_token_only_for_the_apk(client, env):
    post(client, 100)
    bare = TestClient(client.app)
    assert bare.get("/releases/android/100.apk").status_code == 401
    assert bare.get("/releases/android/100.apk?token=wrong").status_code == 401
    assert bare.get(f"/releases/android/100.apk?token={TOKEN}").status_code == 200
    assert bare.get(f"/releases/android/latest?token={TOKEN}").status_code == 401
    assert bare.get(f"/projects?token={TOKEN}").status_code == 401
    assert bare.post("/releases/android", data={"build": "200", "version": "x"}).status_code == 401


def test_validation(client):
    assert post(client, 100).status_code == 200
    assert post(client, 100).status_code == 409             # not greater than latest
    assert post(client, 99).status_code == 409
    assert post(client, 101, data=b"not a zip").status_code == 400
    assert post(client, 101, data=b"").status_code == 400
    assert post(client, 101, sha256="0" * 64).status_code == 400
    assert post(client, 101, version=" ").status_code == 400
    assert post(client, 0).status_code == 400
    r = client.post("/releases/android", data={"build": "101", "version": "1"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert client.get("/releases/android/latest").json()["build"] == 100  # failures changed nothing


def test_keeps_last_three(client, env):
    for b in (1, 2, 3, 4, 5):
        assert post(client, b).status_code == 200
    folder = env.tmp / "releases" / "android"
    assert sorted(p.name for p in folder.glob("*.apk")) == ["party-3.apk", "party-4.apk", "party-5.apk"]
    assert client.get("/releases/android/2.apk").status_code == 404
    assert client.get("/releases/android/3.apk").status_code == 200


def test_patches(client, env):
    """The patch from each kept build rebuilds the new one exactly."""
    from party_server import apkpatch
    rnd = random.Random(1)
    base = b"PK\x03\x04" + rnd.randbytes(200_000)
    builds = {b: base[:b * 1000] + rnd.randbytes(500) + base[b * 1000:] for b in (1, 2, 3, 4)}
    for b, data in builds.items():
        rel = post(client, b, data).json()
    assert set(rel["patches"]) == {"3", "2"}
    for old, size in rel["patches"].items():
        r = client.get(f"/releases/android/{old}-4.patch")
        assert r.status_code == 200 and len(r.content) == size < 5000
        assert apkpatch.apply(builds[int(old)], r.content) == builds[4]
    folder = env.tmp / "releases" / "android"
    assert sorted(p.name for p in folder.glob("*.patch")) == [
        "party-1-3.patch", "party-2-3.patch", "party-2-4.patch", "party-3-4.patch"]
    assert client.get("/releases/android/1-4.patch").status_code == 404
    assert TestClient(client.app).get("/releases/android/3-4.patch").status_code == 401


def test_a_failed_patch_does_not_stop_publishing(client, monkeypatch):
    from party_server import releases
    post(client, 1)
    monkeypatch.setattr(releases, "PATCH_TIMEOUT", 0)
    r = post(client, 2)
    assert r.status_code == 200 and r.json()["patches"] == {}


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_publish_command(env, tmp_path, monkeypatch, capsys):
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(env.config()), host="127.0.0.1", port=port,
                                           log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        f = tmp_path / "app-release.apk"
        f.write_bytes(apk(9, 50_000))
        monkeypatch.setenv("PARTY_CONFIG", str(tmp_path / "none.toml"))
        monkeypatch.setenv("PARTY_HOST", "0.0.0.0")
        monkeypatch.setenv("PARTY_PORT", str(port))
        monkeypatch.setenv("PARTY_TOKEN", TOKEN)
        monkeypatch.delenv("PARTY_URL", raising=False)
        assert publish.main([str(f), "--version", "0.2.0", "--build", "42", "--notes", "Fixes"]) == 0
        assert "published build 42" in capsys.readouterr().out
        c = TestClient(server.config.app, headers={"Authorization": f"Bearer {TOKEN}"})
        rel = c.get("/releases/android/latest").json()
        assert (rel["build"], rel["version"], rel["notes"], rel["size"]) == (42, "0.2.0", "Fixes", 50_004)
        assert publish.main([str(f), "--version", "0.2.0", "--build", "41"]) == 1   # not newer
        assert "409" in capsys.readouterr().err
        assert publish.main([str(f), "--version", "0.3.0"]) == 0   # default build: Unix time
        assert c.get("/releases/android/latest").json()["build"] > 1_700_000_000
        monkeypatch.setenv("PARTY_TOKEN", "wrong")
        assert publish.main([str(f), "--version", "1"]) == 1
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_the_mac_feed_and_disk_images_need_no_token(client):
    """Sparkle sends no token; everything else still needs one."""
    from party_server import releases
    anon = TestClient(client.app)
    assert anon.get("/releases/mac/appcast.xml").status_code == 404
    folder = releases.mac_dir(client.app.state.party)
    folder.mkdir(parents=True)
    (folder / "Party-7.dmg").write_bytes(b"disk image")
    (folder / "appcast.xml").write_text("<rss/>")
    assert anon.get("/releases/mac/appcast.xml").text == "<rss/>"
    assert anon.get("/releases/mac/Party-7.dmg").content == b"disk image"
    assert anon.get("/releases/mac/Party-8.dmg").status_code == 404
    assert anon.get("/releases/android/latest").status_code == 401
