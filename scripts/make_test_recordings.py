"""Regrava as gravações sintéticas de tests/data/recordings (sem rede, sem cota).

Rode de novo sempre que o prompt mudar: uv run python scripts/make_test_recordings.py
"""

from pathlib import Path

from incident_copilot.config import load_settings
from incident_copilot.context.build import build_context
from incident_copilot.diagnosis.prompts import build_messages, diagnosis_json_schema
from incident_copilot.evals.cases import load_case
from incident_copilot.llm.recordings import RecordingStore
from incident_copilot.llm.types import ChatRequest, ChatResponse, Usage
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef

ROOT = Path(__file__).parents[1]


def main() -> None:
    settings = load_settings(ROOT / "tests/data/config/cli.toml", env={})
    case = load_case(ROOT / "tests/data/failures/t001-sample")
    context = build_context(
        case.log, case.diff, token_budget=settings.diagnosis.context_token_budget
    )
    request = ChatRequest(
        model=settings.llm.model,
        messages=build_messages(context),
        temperature=settings.llm.temperature,
        max_tokens=settings.llm.max_tokens,
        json_schema=diagnosis_json_schema(),
    )
    diagnosis = Diagnosis(
        category=Category.TEST_ASSERTION,
        root_cause="The percent range check was removed from apply_coupon.",
        suspected_files=[FileRef(path="src/freight/coupons.py", line_start=40, line_end=48)],
        evidence=[
            Evidence(source="log", quote="Failed: DID NOT RAISE <class 'ValueError'>", line=None)
        ],
        confidence=0.9,
        needs_human=False,
    )
    response = ChatResponse(
        model=settings.llm.model,
        content=diagnosis.model_dump_json(),
        usage=Usage(prompt_tokens=1200, completion_tokens=150),
    )
    path = RecordingStore(ROOT / settings.llm.recordings_dir).put(request, response)
    print(path)


if __name__ == "__main__":
    main()
