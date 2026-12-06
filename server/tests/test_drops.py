import logging
import os
import stat
import time

import pytest
from fastapi.testclient import TestClient

from party_server import drops as drops_mod
from party_server.app import create_app

from conftest import TOKEN

SECRET = "sk-test-NEVER-STORE-1234567890"


@pytest.fixture
def local(env):
    """A client calling from this machine (the CLI's case); `client` is the phone's."""
    c = TestClient(create_app(env.config()), headers={"Authorization": f"Bearer {TOKEN}"},
                   client=("127.0.0.1", 50000))
    c.__enter__()
    env.clients.append(c)
    return c


def same_server(env, local):
    """A second client on the same app, calling from elsewhere (the phone)."""
    c = TestClient(local.app, headers={"Authorization": f"Bearer {TOKEN}"},
                   client=("100.64.0.9", 50000))
    return c


def mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def ask(local, env, **kw):
    body = {"label": "OpenAI key", "dest": str(env.tmp / "out" / "key.txt"),
            "cwd": str(env.project_dir), "hint": "starts with sk-", "note": "Platform > Keys"}
    body.update(kw)
    r = local.post("/drops", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_text_drop_round_trip(local, env, project, caplog):
    caplog.set_level(logging.DEBUG)
    d = ask(local, env)
    assert d["status"] == "waiting" and d["project_id"] == project["id"] and d["kind"] == "text"
    assert d["hint"] == "starts with sk-" and d["dest"] == str(env.tmp / "out" / "key.txt")
    page = local.get(f"/projects/{project['id']}").json()
    assert [x["id"] for x in page["drops"]] == [d["id"]]
    assert page["project"]["drops_waiting"] == 1 and page["project"]["needs_you"]

    phone = same_server(env, local)
    r = phone.post(f"/drops/{d['id']}/deliver", json={"value": f"  {SECRET}\n"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "delivered" and out["size"] == len(SECRET) and out["delivered_at"]
    assert SECRET not in r.text
    dest = env.tmp / "out" / "key.txt"
    assert dest.read_text() == SECRET
    assert mode(dest) == 0o600 and mode(dest.parent) == 0o700
    assert local.get(f"/drops/{d['id']}").json()["status"] == "delivered"
    assert local.get(f"/projects/{project['id']}").json()["project"]["drops_waiting"] == 0

    # Never anywhere but dest: not the database, not a log line, not a stray temp file.
    for c in env.clients:
        c.__exit__(None, None, None)
    env.clients.clear()
    assert SECRET not in caplog.text
    hits = []
    for root, _, files in os.walk(env.tmp):
        for f in files:
            p = os.path.join(root, f)
            if p != str(dest) and SECRET.encode() in open(p, "rb").read():
                hits.append(p)
    assert hits == []


def test_file_drop_multipart_and_limit(local, env, monkeypatch):
    d = ask(local, env, kind="file", dest=str(env.tmp / "keys" / "AuthKey.p8"))
    blob = bytes(range(256)) * 10
    r = local.post(f"/drops/{d['id']}/deliver", files={"file": ("AuthKey.p8", blob)})
    assert r.status_code == 200, r.text
    assert (env.tmp / "keys" / "AuthKey.p8").read_bytes() == blob
    assert mode(env.tmp / "keys" / "AuthKey.p8") == 0o600

    monkeypatch.setattr(drops_mod, "FILE_MAX", 1000)
    d2 = ask(local, env, kind="file", dest=str(env.tmp / "keys" / "big.bin"))
    r = local.post(f"/drops/{d2['id']}/deliver", files={"file": ("big.bin", b"x" * 5000)})
    assert r.status_code == 413
    assert not (env.tmp / "keys" / "big.bin").exists()
    assert local.get(f"/drops/{d2['id']}").json()["status"] == "waiting"   # can try again
    r = local.post(f"/drops/{d2['id']}/deliver", json={"value": "x"})
    assert r.status_code == 415


def test_asking_is_local_only(client, env, project):
    r = client.post("/drops", json={"label": "x", "dest": str(env.tmp / "a")})
    assert r.status_code == 403


@pytest.mark.parametrize("dest", ["/etc/party-test", "~/../../etc/passwd", "relative.txt"])
def test_dest_outside_home_or_relative(local, env, dest):
    r = local.post("/drops", json={"label": "x", "dest": dest})
    assert r.status_code in (400, 403), r.text


def test_symlink_out_is_refused(local, env, tmp_path):
    os.symlink("/etc", env.tmp / "etc-link")
    r = local.post("/drops", json={"label": "x", "dest": str(env.tmp / "etc-link" / "x")})
    assert r.status_code == 403


def test_relative_dest_with_cwd_and_loose(local, env):
    d = ask(local, env, dest="key.txt", cwd=str(env.tmp))
    assert d["dest"] == str(env.tmp / "key.txt") and d["project_id"] is None
    assert [x["id"] for x in local.get("/drops?status=waiting&loose=1").json()] == [d["id"]]


def test_overwrite_rules(local, env):
    dest = env.tmp / "existing.env"
    dest.write_text("OLD=1\n")
    r = local.post("/drops", json={"label": "x", "dest": str(dest)})
    assert r.status_code == 409
    d = ask(local, env, dest=str(dest), overwrite=True)
    assert local.post(f"/drops/{d['id']}/deliver", json={"value": "NEW=2"}).status_code == 200
    assert dest.read_text() == "NEW=2"
    assert (env.tmp / "existing.env.bak").read_text() == "OLD=1\n"
    assert mode(env.tmp / "existing.env.bak") == 0o600

    # A file that appears after the ask is still not replaced.
    later = env.tmp / "later.txt"
    d = ask(local, env, dest=str(later))
    later.write_text("mine")
    assert local.post(f"/drops/{d['id']}/deliver", json={"value": "v"}).status_code == 409
    assert later.read_text() == "mine"


def test_dismiss_expiry_and_closed(local, env, monkeypatch):
    d = ask(local, env)
    assert local.post(f"/drops/{d['id']}/dismiss").json()["status"] == "dismissed"
    assert local.post(f"/drops/{d['id']}/dismiss").status_code == 409
    assert local.post(f"/drops/{d['id']}/deliver", json={"value": "v"}).status_code == 409

    d = ask(local, env, ttl=60)
    real = time.time
    monkeypatch.setattr(drops_mod.time, "time", lambda: real() + 120)
    assert local.get(f"/drops/{d['id']}").json()["status"] == "expired"
    assert local.post(f"/drops/{d['id']}/deliver", json={"value": "v"}).status_code == 410
    assert local.get("/drops/d_nope").status_code == 404


def test_empty_and_bad_values(local, env):
    d = ask(local, env)
    assert local.post(f"/drops/{d['id']}/deliver", json={"value": "   "}).status_code == 422
    r = local.post(f"/drops/{d['id']}/deliver", json={"value": 12345})
    assert r.status_code == 422 and "12345" not in r.text
    assert local.post("/drops", json={"label": "x", "kind": "blob",
                                      "dest": str(env.tmp / "q")}).status_code == 400
    assert local.post("/drops", json={"label": "x", "dest": str(env.tmp)}).status_code == 400


def test_restart_loses_drops(env):
    a = TestClient(create_app(env.config()), headers={"Authorization": f"Bearer {TOKEN}"},
                   client=("127.0.0.1", 1))
    with a:
        d = ask(a, env)
    b = TestClient(create_app(env.config()), headers={"Authorization": f"Bearer {TOKEN}"})
    with b:
        assert b.get(f"/drops/{d['id']}").status_code == 404
