"""What an agent says on its way is kept whole, as Markdown; what it thinks stays one line."""
from party_server import steps


def test_said_is_kept_whole():
    text = "First.\n\n- one\n- two " + "x" * 300
    got = steps.steps_of({"type": "assistant", "message": {"content": [
        {"type": "text", "text": f"\n{text}\n"}, {"type": "thinking", "thinking": "a\nb " + "y" * 300}]}})
    assert got[0]["summary"] == text
    assert "\n" not in got[1]["summary"] and len(got[1]["summary"]) == steps.SUMMARY_MAX
