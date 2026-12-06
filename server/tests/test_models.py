import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import wait_for


def idle(c, chat_id):
    return wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(c.get(f"/chats/{chat_id}").json()))


@pytest.fixture
def upstream():
    """A server that speaks just enough of the Anthropic Messages API."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
            if self.path != "/v1/messages":
                code, out = 404, {"detail": "Not Found"}
            elif body["model"] != "qwen":
                code, out = 404, {"error": {"message": f"The model `{body['model']}` does not exist."}}
            else:
                code, out = 200, {"model": "qwen", "content": [{"type": "text", "text": "ok"}]}
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen
    srv.shutdown()


def test_builtins_and_crud(client):
    got = client.get("/models").json()["models"]
    assert [m["id"] for m in got] == ["", "opus", "sonnet", "haiku"] and all(m["builtin"] for m in got)

    r = client.post("/models", json={"label": "  Local  Qwen ", "name": "qwen", "api_key": "sk-secret",
                                     "base_url": "http://box:8002/v1/messages", "context": 120000})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["id"].startswith("m_") and m["label"] == "Local Qwen" and m["base_url"] == "http://box:8002"
    assert m["has_key"] and m["context"] == 120000 and m["max_output"] is None and not m["builtin"]
    assert "sk-secret" not in client.get("/models").text

    # A patch without the key keeps it; '' removes it; a sent null clears a limit.
    m = client.patch(f"/models/{m['id']}", json={"label": "Qwen", "context": None}).json()
    assert m["label"] == "Qwen" and m["has_key"] and m["context"] is None
    assert not client.patch(f"/models/{m['id']}", json={"api_key": ""}).json()["has_key"]

    for bad in ({"label": "", "name": "x"}, {"label": "x", "name": "two words"},
                {"label": "x", "name": "x", "base_url": "box:8002"},
                {"label": "x", "name": "x", "context": 5}):
        r = client.post("/models", json=bad)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), bad
    assert client.patch("/models/m_nope", json={"label": "x"}).status_code == 404

    client.patch("/settings", json={"chat_model": m["id"]})
    assert client.delete(f"/models/{m['id']}").status_code == 204
    assert client.get("/settings").json()["chat_model"] == ""
    assert len(client.get("/models").json()["models"]) == 4
    assert client.patch("/settings", json={"chat_model": m["id"]}).status_code == 400


def test_a_custom_server_gets_its_own_environment(client, env, project, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-the-servers-own")
    m = client.post("/models", json={"label": "Qwen", "name": "qwen", "base_url": "http://box:8002",
                                     "context": 120000, "max_output": 4000}).json()
    client.patch("/settings", json={"chat_model": m["id"]})
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert run["argv"][run["argv"].index("--model") + 1] == "qwen"
    assert run["env"] == {
        "ANTHROPIC_BASE_URL": "http://box:8002", "ANTHROPIC_AUTH_TOKEN": "none",
        "ANTHROPIC_MODEL": "qwen", "ANTHROPIC_SMALL_FAST_MODEL": "qwen",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "qwen", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "120000",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "4000"}

    # A chat can leave it: the plan's turn carries none of that, nor the server's own key.
    assert client.patch(f"/chats/{chat['id']}", json={"model": "opus"}).json()["model"] == "opus"
    client.post(f"/chats/{chat['id']}/messages", json={"text": "again"})
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert run["argv"][run["argv"].index("--model") + 1] == "opus" and run["env"] == {}


def test_a_plan_alias_is_passed_to_model(client, env, project):
    m = client.post("/models", json={"label": "Fable", "name": "claude-fable-5"}).json()
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi", "model": m["id"]}).json()
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert run["argv"][run["argv"].index("--model") + 1] == "claude-fable-5" and run["env"] == {}


def test_a_removed_model_fails_the_turn(client, env, project):
    m = client.post("/models", json={"label": "Qwen", "name": "qwen", "base_url": "http://box:8002"}).json()
    chat = client.post("/chats", json={"project_id": project["id"], "model": m["id"]}).json()
    client.delete(f"/models/{m['id']}")
    client.post(f"/chats/{chat['id']}/messages", json={"text": "hi"})
    got = idle(client, chat["id"])
    assert "was removed" in got["chat"]["error"] and env.runs() == []
    assert client.post("/chats", json={"project_id": project["id"], "model": m["id"]}).status_code == 400
    assert client.patch(f"/chats/{chat['id']}", json={"model": m["id"]}).status_code == 400


def test_test_asks_the_server(client, upstream):
    url, seen = upstream
    r = client.post("/models/test", json={"base_url": url + "/v1", "name": "qwen", "api_key": "k1"}).json()
    assert r == {"ok": True, "detail": "qwen answered"}
    assert seen[-1]["path"] == "/v1/messages" and seen[-1]["auth"] == "Bearer k1"

    r = client.post("/models/test", json={"base_url": url, "name": "other"}).json()
    assert not r["ok"] and "does not exist" in r["detail"]
    r = client.post("/models/test", json={"base_url": url + "/nope", "name": "qwen"}).json()
    assert not r["ok"] and "Anthropic Messages API" in r["detail"]
    r = client.post("/models/test", json={"base_url": "http://127.0.0.1:9", "name": "qwen"}).json()
    assert not r["ok"] and "could not reach" in r["detail"]

    # A saved model is tested with its stored key.
    m = client.post("/models", json={"label": "Q", "name": "qwen", "base_url": url, "api_key": "k2"}).json()
    assert client.post("/models/test", json={"id": m["id"]}).json()["ok"]
    assert seen[-1]["auth"] == "Bearer k2"
    assert client.post("/models/test", json={"name": "opus"}).json()["ok"]


def test_codex_and_gemini_run_in_their_own_cli_and_resume_only_there(client, env, project, monkeypatch, tmp_path):
    from party_server import models as m
    # A fake shim per plan: it records its argv and answers like claude -p.
    fake = tmp_path / "shims"
    fake.mkdir()
    for name in ("codex_shim.py", "agy_shim.py"):
        (fake / name).write_text(
            "import json, os, sys\n"
            "argv = sys.argv[1:]\n"
            "with open(os.environ['FAKE_CLAUDE_LOG'], 'a') as f: f.write(json.dumps({'shim': %r, 'argv': argv}) + '\\n')\n"
            "sid = argv[argv.index('--resume') + 1] if '--resume' in argv else %r\n"
            "print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': sid}))\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'ok', 'session_id': sid}))\n"
            % (name, name.split('_')[0] + "-session"))
    monkeypatch.setattr(m, "SHIMS", fake)
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi", "model": "codex:sol", "effort": "high"}).json()
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert run["shim"] == "codex_shim.py" and run["argv"][run["argv"].index("--model") + 1] == "sol"
    assert run["argv"][run["argv"].index("--effort") + 1] == "high" and "--resume" not in run["argv"]
    client.post(f"/chats/{chat['id']}/messages", json={"text": "again"})
    idle(client, chat["id"])
    assert env.runs()[-1]["argv"][env.runs()[-1]["argv"].index("--resume") + 1] == "codex-session"
    # To Gemini: a new session in Antigravity, not Codex's id.
    client.patch(f"/chats/{chat['id']}", json={"model": "gemini:pro"})
    client.post(f"/chats/{chat['id']}/messages", json={"text": "now you"})
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert run["shim"] == "agy_shim.py" and "--resume" not in run["argv"]
    # Back on Claude by the gateway's id: claude itself, --model opus, no stale resume.
    client.patch(f"/chats/{chat['id']}", json={"model": "claude:opus"})
    client.post(f"/chats/{chat['id']}/messages", json={"text": "and claude"})
    idle(client, chat["id"])
    run = env.runs()[-1]
    assert "shim" not in run and run["argv"][run["argv"].index("--model") + 1] == "opus" and "--resume" not in run["argv"]
    # The Claude app cannot open a session another CLI made.
    gem = client.post("/chats", json={"project_id": project["id"], "text": "hi", "model": "gemini:flash"}).json()
    idle(client, gem["id"])
    assert client.post(f"/chats/{gem['id']}/open-in-claude").status_code == 400


def test_in_use_names_loops_and_chats_for_the_gateway(env):
    c = env.client()
    p = c.post("/projects", json={"path": str(env.project_dir)}).json()
    assert c.get("/models/in-use?id=local:qwen").json()["used"] == ""
    c.post(f"/projects/{p['id']}/loops", json={"name": "Watch", "model": "gw:local:qwen"})
    assert c.get("/models/in-use?id=local:qwen").json()["used"] == "1 loop"
