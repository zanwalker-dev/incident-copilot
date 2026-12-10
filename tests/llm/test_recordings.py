import json
from pathlib import Path

from incident_copilot.llm.recordings import RecordingStore, request_key
from incident_copilot.llm.types import ChatMessage, ChatRequest, ChatResponse, Usage


def make_request(temperature: float = 0.0, user: str = "why did it fail?") -> ChatRequest:
    return ChatRequest(
        model="vendor/model:free",
        messages=[
            ChatMessage(role="system", content="You are a CI expert."),
            ChatMessage(role="user", content=user),
        ],
        temperature=temperature,
        max_tokens=256,
    )


def make_response() -> ChatResponse:
    return ChatResponse(
        model="vendor/model:free",
        content='{"category": "test_failure"}',
        usage=Usage(prompt_tokens=10, completion_tokens=5),
    )


def test_key_is_stable_and_order_independent() -> None:
    assert request_key(make_request()) == request_key(make_request())
    assert request_key(make_request(temperature=0.5)) != request_key(make_request())
    # A ordem das chaves de dict não importa (sort_keys)
    a = make_request().model_copy(update={"json_schema": {"a": 1, "b": 2}})
    b = make_request().model_copy(update={"json_schema": {"b": 2, "a": 1}})
    assert request_key(a) == request_key(b)
    # A ordem das mensagens importa
    swapped = make_request()
    swapped.messages.reverse()
    assert request_key(swapped) != request_key(make_request())


def test_put_then_get_roundtrip(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path / "rec")
    store.put(make_request(), make_response())
    got = store.get(make_request())
    assert got is not None
    assert got.from_recording is True
    assert got.content == make_response().content


def test_get_missing_returns_none(tmp_path: Path) -> None:
    assert RecordingStore(tmp_path).get(make_request()) is None


def test_recording_file_contains_request_and_response(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path)
    path = store.put(make_request(), make_response())
    assert path == tmp_path / f"{request_key(make_request())}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["request"]["messages"][1]["content"] == "why did it fail?"
    assert data["response"]["content"] == '{"category": "test_failure"}'
    assert list(tmp_path.glob("*.tmp")) == []


def test_iter_requests_reads_all(tmp_path: Path) -> None:
    store = RecordingStore(tmp_path)
    requests = [make_request(user="one"), make_request(user="two")]
    for r in requests:
        store.put(r, make_response())
    found = list(store.iter_requests())
    assert len(found) == 2
    assert {r.messages[1].content for r in found} == {"one", "two"}
