"""What a summary of the older conversation must not lose."""

from __future__ import annotations

from agent_harness import FakeModel, Message, call, context


def summary_request(messages: list[Message], cut: int) -> tuple[str, list[Message]]:
    m = FakeModel(["SUMMARY"])
    out = context.compact(messages, m, window=150_000, cut=cut)
    assert out is not None
    return m.calls[0][1][0].text, out


def test_an_earlier_summary_goes_whole_into_the_next_one() -> None:
    earlier = "Fact.\n" * 1000 + "IN THE MIDDLE src/db.py:118\n" + "Fact.\n" * 1000      # 12,000 characters
    text, _ = summary_request([Message("user", "T"), Message("summary", earlier), *[Message("assistant", "a")] * 4], 4)
    assert "IN THE MIDDLE src/db.py:118" in text


def test_the_end_of_a_long_result_reaches_the_summary() -> None:
    out = "tests/test_a.py ........\n" * 400 + "FAILED tests/test_pay.py::test_total - assert 90 == 99\n"
    msgs = [Message("user", "T"), Message("assistant", "", (call("shell", "c1", command="pytest"),)), Message("tool", out, tool_call_id="c1", tool_name="shell")]
    text, _ = summary_request([*msgs, *[Message("assistant", "a")] * 3], 4)
    assert "test_total - assert 90 == 99" in text and "characters left out" in text


def test_a_short_instruction_stays_word_for_word_before_a_long_message() -> None:
    rule, log = Message("user", "never change the public API"), Message("user", "x" * 70_000)      # more than 10% of the window
    _, out = summary_request([Message("user", "T"), rule, Message("assistant", "ok"), log, *[Message("assistant", "a")] * 3], 5)
    assert rule in out and log not in out
