"""LLM falso para testes: devolve respostas de um roteiro, na ordem."""

from collections.abc import Sequence
from datetime import UTC, datetime

from incident_copilot.llm.types import (
    CallRecord,
    ChatRequest,
    ChatResponse,
    CompletionResult,
    Usage,
)


class FakeLLM:
    """Cada chamada consome o próximo item; ignora allow_fallback e max_attempts."""

    def __init__(self, script: Sequence[str | Exception | None]) -> None:
        self._script = list(script)
        self._next = 0
        self.requests: list[ChatRequest] = []

    def complete(
        self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
    ) -> CompletionResult:
        self.requests.append(request)
        if self._next >= len(self._script):
            raise AssertionError(
                f"FakeLLM script exhausted: call #{self._next + 1} but only "
                f"{len(self._script)} item(s) were scripted"
            )
        item = self._script[self._next]
        self._next += 1
        if isinstance(item, Exception):
            raise item
        now = datetime.now(UTC)
        if item is None:
            record = CallRecord(
                model=request.model, status="error", latency_ms=0.0, error="scripted error", at=now
            )
            return CompletionResult(response=None, records=[record])
        response = ChatResponse(
            model=request.model,
            content=item,
            usage=Usage(prompt_tokens=0, completion_tokens=0),
        )
        record = CallRecord(
            model=request.model,
            status="ok",
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=0.0,
            at=now,
        )
        return CompletionResult(response=response, records=[record])
