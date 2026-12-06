import os

from fastapi.testclient import TestClient

from party_server import config as configmod
from party_server.app import create_app


def test_health_is_open(env):
    c = env.client()
    r = TestClient(c.app).get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "version": "0.1.0", "name": "Test server"}


def test_everything_else_needs_the_token(env):
    c = env.client()
    bare = TestClient(c.app)
    paths = [("get", "/projects"), ("post", "/projects"), ("get", "/settings"),
             ("patch", "/settings"), ("get", "/chats"), ("post", "/chats"),
             ("get", "/agents"), ("post", "/agents/hook"), ("post", "/cards"),
             ("get", "/cards/1"), ("get", "/cards/1/secret"), ("get", "/projects/p_x"),
             ("delete", "/agents/x"), ("post", "/chats/c_x/stop")]
    for method, path in paths:
        r = getattr(bare, method)(path)
        assert r.status_code == 401, (method, path, r.status_code)
        assert isinstance(r.json()["detail"], str)
    r = bare.get("/projects", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert c.get("/projects").status_code == 200


def test_validation_errors_are_one_string(client):
    r = client.post("/projects", json={"name": "x"})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and "path" in r.json()["detail"]


def test_config_generates_and_keeps_a_token(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("PARTY_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("PARTY_CONFIG", str(tmp_path / "server.toml"))
    said = []
    cfg = configmod.load(announce=said.append)
    assert cfg.token and len(cfg.token) > 20
    assert said and str(tmp_path / "token") in said[0]
    assert oct((tmp_path / "token").stat().st_mode & 0o777) == "0o600"
    again = configmod.load(announce=said.append)
    assert again.token == cfg.token and len(said) == 1
    assert cfg.port == 8140 and cfg.host == "127.0.0.1" and cfg.skip_permissions is False
    assert cfg.claude_bin == "claude" and cfg.permission_mode == "acceptEdits"


def test_config_file_then_env(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("PARTY_"):
            monkeypatch.delenv(k)
    (tmp_path / "server.toml").write_text(
        'port = 9000\ntoken = "from-file"\nskip_permissions = true\nname = "box"\n')
    monkeypatch.setenv("PARTY_CONFIG", str(tmp_path / "server.toml"))
    cfg = configmod.load()
    assert (cfg.port, cfg.token, cfg.skip_permissions, cfg.name) == (9000, "from-file", True, "box")
    monkeypatch.setenv("PARTY_PORT", "9100")
    monkeypatch.setenv("PARTY_SKIP_PERMISSIONS", "false")
    monkeypatch.setenv("PARTY_DB", str(tmp_path / "x.db"))
    cfg = configmod.load()
    assert (cfg.port, cfg.skip_permissions, cfg.db) == (9100, False, str(tmp_path / "x.db"))


def test_migrations_are_idempotent(env):
    env.client()
    env.client()  # a second start on the same database
