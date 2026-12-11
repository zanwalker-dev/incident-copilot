"""Tipos compartilhados pelo cliente de LLM."""

from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    model: str
    messages: list[ChatMessage]
    temperature: float
    max_tokens: int
    json_schema: dict[str, Any] | None = None


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int


class ChatResponse(BaseModel):
    model: str
    content: str
    usage: Usage | None = None
    provider: str | None = None
    from_recording: bool = False


class CallRecord(BaseModel):
    """Registro de uma chamada (datas em UTC, com fuso)."""

    model: str
    status: Literal["ok", "replayed", "error"]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: float
    error: str | None = None
    provider: str | None = None
    at: datetime


class CompletionResult(BaseModel):
    response: ChatResponse | None
    records: list[CallRecord]


class LLMBackend(Protocol):
    def complete(
        self, request: ChatRequest, *, allow_fallback: bool, max_attempts: int
    ) -> CompletionResult: ...
