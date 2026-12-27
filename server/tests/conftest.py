import json
import os
import time
from pathlib import Path

# The tests' files live in memory where there is such a place (Linux): each test makes a
# database, and waiting for a disk to sync it took 3 seconds a test.
if os.access("/dev/shm", os.W_OK):
    os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", "/dev/shm")

import pytest
from fastapi.testclient import TestClient

from party_server.app import create_app
from party_server.config import Config

FAKE = str(Path(__file__).with_name("fake_claude.py"))
TOKEN = "test-token"


class Env:
    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path
        self.db = str(tmp_path / "party.db")
        self.log = tmp_path / "claude.log"
        self.project_dir = tmp_path / "proj"
        (self.project_dir / "sub" / "deeper").mkdir(parents=True)
        monkeypatch.setenv("FAKE_CLAUDE_LOG", str(self.log))
        monkeypatch.setenv("FAKE_CLAUDE_LOCKS", str(tmp_path))
        monkeypatch.setenv("FAKE_CLAUDE_HOME", str(tmp_path / "claude"))
        monkeypatch.setenv("PARTY_DATA", str(tmp_path / "party-data"))   # never the real archive
        # Tests run by a party's own agent would hand its keys on to the fake ones.
        for k in ("PARTY_AGENT_URL", "PARTY_AGENT_ID", "PARTY_AGENT_ROLE", "PARTY_CHAT_ID", "PARTY_PROJECT_ID"):
            monkeypatch.delenv(k, raising=False)
        self.clients = []

    def config(self, **kw) -> Config:
        base = dict(token=TOKEN, db=self.db, claude_bin=FAKE, name="Test server", machine="testbox",
                    turn_timeout=30, allowed_paths=[str(self.tmp)], scan_interval=0,
                    claude_dir=str(self.tmp / "claude"))
        base.update(kw)
        return Config(**base)

    def client(self, **kw) -> TestClient:
        c = TestClient(create_app(self.config(**kw)), headers={"Authorization": f"Bearer {TOKEN}"})
        c.__enter__()
        self.clients.append(c)
        return c

    def runs(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text().splitlines() if l.strip()]

    def close(self):
        for c in self.clients:
            try:
                c.__exit__(None, None, None)
            except Exception:
                pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    yield e
    e.close()


@pytest.fixture
def client(env):
    return env.client()


@pytest.fixture
def project(client, env):
    r = client.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"})
    assert r.status_code == 200, r.text
    return r.json()


def wait_for(fn, timeout=10.0, every=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("timed out waiting")
