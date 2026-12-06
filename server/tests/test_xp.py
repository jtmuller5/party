import json
import time

from conftest import TOKEN, wait_for
from party_server import xp
from party_server.db import connect


def hook(client, event, sid="s1", **kw):
    r = client.post("/agents/hook", json={"session_id": sid, "hook_event_name": event, **kw})
    assert r.status_code == 200, r.text


def level(client):
    p = client.get("/projects").json()[0]
    return {k: p[k] for k in ("level", "xp", "xp_level", "xp_next")}


def age_turn(env, sid, seconds):
    conn = connect(env.db)
    conn.execute("UPDATE agents SET turn_started = turn_started - ? WHERE session_id = ?", (seconds, sid))
    conn.commit()
    conn.close()


def test_the_curve():
    assert [xp.turn_xp(s) for s in (0, 299, 300, 1500, 3600, 86400)] == [1, 1, 2, 6, 12, 12]
    assert [xp.level_of(n)["level"] for n in (0, 3, 4, 15, 16, 399, 400, 10000)] == [1, 1, 2, 2, 3, 10, 11, 51]
    assert xp.level_of(20) == {"level": 3, "xp": 20, "xp_level": 16, "xp_next": 36}
    # Each level costs more than the one before.
    costs = [xp.xp_for(n + 1) - xp.xp_for(n) for n in range(1, 30)]
    assert costs == sorted(costs) and len(set(costs)) == len(costs)


def test_sessions_earn_by_turn_and_by_length(client, env, project):
    assert level(client) == {"level": 1, "xp": 0, "xp_level": 0, "xp_next": 4}
    cwd = str(env.project_dir / "sub")
    hook(client, "SessionStart", cwd=cwd)
    hook(client, "UserPromptSubmit", cwd=cwd)
    assert level(client)["xp"] == 0          # paid when it stops
    hook(client, "Stop", cwd=cwd)
    assert level(client)["xp"] == 1
    hook(client, "Stop", cwd=cwd)            # a second Stop pays nothing
    assert level(client)["xp"] == 1

    hook(client, "UserPromptSubmit", cwd=cwd)
    age_turn(env, "s1", 26 * 60)             # a 26 minute turn: 1 + 5
    hook(client, "Stop", cwd=cwd)
    assert level(client) == {"level": 2, "xp": 7, "xp_level": 4, "xp_next": 16}

    # A turn cut short is paid by the next prompt, and the last one by the session's end.
    hook(client, "UserPromptSubmit", cwd=cwd)
    hook(client, "UserPromptSubmit", cwd=cwd)
    assert level(client)["xp"] == 8
    hook(client, "SessionEnd", cwd=cwd)
    assert level(client)["xp"] == 9

    # Somewhere that is no project earns nothing; forgetting the session takes nothing.
    hook(client, "UserPromptSubmit", sid="s2", cwd="/somewhere/else")
    hook(client, "Stop", sid="s2", cwd="/somewhere/else")
    assert client.delete("/agents/s1").status_code == 204
    assert level(client)["xp"] == 9


def test_party_chats_earn_once(client, env, project):
    chat = client.post("/chats", json={"project_id": project["id"], "text": "hi"}).json()
    got = wait_for(lambda: (lambda d: d if not d["chat"]["busy"] else None)(client.get(f"/chats/{chat['id']}").json()))
    assert level(client)["xp"] == 1
    # The same turn, as party-hook reports it: not paid twice.
    sid = got["chat"]["session_id"]
    hook(client, "UserPromptSubmit", sid=sid, cwd=str(env.project_dir), entrypoint="sdk-cli")
    hook(client, "Stop", sid=sid, cwd=str(env.project_dir), entrypoint="sdk-cli")
    assert level(client)["xp"] == 1
    assert client.delete(f"/chats/{chat['id']}").status_code == 204
    assert level(client)["xp"] == 1


def entry(kind, at, cwd, content="hi", **kw):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)) + ".000Z"
    return json.dumps({"type": kind, "timestamp": stamp, "cwd": cwd, "message": {"content": content}, **kw},
                      separators=(",", ":"))


def test_backfill_reads_the_transcripts_once(env):
    cwd, t = str(env.project_dir / "sub"), 1_800_000_000
    folder = env.tmp / "claude" / "projects" / "-x"
    folder.mkdir(parents=True)
    (folder / "a.jsonl").write_text("\n".join([
        entry("user", t, cwd),                                             # 11 minutes: 3
        entry("assistant", t + 60, cwd),
        entry("user", t + 90, cwd, [{"type": "tool_result", "content": "x"}]),
        entry("user", t + 100, cwd, isMeta=True),
        entry("user", t + 110, cwd, isSidechain=True),
        entry("assistant", t + 660, cwd),
        entry("user", t + 700, cwd, [{"type": "text", "text": "and?"}]),   # 1
        "not json",
        entry("user", t + 900, "/somewhere/else"),                         # no project
    ]) + "\n")
    (folder / "b.jsonl").write_text(entry("user", t, str(env.project_dir)) + "\n")   # 1
    assert xp.scan_transcripts(str(env.tmp / "claude")) == {cwd: 4, str(env.project_dir): 1, "/somewhere/else": 1}

    # A database from before levels: the project is there, the backfill has not run.
    c = env.client()
    wait_for(lambda: connect(env.db).execute("SELECT 1 FROM meta WHERE key = 'xp_backfill'").fetchone())
    c.post("/projects", json={"name": "Proj", "path": str(env.project_dir), "kind": "app"})
    conn = connect(env.db)
    conn.execute("DELETE FROM meta WHERE key = 'xp_backfill'")
    conn.commit()
    conn.close()
    state = c.app.state.party
    assert xp.backfill(state, state.config.claude_dir) == 5
    assert level(c)["xp"] == 5
    assert xp.backfill(state, state.config.claude_dir) == 0 and level(c)["xp"] == 5
