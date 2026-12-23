import asyncio
import ipaddress
import json
import time

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

import party_connector as pc

NAMES = ["Orbit", "Orbit Fit", "Lantern", "Photo Vault", "Sam's Recipes", "PetPal", "Alpha · 2× Test Rig",
         "Beta · Test Rig"]
PROJECTS = [{"id": f"p_{i}", "name": n, "path": f"/x/{n.lower().replace(' ', '_')}", "last_active": time.time(),
             "busy": False, "working": 0, "needs_you": False} for i, n in enumerate(NAMES)]


def chat(**kw):
    return {"id": "c_1", "project_id": "p_2", "title": "t", "busy": False, "error": "", "last_text": "ok",
            "updated_at": time.time(), **kw}


@pytest.fixture
def calls(monkeypatch):
    """Party, faked: every request is kept, and `answers` maps "METHOD /path" to a reply."""
    seen, answers = [], {"GET /projects": PROJECTS, "POST /chats": chat(busy=True)}

    def handle(req):
        seen.append((req.method, req.url.path, json.loads(req.content) if req.content else None))
        key = f"{req.method} {req.url.path}"
        return httpx.Response(200, json=answers[key]) if key in answers else httpx.Response(404, json={"detail": "no"})

    monkeypatch.setattr(pc, "client", httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="http://p"))
    seen_and = type("Calls", (), {"seen": seen, "answers": answers})
    return seen_and


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("said,names", [
    ("orbit", ["Orbit"]), ("Orbit Fit", ["Orbit Fit"]), ("the Lantern app", ["Lantern"]),
    ("vault", ["Photo Vault"]), ("sams recipes", ["Sam's Recipes"]), ("pet pal", ["PetPal"]),
    ("rig", ["Alpha · 2× Test Rig", "Beta · Test Rig"]), ("banana", []), ("the app", []), ("", []),
])
def test_match(said, names):
    assert [p["name"] for p in pc.match(PROJECTS, said)] == names


def test_send_starts_a_chat(calls):
    out = run(pc.send_instruction("Fix the lag", project="lantern"))
    assert out["sent_to"] == "Lantern"
    assert calls.seen[-1] == ("POST", "/chats", {"project_id": "p_2", "text": "Fix the lag"})


@pytest.mark.parametrize("project", ["", "rig", "banana"])
def test_an_unclear_project_sends_nothing(calls, project):
    with pytest.raises(ToolError, match="Nothing was sent"):
        run(pc.send_instruction("Fix it", project=project))
    assert not [c for c in calls.seen if c[0] == "POST"]


def test_follow_up_goes_to_the_same_chat(calls):
    calls.answers["GET /chats/c_1"] = {"chat": chat(busy=True), "messages": [], "steps": []}
    calls.answers["POST /chats/c_1/messages"] = {}
    assert run(pc.send_instruction("Also this", chat_id="c_1"))["queued"] is True
    with pytest.raises(ToolError, match="belongs to Lantern"):
        run(pc.send_instruction("Also this", project="Orbit", chat_id="c_1"))


def row(id, label, short="", **kw):
    return {"id": id, "label": label, "short": short, "provider": id.split(":")[0], **kw}


LISTED = [row("role:smart", "GLM · the smart role", "GLM"), row("claude", "Claude plan (default)", "Claude"),
          row("claude:opus", "Opus (latest)", "Opus"), row("claude:sonnet", "Sonnet (latest)", "Sonnet"),
          row("local", "Local (GLM, all Sparks)", "GLM"), row("local:qwen", "Local (Qwen4 35B)", "Qwen"),
          row("local:qwen38", "Local (Qwen 3.8 Flash)", "Qwen 3.8", unavailable="Not being served"),
          row("gemini:pro", "Gemini Pro · Antigravity", "Gemini Pro"),
          row("gemini:flash", "Gemini Flash · Antigravity", "Gemini Flash"),
          row("codex:sol", "GPT Sol · Codex", "Sol")]


@pytest.fixture
def models(calls, monkeypatch):
    """`calls` with a gateway behind it. `gw.up` False is the gateway being down."""
    calls.answers["GET /models"] = {"gateway": "http://gw", "models": [
        {"id": "", "label": "Claude Code default", "builtin": True}, {"id": "opus", "label": "Opus", "builtin": True},
        {"id": "gw:local", "label": "Local", "builtin": True, "gateway": True},
        {"id": "m_1", "label": "My Box", "builtin": False}]}
    calls.answers["GET /settings"] = {"chat_model": ""}
    calls.up = True

    def gateway(req):
        assert str(req.url) == "http://gw/models" and "authorization" not in req.headers
        return httpx.Response(200, json={"models": LISTED}) if calls.up else httpx.Response(502)
    real = httpx.AsyncClient
    monkeypatch.setattr(pc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(gateway), **kw))
    return calls


def test_the_models_are_the_pickers(models):
    out = run(pc.list_models())
    assert [m["model"] for m in out["models"]] == [m["id"] for m in LISTED[1:]] + ["m_1"]
    assert out["default"] == "Claude plan (default)" and "note" not in out
    assert [m["model"] for m in out["models"] if m.get("unavailable")] == ["local:qwen38"]
    models.up = False
    out = run(pc.list_models())
    assert [m["model"] for m in out["models"]] == ["claude", "opus", "m_1"] and out["note"]


@pytest.mark.parametrize("said,id", [
    ("Sonnet", "claude:sonnet"), ("the latest Opus model", "claude:opus"), ("claude opus", "claude:opus"),
    ("GLM", "local"), ("qwen", "local:qwen"), ("GPT Sol", "codex:sol"), ("gemini flash", "gemini:flash"),
    ("local:qwen", "local:qwen"), ("my box", "m_1"), ("default", ""),
])
def test_a_named_model_is_the_one_used(models, said, id):
    assert "model" in run(pc.send_instruction("Fix it", project="lantern", model=said))
    assert models.seen[-1] == ("POST", "/chats", {"project_id": "p_2", "text": "Fix it", "model": id})


@pytest.mark.parametrize("said", ["Gemini", "banana", "Opus 4", "qwen 3.8", "the model"])
def test_an_unclear_model_sends_nothing(models, said):
    for call in (pc.send_instruction("Fix it", project="lantern", model=said), pc.create_project("A timer", model=said)):
        with pytest.raises(ToolError, match="Nothing was sent"):
            run(call)
    assert not [c for c in models.seen if c[0] == "POST"]


def test_a_follow_up_can_change_the_model(models):
    models.answers["GET /chats/c_1"] = {"chat": chat(model="claude:opus"), "messages": [], "steps": []}
    models.answers["PATCH /chats/c_1"] = {}
    models.answers["POST /chats/c_1/messages"] = {}
    run(pc.send_instruction("Go on", chat_id="c_1", model="sonnet"))
    assert [c[2] for c in models.seen[-2:]] == [{"model": "claude:sonnet"}, {"text": "Go on"}]
    del models.answers["POST /chats/c_1/messages"]      # refused: the chat is left as it was
    with pytest.raises(ToolError, match="refused"):
        run(pc.send_instruction("Go on", chat_id="c_1", model="sonnet"))
    assert models.seen[-1] == ("PATCH", "/chats/c_1", {"model": "claude:opus"})


def test_a_new_project_can_be_built_on_a_model(models):
    models.answers["POST /new-app"] = {"project": {"id": "p_9", "name": "T", "path": "/x/t"}, "chat": chat(id="c_9")}
    assert run(pc.create_project("A timer", model="sonnet"))["model"] == "Sonnet (latest)"
    assert models.seen[-1][2] == {"text": "A timer", "model": "claude:sonnet"}


def test_a_new_project_is_made_by_the_widgets_route(calls):
    calls.answers["POST /new-app"] = {"project": {"id": "p_9", "name": "Lap Dog", "path": "/x/lap-dog"},
                                      "chat": chat(id="c_9", project_id="p_9", busy=True)}
    out = run(pc.create_project(" A stopwatch called Lap Dog "))
    assert out == {"created": "Lap Dog", "folder": "lap-dog", "chat_id": "c_9"}
    assert calls.seen == [("POST", "/new-app", {"text": "A stopwatch called Lap Dog"})]
    assert "create_project" in [t.name for t in run(pc.server.list_tools())]


@pytest.mark.parametrize("request_", ["  ", "x" * (pc.TEXT_MAX + 1)])
def test_a_bad_request_makes_nothing(calls, request_):
    with pytest.raises(ToolError, match="Nothing was made"):
        run(pc.create_project(request_))
    assert calls.seen == []


def test_no_answer_does_not_invite_a_second_project(monkeypatch):
    def slow(req):
        raise httpx.ReadTimeout("slow")
    monkeypatch.setattr(pc, "client", httpx.AsyncClient(transport=httpx.MockTransport(slow), base_url="http://p"))
    with pytest.raises(ToolError, match="may still have been made"):
        run(pc.create_project("A stopwatch"))


def test_a_chat_id_cannot_reach_another_path(calls):
    for bad in ("../projects", "c_1/stop", "c_1?x=1"):
        with pytest.raises(ToolError, match="No such chat"):
            run(pc.check_status(chat_id=bad))
    assert ("GET", "/projects", None) in calls.seen and len({c[1] for c in calls.seen}) == 1


def test_a_chats_question_is_shown_and_answered(calls):
    asked = {"id": 9, "role": "assistant", "text": "", "questions": [
        {"question": "Which?", "options": [{"label": "A"}, {"label": "B"}]}]}
    calls.answers["GET /chats/c_1"] = {"chat": chat(), "messages": [asked], "steps": []}
    calls.answers["POST /chats/c_1/messages"] = {}
    assert run(pc.check_status(chat_id="c_1"))["state"] == "needs an answer"
    run(pc.answer_question(["A"], chat_id="c_1"))
    assert calls.seen[-1][2] == {"text": "A", "answer_to": 9, "answers": {"Which?": "A"}}
    with pytest.raises(ToolError, match="1 questions and 2 answers"):
        run(pc.answer_question(["A", "B"], chat_id="c_1"))


def test_a_request_is_answered_in_its_types(calls):
    req = {"id": "r_1", "title": "T", "status": "open", "questions": [
        {"id": "q1", "label": "Go?", "type": "yes_no", "optional": False},
        {"id": "q2", "label": "Pick", "type": "choice", "options": ["Red one", "Blue"], "optional": False},
        {"id": "q3", "label": "Many", "type": "multi", "options": ["X", "Y"], "optional": True},
        {"id": "q4", "label": "How many", "type": "number", "optional": False}]}
    calls.answers["GET /projects/p_2"] = {"requests": [req]}
    calls.answers["POST /projects/p_2/requests/r_1/answer"] = {}
    run(pc.answer_question(["Yes", "red one", "x, y", "3"], project="Lantern", request_id="r_1"))
    assert calls.seen[-1][2] == {"answers": {"q1": True, "q2": "Red one", "q3": ["X", "Y"], "q4": 3}}
    with pytest.raises(ToolError, match="takes yes or no"):
        run(pc.answer_question(["maybe", "blue", "", "3"], project="Lantern", request_id="r_1"))


def door(headers, allowed=()):
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = pc.Door(inner, "t" * 40, [ipaddress.ip_network(n) for n in allowed])

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://x") as c:
            return (await c.post("/mcp", headers=headers)).status_code
    return run(go())


def test_door():
    good = {"Authorization": "Bearer " + "t" * 40}
    assert door({}) == 401
    assert door({"Authorization": "Bearer wrong"}) == 401
    assert door(good) == 200
    assert door({"Authorization": "t" * 40}) == 200
    assert door({"X-API-Key": "t" * 40}) == 200
    net = ["160.79.104.0/21"]
    assert door(good, net) == 403
    assert door({**good, "CF-Connecting-IP": "1.2.3.4"}, net) == 403
    assert door({**good, "CF-Connecting-IP": "160.79.106.9"}, net) == 200
    assert door({"CF-Connecting-IP": "160.79.106.9"}, net) == 401
