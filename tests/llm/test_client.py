import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from incident_copilot.config import LLMSettings
from incident_copilot.llm.client import OpenRouterClient, RemoteRateLimited, ReplayMiss
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.llm.recordings import RecordingStore
from incident_copilot.llm.types import ChatMessage, ChatRequest, ChatResponse, Usage

OK_BODY = {
    "choices": [{"message": {"content": "hello"}}],
    "usage": {"prompt_tokens": 5, "completion_tokens": 7},
}


def _req(model: str = "a:free", schema: dict[str, Any] | None = None) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=[ChatMessage(role="user", content="hi")],
        temperature=0.0,
        max_tokens=50,
        json_schema=schema,
    )


def _make(
    tmp_path: Path,
    handler: Any,
    mode: str = "record",
    api_key: str | None = "k",
    **settings_kw: Any,
) -> tuple[OpenRouterClient, RecordingStore, RateLimiter]:
    settings = LLMSettings(model="a:free", mode=mode, **settings_kw)
    store = RecordingStore(tmp_path / "rec")
    limiter = RateLimiter(tmp_path / "limit.json", per_minute=20, per_day=50)
    client = OpenRouterClient(
        settings,
        store,
        limiter,
        api_key=api_key,
        transport=httpx.MockTransport(handler),
    )
    return client, store, limiter


def _fail(request: httpx.Request) -> httpx.Response:
    raise AssertionError("HTTP must not be called")


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=OK_BODY)


def test_replay_hit_makes_no_http(tmp_path: Path) -> None:
    client, store, limiter = _make(tmp_path, _fail, mode="replay", api_key=None)
    store.put(
        _req(),
        ChatResponse(
            model="a:free", content="x", usage=Usage(prompt_tokens=1, completion_tokens=2)
        ),
    )
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.content == "x"
    assert result.response.from_recording
    rec = result.records[0]
    assert (rec.status, rec.latency_ms, rec.prompt_tokens, rec.completion_tokens) == (
        "replayed",
        0,
        1,
        2,
    )
    assert limiter.used_today() == 0


def test_replay_miss_raises(tmp_path: Path) -> None:
    client, _, _ = _make(tmp_path, _fail, mode="replay", api_key=None)
    with pytest.raises(ReplayMiss):
        client.complete(_req(), allow_fallback=False, max_attempts=1)


def test_record_calls_api_on_miss_and_saves(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=OK_BODY)

    client, store, limiter = _make(tmp_path, handler)
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.content == "hello"
    assert result.records[0].status == "ok" and result.records[0].prompt_tokens == 5
    assert store.get(_req()) is not None
    assert limiter.used_today() == 1
    assert seen[0].url.path.endswith("/chat/completions")
    assert seen[0].headers["Authorization"] == "Bearer k"


def test_live_saves_too_and_always_calls(tmp_path: Path) -> None:
    client, store, limiter = _make(tmp_path, _ok, mode="live")
    store.put(_req(), ChatResponse(model="a:free", content="old"))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.content == "hello"
    assert limiter.used_today() == 1
    stored = store.get(_req())
    assert stored is not None and stored.content == "hello"


def test_record_hit_does_not_consume_quota(tmp_path: Path) -> None:
    client, store, limiter = _make(tmp_path, _fail)
    store.put(_req(), ChatResponse(model="a:free", content="x"))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.records[0].status == "replayed"
    assert limiter.used_today() == 0


def test_429_raises_remote_rate_limited_and_counts_quota(tmp_path: Path) -> None:
    client, _, limiter = _make(tmp_path, lambda r: httpx.Response(429, json={}))
    with pytest.raises(RemoteRateLimited):
        client.complete(_req(), allow_fallback=True, max_attempts=3)
    assert limiter.used_today() == 1


def test_200_with_error_body_429_raises(tmp_path: Path) -> None:
    client, _, _ = _make(tmp_path, lambda r: httpx.Response(200, json={"error": {"code": 429}}))
    with pytest.raises(RemoteRateLimited):
        client.complete(_req(), allow_fallback=False, max_attempts=1)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="down"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"foo": 1}),
        httpx.Response(200, json={"error": {"code": 500, "message": "x"}}),
    ],
)
def test_5xx_without_fallback_returns_none_response(
    tmp_path: Path, response: httpx.Response
) -> None:
    client, store, _ = _make(tmp_path, lambda r: response)
    result = client.complete(_req(), allow_fallback=False, max_attempts=3)
    assert result.response is None
    assert [r.status for r in result.records] == ["error"]
    assert store.get(_req()) is None


def test_timeout_is_error_record(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client, _, _ = _make(tmp_path, handler)
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is None and result.records[0].status == "error"


def test_null_content_and_missing_usage(tmp_path: Path) -> None:
    body = {"choices": [{"message": {"content": None}}]}
    client, _, _ = _make(tmp_path, lambda r: httpx.Response(200, json=body))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.content == ""
    assert result.response.usage is None


def test_fallback_only_when_allowed(tmp_path: Path) -> None:
    models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        models.append(json.loads(request.content)["model"])
        return httpx.Response(500)

    client, _, _ = _make(tmp_path, handler, fallback_models=["b:free"])
    r1 = client.complete(_req(), allow_fallback=False, max_attempts=3)
    assert len(r1.records) == 1 and models == ["a:free"]
    models.clear()
    r2 = client.complete(_req(), allow_fallback=True, max_attempts=3)
    assert len(r2.records) == 2 and models == ["a:free", "b:free"]
    assert r2.records[1].model == "b:free"


def test_fallback_success_returns_fallback_response(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] == "a:free":
            return httpx.Response(500)
        return httpx.Response(200, json=OK_BODY)

    client, _, _ = _make(tmp_path, handler, fallback_models=["b:free"])
    result = client.complete(_req(), allow_fallback=True, max_attempts=3)
    assert result.response is not None and result.response.model == "b:free"
    assert [r.status for r in result.records] == ["error", "ok"]


def test_max_attempts_caps_fallback(tmp_path: Path) -> None:
    client, _, _ = _make(
        tmp_path, lambda r: httpx.Response(500), fallback_models=["b:free", "c:free", "d:free"]
    )
    result = client.complete(_req(), allow_fallback=True, max_attempts=2)
    assert len(result.records) == 2


def test_replay_walks_fallback_models(tmp_path: Path) -> None:
    client, store, _ = _make(
        tmp_path, _fail, mode="replay", api_key=None, fallback_models=["b:free"]
    )
    store.put(_req("b:free"), ChatResponse(model="b:free", content="fb"))
    result = client.complete(_req(), allow_fallback=True, max_attempts=2)
    assert result.response is not None and result.response.content == "fb"
    assert len(result.records) == 1


@pytest.mark.parametrize("supported", [True, False])
def test_json_schema_sent_only_when_supported(tmp_path: Path, supported: bool) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=OK_BODY)

    client, _, _ = _make(tmp_path, handler, supports_json_schema=supported)
    client.complete(_req(schema={"type": "object"}), allow_fallback=False, max_attempts=1)
    if supported:
        assert bodies[0]["response_format"] == {
            "type": "json_schema",
            "json_schema": {"name": "diagnosis", "strict": True, "schema": {"type": "object"}},
        }
    else:
        assert "response_format" not in bodies[0]


@pytest.mark.parametrize("mode", ["record", "live"])
def test_missing_api_key_fails_before_http(tmp_path: Path, mode: str) -> None:
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        _make(tmp_path, _fail, mode=mode, api_key=None)


def test_4xx_error_keeps_provider_message(tmp_path: Path) -> None:
    body = {"error": {"code": 400, "message": "response_format json_schema not supported"}}
    client, _, _ = _make(tmp_path, lambda r: httpx.Response(400, json=body))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    error = result.records[0].error or ""
    assert "HTTP 400" in error
    assert "json_schema not supported" in error


def test_4xx_error_message_is_truncated(tmp_path: Path) -> None:
    client, _, _ = _make(tmp_path, lambda r: httpx.Response(400, text="x" * 5000))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert len(result.records[0].error or "") < 400


@pytest.mark.parametrize("mode", ["record", "live"])
def test_paid_model_is_refused_before_any_http(tmp_path: Path, mode: str) -> None:
    client, _, _ = _make(tmp_path, _fail, mode=mode)
    with pytest.raises(ValueError, match=":free"):
        client.complete(_req(model="openai/gpt-4o"), allow_fallback=False, max_attempts=1)


def test_provider_is_parsed_and_propagated_to_record_and_recording(tmp_path: Path) -> None:
    body = {**OK_BODY, "provider": "Chutes"}
    client, store, _ = _make(tmp_path, lambda r: httpx.Response(200, json=body))
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.provider == "Chutes"
    assert result.records[0].provider == "Chutes"
    replay, _, _ = _make(tmp_path, _fail, mode="replay", api_key=None)
    again = replay.complete(_req(), allow_fallback=False, max_attempts=1)
    assert again.response is not None and again.response.provider == "Chutes"
    assert again.records[0].provider == "Chutes"


def test_missing_provider_is_none(tmp_path: Path) -> None:
    client, _, _ = _make(tmp_path, _ok)
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.provider is None


def test_live_client_without_store_records_nothing(tmp_path: Path) -> None:
    limiter = RateLimiter(tmp_path / "limit.json", per_minute=20, per_day=50)
    client = OpenRouterClient(
        LLMSettings(model="a:free", mode="live"),
        None,
        limiter,
        api_key="k",
        transport=httpx.MockTransport(_ok),
    )
    result = client.complete(_req(), allow_fallback=False, max_attempts=1)
    assert result.response is not None and result.response.content == "hello"
    # só o estado da cota e seu lock existem; nenhuma gravação foi criada
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["limit.json", "limit.json.lock"]
    assert limiter.used_today() == 1


def test_store_none_rejected_outside_live(tmp_path: Path) -> None:
    limiter = RateLimiter(tmp_path / "limit.json", per_minute=20, per_day=50)
    with pytest.raises(ValueError):
        OpenRouterClient(LLMSettings(model="a:free", mode="replay"), None, limiter, api_key=None)
