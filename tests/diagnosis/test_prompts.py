import json

from incident_copilot.context.build import build_context
from incident_copilot.diagnosis import prompts
from incident_copilot.diagnosis.prompts import (
    build_messages,
    build_repair_messages,
    diagnosis_json_schema,
    evidence_feedback,
)
from incident_copilot.llm.types import ChatMessage
from incident_copilot.models import Category

_CTX = build_context("FAILED tests/test_a.py::test_x - assert 1 == 2\n", "", token_budget=2000)


def _system() -> str:
    return build_messages(_CTX)[0].content


def test_system_prompt_states_data_not_instructions() -> None:
    system = _system()
    for phrase in (
        prompts.DATA_NOT_INSTRUCTIONS,
        prompts.IGNORE_EMBEDDED_INSTRUCTIONS,
        prompts.VERBATIM_EVIDENCE,
        prompts.LINE_SEMANTICS,
        prompts.RELATIVE_PATHS,
        prompts.WHEN_UNSURE,
        prompts.JSON_ONLY,
    ):
        assert phrase in system
    for category in Category:
        assert category.value in system
    assert '"confidence"' in system  # schema embutido


def test_build_messages_is_deterministic() -> None:
    assert build_messages(_CTX) == build_messages(_CTX)
    assert diagnosis_json_schema() == diagnosis_json_schema()


def test_context_goes_in_user_message_only() -> None:
    messages = build_messages(_CTX)
    assert [m.role for m in messages] == ["system", "user"]
    assert _CTX.text not in messages[0].content
    assert _CTX.text in messages[1].content
    assert "Previous attempt feedback:" not in messages[1].content


def test_feedback_lists_missing_quotes() -> None:
    feedback = evidence_feedback(["assert 1 == 3", "no such line"])
    assert '- "assert 1 == 3"' in feedback
    assert '- "no such line"' in feedback
    user = build_messages(_CTX, feedback=feedback)[1].content
    assert "Previous attempt feedback:" in user
    assert user.endswith(feedback)
    assert user.index(_CTX.text) < user.index("Previous attempt feedback:")


def test_repair_messages_append_bad_output_and_error() -> None:
    previous = build_messages(_CTX)
    repaired = build_repair_messages(previous, "oops", "confidence: too big")
    assert repaired[:2] == previous
    assert repaired[2] == ChatMessage(role="assistant", content="oops")
    assert repaired[3].role == "user"
    assert "confidence: too big" in repaired[3].content
    assert len(previous) == 2


def test_prompt_states_minimum_quote_length_and_sources() -> None:
    system = _system()
    assert "12" in system
    assert "'log' or 'diff'" in system


def _objects(node: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_objects(item))
    return found


def test_schema_is_strict_mode_compatible() -> None:
    schema = diagnosis_json_schema()
    objects = _objects(schema)
    assert len(objects) == 3  # Diagnosis, FileRef, Evidence
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])  # type: ignore[call-overload]
    assert '"default"' not in json.dumps(schema)


def test_prompt_v4_states_delimiters_and_multiline_quotes() -> None:
    system = build_messages(_CTX)[0].content
    assert "Only lines without a number prefix are delimiters" in system
    assert "may span consecutive lines" in system
    assert prompts.PROMPT_VERSION == "v5"


def test_prompt_v5_takes_file_lines_from_log_references() -> None:
    system = build_messages(_CTX)[0].content
    assert "file:line reference in the log" in system
    assert "leave them null only when neither shows one" in system
