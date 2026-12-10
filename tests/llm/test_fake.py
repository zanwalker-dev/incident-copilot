import pytest

from incident_copilot.llm.fake import FakeLLM
from incident_copilot.llm.types import ChatMessage, ChatRequest


def _req(text: str = "oi") -> ChatRequest:
    return ChatRequest(
        model="m:free",
        messages=[ChatMessage(role="user", content=text)],
        temperature=0.0,
        max_tokens=10,
    )


def test_fake_llm_returns_script_in_order_and_records_requests() -> None:
    fake = FakeLLM(["a", None, RuntimeError("boom")])
    r1 = fake.complete(_req("1"), allow_fallback=True, max_attempts=3)
    assert r1.response is not None and r1.response.content == "a"
    assert [r.status for r in r1.records] == ["ok"]
    r2 = fake.complete(_req("2"), allow_fallback=False, max_attempts=1)
    assert r2.response is None
    assert [r.status for r in r2.records] == ["error"]
    with pytest.raises(RuntimeError, match="boom"):
        fake.complete(_req("3"), allow_fallback=False, max_attempts=1)
    assert [r.messages[0].content for r in fake.requests] == ["1", "2", "3"]


def test_fake_llm_exhausted_script_fails_clearly() -> None:
    fake = FakeLLM([])
    with pytest.raises(AssertionError, match="script"):
        fake.complete(_req(), allow_fallback=False, max_attempts=1)
