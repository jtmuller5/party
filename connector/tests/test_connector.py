import asyncio
import ipaddress
import json
import time
from datetime import date, datetime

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
    seen, answers = [], {"GET /projects": PROJECTS, "POST /chats": chat(busy=True), "GET /party-questions": []}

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
    for call in (pc.send_instruction("Fix it", project="lantern", model=said), pc.create_project("A timer", True, model=said),
                 pc.create_project("A site", False, model=said)):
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
    models.answers["POST /new-app"] = {"project": {"id": "p_9", "name": "T", "path": "/x/t"},
                                       "chat": chat(id="c_9", model="claude:sonnet")}
    out = run(pc.create_project("A timer", True, model="sonnet"))
    assert out["model"] == "Sonnet (latest)" and "warning" not in out
    assert models.seen[-1][2] == {"text": "A timer", "model": "claude:sonnet"}
    models.answers["POST /new-app"]["chat"]["model"] = ""      # a server that ignored it
    assert "default model" in run(pc.create_project("A timer", True, model="sonnet"))["warning"]


def test_a_new_project_is_made_by_the_widgets_route(calls):
    calls.answers["POST /new-app"] = {"project": {"id": "p_9", "name": "Lap Dog", "path": "/x/lap-dog"},
                                      "chat": chat(id="c_9", project_id="p_9", busy=True)}
    out = run(pc.create_project(" A stopwatch called Lap Dog ", True))
    assert out == {"created": "Lap Dog", "folder": "lap-dog", "chat_id": "c_9"}
    assert calls.seen == [("POST", "/new-app", {"text": "A stopwatch called Lap Dog"})]
    assert "create_project" in [t.name for t in run(pc.server.list_tools())]


def test_a_project_that_is_not_a_phone_app(models):
    with pytest.raises(ToolError, match="Nothing was made.*restart"):      # an older server: 404
        run(pc.create_project("A site called Tide Log", False))
    models.answers["POST /new-project"] = {"project": {"id": "p_9", "name": "Tide Log", "path": "/x/tide-log"},
                                           "chat": chat(id="c_9", model="claude:sonnet")}
    out = run(pc.create_project("A site called Tide Log", False, model="sonnet"))
    assert out["created"] == "Tide Log" and "warning" not in out
    assert models.seen[-1] == ("POST", "/new-project", {"text": "A site called Tide Log", "model": "claude:sonnet"})
    assert not [c for c in models.seen if c[1] == "/new-app"]


def test_the_kind_of_project_must_be_said():
    tool = next(t for t in run(pc.server.list_tools()) if t.name == "create_project")
    schema = tool.model_dump(by_alias=True)["inputSchema"]
    assert schema["properties"]["mobile_app"]["type"] == "boolean" and "mobile_app" in schema["required"]


@pytest.mark.parametrize("request_", ["  ", "x" * (pc.TEXT_MAX + 1)])
@pytest.mark.parametrize("mobile", [True, False])
def test_a_bad_request_makes_nothing(calls, request_, mobile):
    with pytest.raises(ToolError, match="Nothing was made"):
        run(pc.create_project(request_, mobile))
    assert calls.seen == []


@pytest.mark.parametrize("mobile", [True, False])
def test_no_answer_does_not_invite_a_second_project(monkeypatch, mobile):
    def slow(req):
        raise httpx.ReadTimeout("slow")
    monkeypatch.setattr(pc, "client", httpx.AsyncClient(transport=httpx.MockTransport(slow), base_url="http://p"))
    with pytest.raises(ToolError, match="may still have been made"):
        run(pc.create_project("A stopwatch", mobile))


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


def request(id, **kw):
    return {"id": id, "title": f"Title {id}", "status": "open", "questions": [{"id": "q1", "label": "Go?", "type": "yes_no"}], **kw}


@pytest.fixture
def asking(calls):
    """Lantern has two open requests and one deferred, PetPal one open."""
    until = datetime(2027, 1, 4).timestamp()
    counts = {"p_2": (2, 1), "p_5": (1, 0)}
    calls.answers["GET /projects"] = [
        {**p, "requests_open": counts.get(p["id"], (0, 0))[0], "requests_deferred": counts.get(p["id"], (0, 0))[1],
         "needs_you": p["id"] in counts} for p in PROJECTS]
    calls.answers["GET /projects/p_2"] = {"requests": [request("r_1"), request("r_2"), request("r_9", status="answered")],
                                          "deferred": [request("r_3", deferred_until=until)]}
    calls.answers["GET /projects/p_5"] = {"requests": [request("r_5")], "deferred": []}
    calls.answers["GET /chats"] = []
    for p, r in (("p_2", "r_1"), ("p_2", "r_2"), ("p_2", "r_3"), ("p_5", "r_5")):
        for action in ("defer", "undefer"):
            calls.answers[f"POST /projects/{p}/requests/{r}/{action}"] = {}
    calls.posts = lambda: [(path, body) for method, path, body in calls.seen if method == "POST"]
    return calls


def test_deferred_requests_are_shown_only_when_asked_for(asking):
    out = run(pc.check_status())
    assert [(r["project"], r["request_id"]) for r in out["open_requests"]] == [("Lantern", "r_1"), ("Lantern", "r_2"), ("PetPal", "r_5")]
    assert "r_3" not in json.dumps(out) and "deferred" not in json.dumps(out)
    out = run(pc.check_status(include_deferred=True))
    assert [(r["project"], r["request_id"], r["deferred_until"]) for r in out["deferred_requests"]] == [
        ("Lantern", "r_3", "Monday 2027-01-04")]
    assert "deferred" not in json.dumps(run(pc.check_status(project="lantern")))
    assert len(run(pc.check_status(project="lantern", include_deferred=True))["deferred_requests"]) == 1
    assert "deferred" not in json.dumps(run(pc.list_projects()))
    assert [p["name"] for p in run(pc.list_projects(include_deferred=True))["projects"] if p.get("deferred_requests")] == ["Lantern"]


def test_defer_and_bring_back(asking):
    day = {"until": pc.spoken_day("next week").isoformat()}
    out = run(pc.defer_requests("next week", ["r_1", "r_5", "r_1"]))
    assert asking.posts() == [("/projects/p_2/requests/r_1/defer", day), ("/projects/p_5/requests/r_5/defer", day)]
    assert out["deferred_until"] == f"Monday {day['until']}" and [r["title"] for r in out["requests"]] == ["Title r_1", "Title r_5"]
    asking.seen.clear()
    run(pc.defer_requests("next month", project="lantern"))        # the open ones, not the deferred
    assert [p for p, _ in asking.posts()] == ["/projects/p_2/requests/r_1/defer", "/projects/p_2/requests/r_2/defer"]
    asking.seen.clear()
    run(pc.undefer_requests(project="lantern"))
    run(pc.undefer_requests(["r_3"]))
    assert asking.posts() == [("/projects/p_2/requests/r_3/undefer", None)] * 2


def test_an_unclear_defer_changes_nothing(asking):
    for call, error in [(pc.defer_requests("next week"), "Give request_ids"), (pc.undefer_requests(), "Give request_ids"),
                        (pc.defer_requests("next week", ["r_1", "r_9"]), "No open request with the id r_9"),
                        (pc.defer_requests("whenever", ["r_1"]), "YYYY-MM-DD"),
                        (pc.undefer_requests(project="petpal"), "no deferred requests")]:
        with pytest.raises(ToolError, match=error):
            run(call)
    asking.answers["GET /projects"] = PROJECTS                     # a server older than this
    with pytest.raises(ToolError, match="restart"):
        run(pc.defer_requests("next week", ["r_1"]))
    assert asking.posts() == []


def test_a_half_done_defer_says_so(asking):
    del asking.answers["POST /projects/p_2/requests/r_2/defer"]
    out = run(pc.defer_requests("tomorrow", project="lantern"))
    assert [r["request_id"] for r in out["requests"]] == ["r_1"] and out["failed"][0]["title"] == "Title r_2"


@pytest.mark.parametrize("said,day", [
    ("tomorrow", "2026-12-23"), ("until next week", "2026-12-28"), ("Next month", "2027-01-01"), ("friday", "2026-12-25"),
    ("Tuesday", "2026-12-29"), ("next Friday", "2027-01-01"), ("this friday", "2026-12-25"), ("3 days", "2026-12-25"),
    ("in two weeks", "2027-01-05"), ("a week from now", "2026-12-29"), ("a couple of weeks", "2027-01-05"),
    ("a month", "2027-01-22"), ("two months", "2027-02-22"), ("next year", "2027-01-01"), ("2027-01-10", "2027-01-10")])
def test_a_spoken_day(said, day):
    assert pc.spoken_day(said, date(2026, 12, 22)).isoformat() == day     # a Tuesday


def test_days_at_the_edges():
    assert pc.spoken_day("next week", date(2026, 12, 28)) == date(2027, 1, 4)      # said on a Monday
    assert pc.spoken_day("next week", date(2026, 12, 27)) == date(2026, 12, 28)    # said on a Sunday
    assert pc.spoken_day("a month", date(2027, 1, 31)) == date(2027, 2, 28)
    for bad in ("today", "", "someday", "2026-12-22", "2020-01-01", "2027-02-30", "0 days", "banana weeks"):
        with pytest.raises(ToolError, match="Nothing was deferred"):
            pc.spoken_day(bad, date(2026, 12, 22))


CHOICES = [{"kind": k, "model": m, "label": l} for k, m, l in [
    ("claude", "opus", "Opus (latest)"), ("claude", "sonnet", "Sonnet (latest)"),
    ("codex", "sol", "GPT Sol · Codex"), ("codex", "astra", "GPT Astra · Codex"),
    ("antigravity", "pro", "Gemini Pro · Antigravity"), ("antigravity", "flash", "Gemini Flash · Antigravity"),
    ("gateway", "local", "Local (GLM, all Sparks)"), ("gateway", "local:qwen", "Local (Qwen4 35B)")]]
OPTIONS = {"competitors": CHOICES, "games": [],
           "judges": [{"model": "opus", "label": "Opus (latest)"}, {"model": "fable", "label": "Fable (latest)"},
                      {"model": "human", "label": "Me (I'll rank them)"}],
           "defaults": {"judge": "fable", "rounds": 3, "target": 9.0, "minutes": 60}}
TANKS = {"name": "tanks", "title": "Tanks", "summary": "", "max_players": 8}
CHESS = {"name": "chess", "title": "Chess", "summary": "", "max_players": 2}


@pytest.fixture
def arena(calls):
    """Lantern has two games and Orbit has none; the other projects do not answer."""
    calls.answers["GET /projects/p_0/competitions-options"] = OPTIONS
    calls.answers["GET /projects/p_2/competitions-options"] = {**OPTIONS, "games": [TANKS, CHESS]}
    for p in ("p_0", "p_2"):
        calls.answers[f"POST /projects/{p}/competitions"] = {"slug": "s", "setup_chat": "c_5" if p == "p_0" else None}
    return calls


def kinds(picked):
    return [c["model"] for c in picked]


@pytest.mark.parametrize("said,model", [
    ("Opus", "opus"), ("claude sonnet", "sonnet"), ("GPT Sol", "sol"), ("OpenAI Astra", "astra"),
    ("Gemini Pro", "pro"), ("google flash", "flash"), ("qwen", "local:qwen"), ("local", "local"), ("GLM", "local")])
def test_a_spoken_model(said, model):
    assert pc.pick_model(CHOICES, said)["model"] == model


@pytest.mark.parametrize("said,error", [("gemini", "could be: Gemini Pro.*Gemini Flash"), ("claude", "could be"),
                                        ("llama", "No competitor called"), ("", "No competitor called"),
                                        ("opus 4", "No competitor called")])
def test_an_unclear_model_starts_nothing(said, error):
    with pytest.raises(ToolError, match=error + ".*Nothing was started"):
        pc.pick_model(CHOICES, said)


def test_lineup():
    assert kinds(pc.lineup(CHOICES, ["opus", "opus"], 0, 4)) == ["opus", "opus"]
    assert kinds(pc.lineup(CHOICES, ["opus", "sonnet"], 5, 4)) == ["opus", "sonnet", "opus", "sonnet", "opus"]
    assert kinds(pc.lineup(CHOICES, [], 0, 4)) == ["opus", "sol", "pro", "local"]
    assert kinds(pc.lineup(CHOICES, [], 5, 4)) == ["opus", "sol", "pro", "local", "sonnet"]
    assert len(pc.lineup(CHOICES, [], 12, 4)) == 12
    for said, n in ((["opus"], 0), (["opus", "sonnet", "sol"], 2)):
        with pytest.raises(ToolError, match="Nothing was started"):
            pc.lineup(CHOICES, said, n, 4)


def test_a_bracket_from_one_sentence(arena):
    out = run(pc.start_bracket(game="tank", competitors=["opus", "sonnet"], best_of=5))
    assert (out["project"], out["game"], out["competitors"]) == ("Lantern", "Tanks", ["Opus (latest)", "Sonnet (latest)"])
    assert arena.seen[-1] == ("POST", "/projects/p_2/competitions", {
        "title": "Tanks bracket", "build": "", "judge_by": "", "judge": "fable", "rounds": 1, "target": 10,
        "minutes": 60, "format": "bracket", "game": "tanks", "best_of": 5, "review_minutes": 30, "auto_start": True,
        "competitors": [{"kind": "claude", "model": "opus"}, {"kind": "claude", "model": "sonnet"}]})


def test_an_arena_finds_the_only_free_for_all(arena):
    out = run(pc.start_arena(how_many=6))
    body = arena.seen[-1][2]
    assert out["game"] == "Tanks" and len(body["competitors"]) == 6
    assert (body["format"], body["rounds"], body["games_per_round"]) == ("arena", 3, 4)


@pytest.mark.parametrize("call,error", [
    (lambda: pc.start_bracket(), "Which game.*Tanks in Lantern, Chess in Lantern"),
    (lambda: pc.start_bracket(game="poker"), "No bracket game"),
    (lambda: pc.start_arena(game="chess"), "No arena game"),
    (lambda: pc.start_bracket(project="Orbit"), "Orbit has no game"),
    (lambda: pc.start_bracket(game="tanks", best_of=4), "best of 1, 3, 5 or 7"),
    (lambda: pc.start_competition("banana", "T", "Build"), "No project"),
    (lambda: pc.start_competition("Orbit", "T", " "), "needs a title and a task"),
    (lambda: pc.start_competition("Orbit", "T", "Build", judge="astra"), "No judge called"),
])
def test_an_unclear_competition_starts_nothing(arena, call, error):
    with pytest.raises(ToolError, match=error):
        run(call())
    assert not [c for c in arena.seen if c[0] == "POST"]


def test_a_judged_competition(arena):
    out = run(pc.start_competition("orbit", "Best home", "Redesign the home screen", "Looks", judge="me"))
    assert out["setup_chat_id"] == "c_5" and out["judge"] == "the user"
    assert arena.seen[-1] == ("POST", "/projects/p_0/competitions", {
        "title": "Best home", "build": "Redesign the home screen", "judge_by": "Looks", "judge": "human", "rounds": 3,
        "target": 9.0, "minutes": 60, "auto_start": True,
        "competitors": [{"kind": "claude", "model": "opus"}, {"kind": "codex", "model": "sol"}]})


def comp(**kw):
    return {"slug": "tank-duel", "title": "Tank duel", "project_id": "p_2", "project_name": "Lantern",
            "format": "bracket", "status": "running", "round": 1, "max_rounds": 2, "updated": "2026-12-13T22:16:44Z",
            "setup_chat": None, "top": None, "winner": None, "arena": None,
            "bracket": {"phase": "playing", "level_name": "Final"}, **kw}


def test_standings(calls):
    done = comp(status="done", winner="P1")
    calls.answers["GET /competitions"] = [done, comp(slug="x", title="Best home", format="standard", bracket=None)]
    calls.answers["GET /projects/p_2/competitions/tank-duel"] = {
        **{k: v for k, v in done.items() if not k.startswith("project")}, "live": [],
        "spec": {"roster": [{"label": "P1", "model": "opus"}]},
        "leaderboard": {"entries": [{"label": "P1", "score": 10.0, "dq": False, "summary": "Champion"}]}}
    out = run(pc.check_competitions("the tanks bracket"))
    assert out["winner"] == "opus (P1)" and out["standings"][0]["score"] == 10.0
    # The ones going on come first.
    assert [c["title"] for c in run(pc.check_competitions())["competitions"]] == ["Best home", "Tank duel"]


@pytest.mark.parametrize("status,now,path", [
    ("running", False, "/projects/p_2/competitions/tank-duel/stop"),
    ("running", True, "/projects/p_2/competitions/tank-duel/end"),
    ("ready", False, "/projects/p_2/competitions/tank-duel/end"),
    ("setup", True, "/chats/c_5/stop")])
def test_stop_a_competition(calls, status, now, path):
    calls.answers["GET /competitions"] = [comp(status=status, setup_chat="c_5")]
    calls.answers[f"POST {path}"] = {}
    run(pc.stop_competition("tank duel", right_now=now))
    assert [c[1] for c in calls.seen if c[0] == "POST"] == [path]


@pytest.mark.parametrize("name", ["", "duel", "chess"])
def test_an_unclear_stop_stops_nothing(calls, name):
    calls.answers["GET /competitions"] = [comp(), comp(slug="tank-duel-2", title="Tank duel two")]
    with pytest.raises(ToolError, match="Nothing was stopped"):
        run(pc.stop_competition(name))
    assert not [c for c in calls.seen if c[0] == "POST"]


def a_party(id, title, status="running", project="Lantern", **kw):
    return {"id": id, "title": title, "status": status, "project_name": project, "project_id": "p_2", "note": "", "summary": "",
            "headline": "", "goal": "g", "updated_at": time.time(), "agents_working": 1, "questions": 0, "max_agents": 6, **kw}


ASKED = {"id": 41, "party_id": "pt_1", "party_title": "Slow start", "project_id": "p_2", "project_name": "Lantern", "author": "Jax",
         "title": "Which phone?", "body": "Old or new?", "options": ["The old one", "The new one"], "created_at": time.time()}


@pytest.fixture
def parties(models):
    models.answers |= {
        "GET /roster": [{"id": f"pa_{n}", "name": n, "role": r, "level": 2, "prompt": "You build.", "working": False}
                        for n, r in (("Jax", "engineer"), ("Ranier", "researcher"), ("Sage", "verifier"))],
        "GET /party-groups": [{"id": "pg_1", "name": "App crew", "agents": ["pa_Jax", "pa_Sage"]},
                              {"id": "pg_2", "name": "Ghosts", "agents": []}],
        "GET /parties": [a_party("pt_1", "Slow start"), a_party("pt_2", "Old look", "done"),
                         a_party("pt_3", "Songs", "done", "Orbit"), a_party("pt_4", "Lights", project="PetPal"),
                         a_party("pt_5", "Sounds", project="PetPal")],
        "GET /party-questions": [ASKED], "POST /parties": a_party("pt_9", "New one")}
    for path in ("parties/pt_1/stop", "parties/pt_1/crash", "parties/pt_1/fire", "parties/pt_3/extend", "parties/pt_1/threads/41/comments"):
        models.answers[f"POST /{path}"] = a_party("pt_1", "Slow start", "stopped")
    models.posts = lambda: [(path, body) for method, path, body in models.seen if method == "POST"]
    return models


def test_throw_a_party(parties):
    out = run(pc.throw_party("Why is it slow?", project="lantern", who=["my app crew", "ranier", "Jax"], coordinator_model="opus",
                             engineer_models=["sonnet", "GPT Sol"], agents_at_once=3))
    assert parties.posts() == [("/parties", {
        "goal": "Why is it slow?", "project_id": "p_2", "title": "", "crew": ["pa_Jax", "pa_Sage", "pa_Ranier"],
        "models": {"coordinator": "claude:opus"}, "pools": {"engineer": ["claude:sonnet", "codex:sol"]}, "max_agents": 3})]
    assert out["came_along"] == ["Jax (engineer)", "Sage (verifier)", "Ranier (researcher)"]


def test_a_party_with_nothing_said_keeps_the_defaults(parties):
    run(pc.throw_party("A song game", new_project=True))
    assert parties.posts() == [("/parties", {"goal": "A song game", "project_id": "", "title": "", "crew": []})]
    run(pc.throw_party("A song game", new_project=True, who=["everyone"]))
    assert len(parties.posts()[-1][1]["crew"]) == 3


def test_those_pinned_to_the_project_come_along(parties):
    parties.answers["GET /roster"][2]["pins"] = ["p_2"]
    assert run(pc.throw_party("Why is it slow?", project="lantern"))["came_along"] == ["Sage (verifier)"]
    run(pc.throw_party("Why is it slow?", project="lantern", who=["Jax"]))   # those named, and nobody else
    assert parties.posts()[-1][1]["crew"] == ["pa_Jax"]


@pytest.mark.parametrize("kw,error", [
    ({}, "Give the project"), ({"project": "lantern", "new_project": True}, "not both"), ({"project": "banana"}, "No project"),
    ({"project": "lantern", "who": ["Jack"]}, "The user has: Jax"), ({"project": "lantern", "who": ["ghosts"]}, "nobody in it"),
    ({"project": "lantern", "verifier_models": ["banana"]}, "No model")])
def test_an_unclear_party_starts_nothing(parties, kw, error):
    with pytest.raises(ToolError, match=error):
        run(pc.throw_party("Do it", **kw))
    assert not parties.posts()


def test_the_agents_and_groups(parties):
    out = run(pc.list_party_agents())
    assert [a["name"] for a in out["agents"]] == ["Jax", "Ranier", "Sage"]
    assert out["groups"][0] == {"name": "App crew", "agents": ["Jax", "Sage"]}


def test_an_agent_from_a_description(parties):
    parties.answers["POST /roster/draft"] = {"name": "Scout", "role": "engineer", "prompt": "You test."}
    parties.answers["POST /roster"] = {"id": "pa_9", "name": "Pip", "role": "verifier", "prompt": "You test."}
    run(pc.create_party_agent("tests apps like a child", name="Pip", role="verifier", model="opus"))
    assert parties.posts()[-1] == ("/roster", {"name": "Pip", "role": "verifier", "prompt": "You test.", "model": "claude:opus"})
    run(pc.create_party_agent("builds"))
    assert parties.posts()[-1] == ("/roster", {"name": "Scout", "role": "engineer", "prompt": "You test."})


def test_how_a_party_is_going(parties):
    out = run(pc.check_parties())
    assert out["parties"][0]["state"] == "going on" and out["party_questions"][0]["question_id"] == 41
    parties.answers["GET /parties/pt_1"] = {
        "party": a_party("pt_1", "Slow start", crashing=True), "questions": [ASKED],
        "updates": [{"body": "Found it", "created_at": time.time()}],
        "agents": [{"name": "Jax", "role": "engineer", "status": "working", "title": "Measure", "busy": True, "doing": "Timing"}]}
    out = run(pc.check_parties("the lantern party"))   # the one going on, not the finished one
    assert out["state"].startswith("critics") and out["agents"][0]["doing_now"] == "Timing" and out["news"][0]["text"] == "Found it"


def test_a_partys_question(parties):
    parties.answers["GET /chats"] = []
    assert run(pc.check_status())["party_questions"][0]["options"] == ASKED["options"]
    run(pc.answer_party_question("the old one"))
    assert parties.posts() == [("/parties/pt_1/threads/41/comments", {"body": "The old one"})]
    parties.answers["GET /party-questions"] = [ASKED, {**ASKED, "id": 42, "party_id": "pt_4", "title": "Red?"}]
    for kw, error in (({}, "Which question"), ({"question_id": 7}, "not open"), ({"question_id": 42, "party_name": "slow start"}, "not open")):
        with pytest.raises(ToolError, match=error):
            run(pc.answer_party_question("yes", **kw))
    assert len(parties.posts()) == 1


def test_add_stop_and_crash(parties):
    assert run(pc.add_to_party("songs", "And the lyrics?"))["started_again"]
    assert parties.posts()[-1] == ("/parties/pt_3/extend", {"text": "And the lyrics?"})
    assert run(pc.stop_party("slow start party"))["stopped"]
    run(pc.crash_party("Lantern", "It is ugly"))
    assert parties.posts()[-1] == ("/parties/pt_1/crash", {"text": "It is ugly"})
    assert run(pc.fire_coordinator("Lantern", "opus", "It forgets things"))["next"].startswith("A new coordinator is taking")
    assert parties.posts()[-1] == ("/parties/pt_1/fire", {"text": "It forgets things", "model": "claude:opus"})
    run(pc.fire_coordinator("Lantern"))
    assert parties.posts()[-1] == ("/parties/pt_1/fire", {"text": ""})
    n = len(parties.posts())
    for said, error in (("petpal", "not clearly one party"), ("banana", "not clearly"), ("", "Which party"), ("songs", "is not going on")):
        with pytest.raises(ToolError, match=error):
            run(pc.stop_party(said))
    assert len(parties.posts()) == n


def test_limits_are_in_the_schema():
    tools = {t.name: t.input_schema for t in run(pc.server.list_tools())}
    assert tools["start_arena"].get("required", []) == [] and tools["start_bracket"].get("required", []) == []
    assert tools["start_arena"]["properties"]["how_many"]["maximum"] == 12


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
