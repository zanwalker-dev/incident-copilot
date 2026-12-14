"""Grafo de diagnóstico: chamada ao modelo, correção de JSON e conferência de evidências."""

from enum import StrEnum
from typing import TypedDict, cast

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from incident_copilot.config import Settings
from incident_copilot.context.build import Context, build_context
from incident_copilot.diagnosis.evidence import find_invalid_evidence
from incident_copilot.diagnosis.parse import DiagnosisParseError, parse_diagnosis
from incident_copilot.diagnosis.prompts import (
    build_messages,
    build_repair_messages,
    diagnosis_json_schema,
    evidence_feedback,
)
from incident_copilot.llm.limits import DailyLimitReached
from incident_copilot.llm.types import CallRecord, ChatMessage, ChatRequest, LLMBackend
from incident_copilot.models import Diagnosis


class DiagnosisStatus(StrEnum):
    OK = "ok"
    UNVERIFIED = "unverified"
    INVALID_OUTPUT = "invalid_output"
    BUDGET_EXHAUSTED = "budget_exhausted"
    LLM_ERROR = "llm_error"


class DiagnosisResult(BaseModel):
    diagnosis: Diagnosis | None
    verified: bool
    status: DiagnosisStatus
    reason: str | None
    calls: int
    call_records: list[CallRecord]
    context_tokens: int


class _State(TypedDict):
    log: str
    diff: str
    context: Context | None
    messages: list[ChatMessage]  # mensagens da última requisição de diagnóstico
    raw: str  # última resposta bruta do modelo
    parse_error: str | None
    diagnosis: Diagnosis | None  # último diagnóstico válido no esquema
    evidence_retried: bool
    records: list[CallRecord]
    status: DiagnosisStatus | None
    reason: str | None


def diagnose(
    log: str, diff: str, *, llm: LLMBackend, settings: Settings, allow_fallback: bool
) -> DiagnosisResult:
    """Diagnostica uma falha com no máximo `max_calls_per_failure` chamadas ao LLM."""
    max_calls = settings.diagnosis.max_calls_per_failure

    def _complete(state: _State, messages: list[ChatMessage]) -> str | None:
        """Faz uma chamada; devolve o texto ou None (e preenche o estado de parada)."""
        max_attempts = max_calls - len(state["records"])
        if max_attempts <= 0:
            state["status"] = DiagnosisStatus.BUDGET_EXHAUSTED
            state["reason"] = f"call budget of {max_calls} exhausted"
            return None
        request = ChatRequest(
            model=settings.llm.model,
            messages=messages,
            temperature=settings.llm.temperature,
            max_tokens=settings.llm.max_tokens,
            json_schema=diagnosis_json_schema(),
        )
        # RemoteRateLimited, DailyLimitReached e ReplayMiss sobem para o chamador.
        try:
            completion = llm.complete(
                request, allow_fallback=allow_fallback, max_attempts=max_attempts
            )
        except DailyLimitReached as exc:
            # Anexa as chamadas já feitas, para o worker registrá-las no job.
            exc.call_records = [*state["records"], *exc.call_records]
            raise
        state["records"] = [*state["records"], *completion.records]
        if completion.response is None:
            state["status"] = DiagnosisStatus.LLM_ERROR
            state["reason"] = "the LLM call failed with no usable response"
            return None
        return completion.response.content

    def _parse(state: _State, text: str) -> None:
        state["raw"] = text
        try:
            state["diagnosis"] = parse_diagnosis(text)
            state["parse_error"] = None
        except DiagnosisParseError as exc:
            state["parse_error"] = str(exc)

    def prepare(state: _State) -> _State:
        diff = state["diff"] if settings.diagnosis.include_diff else ""
        context = build_context(
            state["log"], diff, token_budget=settings.diagnosis.context_token_budget
        )
        return {**state, "context": context, "messages": build_messages(context)}

    def call_model(state: _State) -> _State:
        state = {**state}
        text = _complete(state, state["messages"])
        if text is not None:
            _parse(state, text)
        return state

    def repair_json(state: _State) -> _State:
        state = {**state}
        error = state["parse_error"] or ""
        repair = build_repair_messages(state["messages"], state["raw"], error)
        text = _complete(state, repair)
        if text is None:
            return state
        _parse(state, text)
        if state["parse_error"] is not None:
            state["status"] = DiagnosisStatus.INVALID_OUTPUT
            state["reason"] = f"model output is not valid after one repair: {state['parse_error']}"
        return state

    def verify(state: _State) -> _State:
        context = state["context"]
        diagnosis = state["diagnosis"]
        assert context is not None and diagnosis is not None
        invalid = find_invalid_evidence(
            diagnosis, context, min_chars=settings.diagnosis.min_quote_chars
        )
        if not invalid:
            return {**state, "status": DiagnosisStatus.OK, "reason": None}
        if state["evidence_retried"]:
            return {
                **state,
                "status": DiagnosisStatus.UNVERIFIED,
                "reason": "evidence quotes not found in the context after one retry",
            }
        if len(state["records"]) >= max_calls:
            return {
                **state,
                "status": DiagnosisStatus.UNVERIFIED,
                "reason": "evidence quotes not found and no call budget left for a retry",
            }
        messages = build_messages(context, feedback=evidence_feedback(invalid))
        return {**state, "evidence_retried": True, "messages": messages}

    def after_call(state: _State) -> str:
        if state["status"] is not None:
            return "stop"
        return "repair" if state["parse_error"] is not None else "verify"

    def after_repair(state: _State) -> str:
        return "stop" if state["status"] is not None else "verify"

    def after_verify(state: _State) -> str:
        return "stop" if state["status"] is not None else "retry"

    builder = StateGraph(_State)
    builder.add_node("prepare", prepare)
    builder.add_node("call_model", call_model)
    builder.add_node("repair_json", repair_json)
    builder.add_node("verify", verify)
    builder.add_edge(START, "prepare")
    builder.add_edge("prepare", "call_model")
    builder.add_conditional_edges(
        "call_model", after_call, {"stop": END, "repair": "repair_json", "verify": "verify"}
    )
    builder.add_conditional_edges("repair_json", after_repair, {"stop": END, "verify": "verify"})
    builder.add_conditional_edges("verify", after_verify, {"stop": END, "retry": "call_model"})
    graph = builder.compile()

    initial: _State = {
        "log": log,
        "diff": diff,
        "context": None,
        "messages": [],
        "raw": "",
        "parse_error": None,
        "diagnosis": None,
        "evidence_retried": False,
        "records": [],
        "status": None,
        "reason": None,
    }
    final = cast(_State, graph.invoke(initial))
    status = final["status"]
    assert status is not None
    context = final["context"]
    return DiagnosisResult(
        diagnosis=final["diagnosis"],
        verified=status is DiagnosisStatus.OK,
        status=status,
        reason=final["reason"],
        calls=len(final["records"]),
        call_records=final["records"],
        context_tokens=context.estimated_tokens if context else 0,
    )
