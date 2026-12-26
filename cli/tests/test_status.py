from party_cli import status

NOW = 1_000_000.0


def p(title="Slow start", state="running", **kw):
    return {"title": title, "status": state, "note": "", "headline": "", "agents_working": 0, "coordinator_busy": False,
            "crashing": False, "questions": 0, "updated_at": NOW - 300, **kw}


def test_what_needs_the_user_is_first_and_ended_ones_are_counted():
    text = status.overview([p("One", agents_working=2, headline="It works."), p("Two", "stalled", note="No credit left"),
                            p("Three", questions=1), p("Four", "done"), p("Five", "stopped")], NOW)
    assert text.split("\n") == [
        "3 parties going, 2 ended.",
        "1. Three (1 question for you, nobody working, 5m ago)",
        "2. Two (STUCK, 5m ago): No credit left",
        "3. One (2 working, 5m ago): It works."]


def test_none():
    assert status.overview([], NOW) == "No parties going."
    assert status.overview([p(state="done")], NOW) == "No parties going, 1 ended."


def test_it_always_fits_and_is_plain_ascii():
    for n in range(1, 40):
        for limit in (60, 160, 590):
            text = status.overview([p("Café — “a rather long title for it” " * 3, headline="It’s going… **well** " * 30)] * n, NOW, limit)
            assert len(text) <= limit and text.isascii(), (n, limit, text)
    assert "+" in text and "more" in text


def test_a_short_headline_leaves_its_room_to_the_others():
    text = status.overview([p(headline="word " * 200), p(headline="Done.")], NOW, 300)
    assert 280 < len(text) <= 300 and "Done." in text
