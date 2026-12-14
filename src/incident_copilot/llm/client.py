"""Cliente OpenRouter com modos replay, record e live."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from incident_copilot.config import LLMSettings, _require_free
from incident_copilot.llm.limits import RateLimiter
from incident_copilot.llm.recordings import RecordingStore
from incident_copilot.llm.types import (
    CallRecord,
    ChatRequest,
    ChatResponse,
    CompletionResult,
    Usage,
)


class ReplayMiss(Exception):
    """Modo replay sem gravação: erro de configuração, nunca retomável."""


class RemoteRateLimited(Exception):
    """429 do servidor: interrompe a execução de forma retomável."""


_ERROR_DETAIL_CHARS = 300


class _CallError(Exception):
    """Falha de uma tentativa HTTP (5xx, timeout, corpo inválido)."""


def _is_429(code: Any) -> bool:
    return str(code) == "429"


class OpenRouterClient:
    def __init__(
        self,
        settings: LLMSettings,
        store: RecordingStore | None,
        limiter: RateLimiter,
        *,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        if settings.mode != "replay" and not api_key:
            raise ValueError(f"OPENROUTER_API_KEY is required in {settings.mode} mode")
        if store is None and settings.mode != "live":
            raise ValueError(f"a recording store is required in {settings.mode} mode")
        self._settings = settings
        self._store = store
        self._limiter = limiter
        self._api_key = api_key
        self._clock = clock
        self._http = httpx.Client(
            base_url=settings.base_url, timeout=settings.timeout_s, transport=transport
        )

    def complete(
        self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
    ) -> CompletionResult:
        models = [request.model]
        if allow_fallback:
            models += self._settings.fallback_models
        models = models[:max_attempts]

        records: list[CallRecord] = []
        for model in models:
            attempt = request.model_copy(update={"model": model})
            mode = self._settings.mode
            if mode != "live" and self._store is not None:
                recorded = self._store.get(attempt)
                if recorded is not None:
                    records.append(self._replayed_record(model, recorded))
                    return CompletionResult(response=recorded, records=records)
                if mode == "replay":
                    continue
            response = self._call_http(attempt, records)
            if response is not None:
                return CompletionResult(response=response, records=records)

        if self._settings.mode == "replay":
            raise ReplayMiss(f"no recording for models {models}")
        return CompletionResult(response=None, records=records)

    @staticmethod
    def _replayed_record(model: str, response: ChatResponse) -> CallRecord:
        usage = response.usage
        return CallRecord(
            model=model,
            status="replayed",
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            provider=response.provider,
            latency_ms=0.0,
            at=datetime.now(UTC),
        )

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if self._settings.supports_json_schema and request.json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "diagnosis", "strict": True, "schema": request.json_schema},
            }
        return body

    def _call_http(self, request: ChatRequest, records: list[CallRecord]) -> ChatResponse | None:
        """Faz uma requisição; acrescenta o registro e devolve a resposta (None em erro)."""
        _require_free(request.model)  # guarda final: nunca envia requisição a modelo pago
        self._limiter.acquire()
        start = self._clock()
        rate_limited = False
        response: ChatResponse | None = None
        error: str | None = None
        try:
            response = self._send(request)
        except RemoteRateLimited as exc:
            rate_limited, error = True, str(exc)
        except (_CallError, httpx.HTTPError) as exc:
            error = f"{type(exc).__name__}: {exc}"
        latency_ms = (self._clock() - start) * 1000
        usage = response.usage if response else None
        records.append(
            CallRecord(
                model=request.model,
                status="error" if response is None else "ok",
                prompt_tokens=usage.prompt_tokens if usage else None,
                completion_tokens=usage.completion_tokens if usage else None,
                latency_ms=latency_ms,
                error=error,
                provider=response.provider if response else None,
                at=datetime.now(UTC),
            )
        )
        if rate_limited:
            raise RemoteRateLimited(error)
        if response is not None and self._store is not None:
            self._store.put(request, response)
        return response

    def _send(self, request: ChatRequest) -> ChatResponse:
        http_response = self._http.post(
            "/chat/completions",
            json=self._body(request),
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        if http_response.status_code == 429:
            raise RemoteRateLimited("HTTP 429")
        if http_response.status_code >= 400:
            # Guarda um trecho do corpo para diagnosticar (ex.: response_format não suportado).
            detail = " ".join(http_response.text.split())[:_ERROR_DETAIL_CHARS]
            raise _CallError(f"HTTP {http_response.status_code}: {detail}")
        try:
            data = http_response.json()
        except ValueError as exc:
            raise _CallError("response body is not JSON") from exc
        if not isinstance(data, dict):
            raise _CallError("unexpected response body")
        if "error" in data:
            err = data["error"]
            code = err.get("code") if isinstance(err, dict) else None
            if _is_429(code):
                raise RemoteRateLimited("error body with code 429")
            raise _CallError(f"error body: {err}")
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise _CallError("response without choices") from exc
        raw_usage = data.get("usage")
        usage = None
        if isinstance(raw_usage, dict):
            try:
                usage = Usage(
                    prompt_tokens=int(raw_usage["prompt_tokens"]),
                    completion_tokens=int(raw_usage["completion_tokens"]),
                )
            except (KeyError, TypeError, ValueError):
                usage = None
        provider = data.get("provider")
        return ChatResponse(
            model=request.model,
            content=content if isinstance(content, str) else "",
            usage=usage,
            provider=provider if isinstance(provider, str) and provider else None,
        )
