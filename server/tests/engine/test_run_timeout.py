"""A local run gets 24 hours, a plan run 6, and the prompt quotes the cap that is enforced.

Run: .venv/bin/python3 test_run_timeout.py
"""
from party_server.loops import loops


def main():
    plan, local = loops.run_timeout_for("claude"), loops.run_timeout_for("local")
    assert plan == 21600, plan
    assert local == 86400, local
    assert loops.run_timeout_for("local:qwen") == local
    for m in ("claude:opus", "claude:haiku", "gemini:pro", "codex:sol", None, ""):
        assert loops.run_timeout_for(m) == plan, m

    # The sentence a run reads is the number the worker kills on.
    assert "stopped after 6 hours" in loops.time_budget(24, "this project", "claude")
    assert "stopped after a day" in loops.time_budget(24, "this project", "local")
    assert "stopped after a day" in loops.time_budget(loops.CONSTANT, "this job", "local")
    assert "stopped after 6 hours" in loops.time_budget(24)

    # Saving a shorter timeout applies immediately to both local backends and prompts.
    saved = loops._get_setting
    try:
        loops._get_setting = lambda key: "3"
        assert loops.run_timeout_for("local") == 10800
        assert loops.run_timeout_for("local:qwen") == 10800
        assert loops.run_timeout_for("claude") == plan
        assert "stopped after 3 hours" in loops.time_budget(24, "this project", "local")
        for bad in ("", "oops", "0", "169", None):
            loops._get_setting = lambda key, value=bad: value
            assert loops.run_timeout_for("local") == 86400
    finally:
        loops._get_setting = saved
    print("ok test_run_timeout")


if __name__ == "__main__":
    main()
