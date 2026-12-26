"""A model without room for an agent's work cannot be picked for a party, nor left over from the last one."""
import pytest

from party_server import gateway, models

SIZES = {"local:tiny": 32768, "local:big": 131072, "swarm:agents": None}


@pytest.fixture
def c(env, monkeypatch):
    monkeypatch.setattr(gateway, "_get", lambda url, timeout=4: {"models": [
        {"id": i, "label": i, "kind": "openai", **({"context": n} if n else {})} for i, n in SIZES.items()]})
    monkeypatch.setattr(gateway, "report", lambda *a, **k: None)
    gateway._cache.clear()
    c = env.client(gateway="http://gateway.test")
    c.project = c.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()["id"]
    yield c
    gateway._cache.clear()


def throw(c, **kw):
    return c.post("/parties", json={"goal": "G", "project_id": c.project, **kw})


@pytest.mark.parametrize("kw", [{"models": {"coordinator": "local:tiny"}}, {"models": {"checker": "gw:local:tiny"}},
                                {"pools": {"engineer": ["local:big", "local:tiny"]}}])
def test_too_small_is_refused_and_says_why(c, kw):
    r = throw(c, **kw)
    assert r.status_code == 400 and "local:tiny is too small for an agent: it holds 32k tokens, and an agent needs 64k" in r.json()["detail"]
    assert c.get("/parties").json() == []


def test_large_ones_and_those_of_no_known_size_do(c):
    assert throw(c, models={"coordinator": "local:big", "checker": "swarm:agents", "engineer": "claude:opus"}).status_code == 200


def test_a_running_party_cannot_be_moved_to_one(c):
    p = throw(c).json()
    assert c.patch(f"/parties/{p['id']}", json={"models": {"coordinator": "local:tiny"}}).status_code == 400


def test_the_last_partys_small_model_is_not_the_next_ones(env, c):
    p = throw(c, models={"coordinator": "local:big", "engineer": "local:big"}, pools={"researcher": ["local:big", "swarm:agents"]}).json()
    assert p["models"]["coordinator"] == "local:big"
    SIZES["local:big"] = 32768
    gateway._cache.clear()
    try:
        d = c.get("/parties/defaults").json()
        assert d["models"]["coordinator"] == "" == d["models"]["engineer"] and d["pools"] == {}
    finally:
        SIZES["local:big"] = 131072


def test_what_chats_run_on_has_to_do_as_well(c, env):
    c.patch("/settings", json={"chat_model": "local:tiny"})
    before = len(c.get("/projects").json())
    r = c.post("/parties", json={"goal": "Something new"})
    assert r.status_code == 400 and "too small" in r.json()["detail"] and len(c.get("/projects").json()) == before


def test_an_agent_of_your_own_and_a_model_added_here(c):
    assert c.post("/roster", json={"name": "Ada", "role": "engineer", "model": "local:tiny"}).status_code == 400
    assert c.post("/roster", json={"name": "Ada", "role": "engineer", "model": "local:big"}).status_code == 200
    mine = c.post("/models", json={"label": "Mine", "name": "m", "base_url": "http://127.0.0.1:9", "context": 40000}).json()
    r = throw(c, models={"verifier": mine["id"]})
    assert r.status_code == 400 and "Mine is too small for an agent: it holds 40k" in r.json()["detail"]
    assert models.AGENT_CONTEXT == 64_000
