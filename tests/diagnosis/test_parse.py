import json

import pytest

from incident_copilot.diagnosis.parse import (
    DiagnosisParseError,
    extract_json,
    parse_diagnosis,
)

_VALID = {
    "category": "test_assertion",
    "root_cause": "wrong expected value",
    "suspected_files": [{"path": "src/a.py", "line_start": 3, "line_end": 4}],
    "evidence": [{"source": "log", "quote": "assert 1 == 2", "line": 5}],
    "confidence": 0.8,
    "needs_human": False,
}


def test_extract_json_strips_think_and_fences() -> None:
    text = '<think>x {not json}</think>\n```json\n{"a": 1}\n```'
    assert extract_json(text) == '{"a": 1}'


def test_extract_json_drops_unclosed_think() -> None:
    assert extract_json('{"a": 1} <think>never closed {"b": 2}') == '{"a": 1}'


def test_extract_json_picks_outer_object() -> None:
    assert extract_json('Here: {"a": {"b": 1}} done') == '{"a": {"b": 1}}'


def test_extract_json_without_object_is_empty() -> None:
    assert extract_json("no json here") == ""


def test_parse_empty_raises() -> None:
    with pytest.raises(DiagnosisParseError, match="empty response"):
        parse_diagnosis("")


def test_parse_only_think_raises() -> None:
    with pytest.raises(DiagnosisParseError, match="empty response"):
        parse_diagnosis("<think>pondering {}</think>")


def test_parse_invalid_json_raises() -> None:
    with pytest.raises(DiagnosisParseError):
        parse_diagnosis("{not json}")


def test_parse_confidence_out_of_range_raises_with_pydantic_message() -> None:
    bad = {**_VALID, "confidence": 1.5}
    with pytest.raises(DiagnosisParseError, match="less than or equal to 1"):
        parse_diagnosis(json.dumps(bad))


def test_parse_valid_diagnosis() -> None:
    diagnosis = parse_diagnosis(f"```json\n{json.dumps(_VALID)}\n```")
    assert diagnosis.category == "test_assertion"
    assert diagnosis.suspected_files[0].path == "src/a.py"
    assert diagnosis.confidence == 0.8
