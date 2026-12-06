import pytest

from party_server import gateway
from test_models import idle

GW = "http://gateway.test"
LISTED = {"models": [
    {"id": "role:smart", "label": "Smart", "provider": "role", "kind": "openai"},
    {"id": "claude:opus", "label": "Opus", "provider": "claude", "kind": "cli"},
    {"id": "local:qwen", "label": "Local (Qwen)", "provider": "local", "kind": "openai",
     "context": 32768, "max_output": 4000},
]}


@pytest.fixture
def gw(env, monkeypatch):
    """A Party server with a gateway set. `state.up` False is the gateway being down."""
    class State:
        up = True
        reports = []

    def get(url, timeout=4):
        if not State.up:
            raise OSError("down")
        assert url == GW + "/models"
        return LISTED

    def report(gateway_url, model, result, secs, tag=""):
        State.reports.append({"gateway": gateway_url, "model": model, "tag": tag,
                              "usage": (result or {}).get("usage")})

    gateway._cache.clear()
    monkeypatch.setattr(gateway, "_get", get)
    monkeypatch.setattr(gateway, "report", report)
    State.client = env.client(gateway=GW)
    State.reports.clear()
    yield State
    gateway._cache.clear()


@pytest.fixture
def gw_project(gw, env):
    return gw.client.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"}).json()


def test_with_no_gateway_nothing_changes(client, env, project):
    assert [m["id"] for m in client.get("/models").json()["models"]] == ["", "opus", "sonnet", "haiku"]
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    idle(client, chat["id"])  # and nothing is reported anywhere (gateway.report would raise on a bad URL)


def test_the_gateways_local_models_are_offered(gw):
    rows = gw.client.get("/models").json()["models"]
    assert [m["id"] for m in rows] == ["", "opus", "sonnet", "haiku", "gw:role:smart", "gw:local:qwen"]
    mine = rows[-1]
    assert mine["label"] == "Local (Qwen)" and mine["builtin"] and mine["gateway"]
    assert mine["base_url"] == GW + "/anthropic/party/local:qwen" and mine["context"] == 32768


def test_a_turn_on_one_runs_through_the_gateways_door_and_is_not_reported_twice(gw, gw_project, env):
    c = gw.client
    chat = c.post("/chats", json={"project_id": gw_project["id"], "text": "hi", "model": "gw:local:qwen"}).json()
    idle(c, chat["id"])
    run = env.runs()[-1]
    assert run["argv"][run["argv"].index("--model") + 1] == "local:qwen"
    assert run["env"] == {
        "ANTHROPIC_BASE_URL": GW + "/anthropic/party/local:qwen", "ANTHROPIC_AUTH_TOKEN": "none",
        "ANTHROPIC_MODEL": "local:qwen", "ANTHROPIC_SMALL_FAST_MODEL": "local:qwen",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "local:qwen", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "32768",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "4000"}
    assert gw.reports == []  # the gateway counted its own calls


def test_a_turn_on_the_plan_or_on_a_server_added_here_is_reported(gw, gw_project):
    c = gw.client
    chat = c.post("/chats", json={"project_id": gw_project["id"], "text": "hi", "model": "opus"}).json()
    idle(c, chat["id"])
    m = c.post("/models", json={"label": "Mine", "name": "mine", "base_url": "http://box:8002"}).json()
    c.patch(f"/chats/{chat['id']}", json={"model": m["id"]})
    c.post(f"/chats/{chat['id']}/messages", json={"text": "again"})
    idle(c, chat["id"])
    assert [(r["gateway"], r["model"], r["tag"]) for r in gw.reports] == [(GW, "opus", "Proj"), (GW, "mine", "Proj")]
    assert gw.reports[0]["usage"]["output_tokens"] == 7


def test_with_the_gateway_down_its_model_fails_the_turn_and_never_falls_back(gw, gw_project, env):
    c = gw.client
    chat = c.post("/chats", json={"project_id": gw_project["id"], "model": "gw:local:qwen"}).json()
    gw.up = False
    gateway._cache.clear()
    assert [m["id"] for m in c.get("/models").json()["models"]] == ["", "opus", "sonnet", "haiku"]
    c.post(f"/chats/{chat['id']}/messages", json={"text": "hi"})
    got = idle(c, chat["id"])
    assert "gateway" in got["chat"]["error"] and env.runs() == []
    gw.up = True
    chat2 = c.post("/chats", json={"project_id": gw_project["id"], "model": "gw:local:gone"}).json()
    c.post(f"/chats/{chat2['id']}/messages", json={"text": "hi"})
    assert "not on the gateway's list" in idle(c, chat2["id"])["chat"]["error"] and env.runs() == []


def test_a_report_names_plan_models_as_the_gateway_does(monkeypatch):
    sent = []

    class Sync:
        def __init__(self, target, daemon): self.target = target
        def start(self): self.target()

    class Reply:
        def close(self): pass

    def urlopen(req, timeout):
        import json
        sent.append((req.full_url, json.loads(req.data)))
        return Reply()

    monkeypatch.setattr(gateway.threading, "Thread", Sync)
    monkeypatch.setattr(gateway.urllib.request, "urlopen", urlopen)
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 100, "output_tokens": 7}
    gateway.report(GW, "", {"usage": usage}, 12.34, "Proj")
    gateway.report(GW, "sonnet", {"usage": usage, "is_error": True}, 1, "")
    gateway.report(GW, "opus", {"result": "no usage"}, 1)
    gateway.report("", "opus", {"usage": usage}, 1)
    assert sent[0] == (GW + "/usage/report", {"app": "party", "model": "claude", "tag": "Proj", "prompt_tokens": 115,
                                              "completion_tokens": 7, "cached_tokens": 100, "secs": 12.3, "status": "ok"})
    assert (sent[1][1]["model"], sent[1][1]["status"], sent[1][1]["tag"]) == ("claude:sonnet", "error", None)
    assert len(sent) == 2


def test_back_on_claude_after_a_local_model_names_the_model(gw, gw_project, env):
    """A resumed session with no --model runs on its last turn's model: back on Claude
    after a local one, Claude Code asked Anthropic for "local:qwen" (2026-12-05)."""
    c = gw.client
    chat = c.post("/chats", json={"project_id": gw_project["id"], "text": "hi", "model": "gw:local:qwen"}).json()
    idle(c, chat["id"])
    c.patch(f"/chats/{chat['id']}", json={"model": "claude"})
    c.post(f"/chats/{chat['id']}/messages", json={"text": "now claude"})
    idle(c, chat["id"])
    run = env.runs()[-1]
    assert "--resume" in run["argv"] and run["argv"][run["argv"].index("--model") + 1] == "default"
    assert run["env"] == {}
