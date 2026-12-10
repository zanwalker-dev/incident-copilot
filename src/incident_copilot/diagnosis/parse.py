"""Extração e validação tolerante do JSON devolvido pelo modelo."""

import json
import re

from pydantic import ValidationError

from incident_copilot.models import Diagnosis

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"<think>", re.IGNORECASE)
_FENCE = re.compile(r"```(?:json)?", re.IGNORECASE)


class DiagnosisParseError(Exception):
    """Resposta do modelo que não vira um Diagnosis válido."""


def extract_json(text: str) -> str:
    """Isola o objeto JSON externo; devolve "" se não houver."""
    text = _THINK_BLOCK.sub("", text)
    # <think> sem fechamento: descarta dali até o fim.
    unclosed = _THINK_OPEN.search(text)
    if unclosed:
        text = text[: unclosed.start()]
    text = _FENCE.sub("", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end < start:
        return ""
    return text[start : end + 1]


def parse_diagnosis(text: str) -> Diagnosis:
    """Converte a resposta em Diagnosis ou levanta DiagnosisParseError."""
    raw = extract_json(text)
    if not raw:
        raise DiagnosisParseError("empty response: no JSON object found")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DiagnosisParseError(str(exc)) from exc
    try:
        return Diagnosis.model_validate(data)
    except ValidationError as exc:
        raise DiagnosisParseError(str(exc)) from exc
