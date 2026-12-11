from datetime import UTC, datetime
from pathlib import Path

import pytest

from incident_copilot.config import EvalSettings
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.evals.cases import FailureCase, Truth, TruthFile, load_case
from incident_copilot.evals.report import summarize
from incident_copilot.evals.runner import CaseRecord, RunResults
from incident_copilot.evals.scoring import CaseScore, normalize_path, score_case
from incident_copilot.llm.types import CallRecord
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef

SETTINGS = EvalSettings(
    reference_model="ref/model:free", price_input_per_mtok=3.0, price_output_per_mtok=15.0
)
DATA = Path(__file__).parent.parent / "data" / "failures"


def _case(lines: tuple[int, int] = (40, 48), accepted: list[Category] | None = None) -> FailureCase:
    case = load_case(DATA / "t001-sample")
    truth = case.truth.model_copy(
        update={
            "files": [TruthFile(path="src/freight/coupons.py", lines=lines)],
            "accepted_categories": accepted or [],
        }
    )
    return FailureCase(
        id=case.id, path=case.path, log=case.log, diff=case.diff, truth=truth, meta=case.meta
    )


def _record(prompt: int | None, completion: int | None, latency: float) -> CallRecord:
    return CallRecord(
        model="m:free",
        status="ok",
        prompt_tokens=prompt,
        completion_tokens=completion,
        latency_ms=latency,
        at=datetime.now(UTC),
    )


def _result(
    files: list[FileRef],
    category: Category = Category.TEST_ASSERTION,
    verified: bool = True,
    records: list[CallRecord] | None = None,
) -> DiagnosisResult:
    diagnosis = Diagnosis(
        category=category,
        root_cause="x",
        suspected_files=files,
        evidence=[Evidence(source="log", quote="some quote here")],
        confidence=0.5,
        needs_human=False,
    )
    records = records or []
    return DiagnosisResult(
        diagnosis=diagnosis,
        verified=verified,
        status=DiagnosisStatus.OK,
        reason=None,
        calls=len(records),
        call_records=records,
        context_tokens=10,
    )


def test_normalize_runner_path() -> None:
    assert (
        normalize_path("/home/runner/work/freight/freight/src/freight/coupons.py")
        == "src/freight/coupons.py"
    )
    assert normalize_path("  ./src/x.py ") == "src/x.py"
    assert normalize_path("/src/x.py") == "src/x.py"


def test_normalize_diff_prefix() -> None:
    assert normalize_path("a/src/x.py") == "src/x.py"
    assert normalize_path("b/src/x.py") == "src/x.py"
    assert normalize_path("src/a/x.py") == "src/a/x.py"


def test_category_accepts_alternatives() -> None:
    case = _case(accepted=[Category.TYPE_ERROR])
    files = [FileRef(path="src/freight/coupons.py")]
    assert score_case(case, _result(files, Category.TYPE_ERROR)).category_ok
    assert score_case(case, _result(files, Category.TEST_ASSERTION)).category_ok
    assert not score_case(case, _result(files, Category.LINT)).category_ok


def test_top_file_vs_any_file() -> None:
    case = _case()
    other = FileRef(path="src/other.py")
    right = FileRef(path="b/src/freight/coupons.py")
    first = score_case(case, _result([right, other]))
    assert first.top_file_ok and first.any_file_ok
    second = score_case(case, _result([other, right]))
    assert not second.top_file_ok and second.any_file_ok
    third = score_case(case, _result([other]))
    assert not third.top_file_ok and not third.any_file_ok


@pytest.mark.parametrize(("line", "expected"), [(37, True), (36, False), (53, True), (54, False)])
def test_line_near_within_tolerance(line: int, expected: bool) -> None:
    case = _case(lines=(42, 48))
    result = _result([FileRef(path="src/freight/coupons.py", line_start=line)])
    assert score_case(case, result).line_near is expected


def test_line_near_with_range_overlap() -> None:
    case = _case(lines=(42, 48))
    path = "src/freight/coupons.py"
    assert score_case(case, _result([FileRef(path=path, line_start=1, line_end=100)])).line_near
    assert score_case(case, _result([FileRef(path=path, line_start=30, line_end=37)])).line_near
    assert not score_case(case, _result([FileRef(path=path, line_start=1, line_end=36)])).line_near
    assert not score_case(case, _result([FileRef(path=path)])).line_near
    other = FileRef(path="src/other.py", line_start=44)
    assert not score_case(case, _result([other])).line_near


def test_no_diagnosis_scores_false() -> None:
    result = DiagnosisResult(
        diagnosis=None,
        verified=True,
        status=DiagnosisStatus.INVALID_OUTPUT,
        reason="x",
        calls=3,
        call_records=[],
        context_tokens=0,
    )
    score = score_case(_case(), result)
    assert not any(
        [
            score.category_ok,
            score.top_file_ok,
            score.any_file_ok,
            score.line_near,
            score.evidence_valid,
        ]
    )
    assert score.status is DiagnosisStatus.INVALID_OUTPUT
    assert score.calls == 3


def test_sums_tokens_and_latency() -> None:
    records = [_record(100, 20, 150.5), _record(None, None, 50.0), _record(30, 5, 10.0)]
    score = score_case(
        _case(), _result([FileRef(path="src/freight/coupons.py")], verified=False, records=records)
    )
    assert score.prompt_tokens == 130
    assert score.completion_tokens == 25
    assert score.latency_ms == 210.5
    assert score.calls == 3
    assert score.evidence_valid is False


def test_line_near_with_two_hunks_in_same_file() -> None:
    case = _case(lines=(10, 12))
    truth = case.truth.model_copy(
        update={
            "files": [
                TruthFile(path="src/freight/coupons.py", lines=(10, 12)),
                TruthFile(path="src/freight/coupons.py", lines=(80, 85)),
            ]
        }
    )
    case = FailureCase(
        id=case.id, path=case.path, log=case.log, diff=case.diff, truth=truth, meta=case.meta
    )
    path = "src/freight/coupons.py"
    assert score_case(case, _result([FileRef(path=path, line_start=11)])).line_near
    assert score_case(case, _result([FileRef(path=path, line_start=83)])).line_near
    assert not score_case(case, _result([FileRef(path=path, line_start=50)])).line_near


def _real_case(
    category: Category | None, lines: tuple[int, int] | None, case_id: str = "lca-1"
) -> FailureCase:
    truth = Truth(
        id=case_id,
        category=category,
        files=[TruthFile(path="src/freight/coupons.py", lines=lines)],
    )
    return FailureCase(id=case_id, path=Path(case_id), log="", diff="", truth=truth, meta=None)


def test_score_none_category_and_lines() -> None:
    case = _real_case(None, None)
    files = [FileRef(path="src/freight/coupons.py", line_start=10)]
    score = score_case(case, _result(files))
    assert score.category_ok is None
    assert score.line_near is None
    assert score.top_file_ok and score.any_file_ok
    # com categoria e linhas, os valores voltam a ser booleanos
    with_both = score_case(_real_case(Category.LINT, (10, 12)), _result(files, Category.LINT))
    assert with_both.category_ok is True
    assert with_both.line_near is True


def test_score_none_without_diagnosis_keeps_not_applicable() -> None:
    result = DiagnosisResult(
        diagnosis=None,
        verified=True,
        status=DiagnosisStatus.INVALID_OUTPUT,
        reason="x",
        calls=3,
        call_records=[],
        context_tokens=0,
    )
    none_case = score_case(_real_case(None, None), result)
    assert none_case.category_ok is None and none_case.line_near is None
    full_case = score_case(_real_case(Category.LINT, (1, 2)), result)
    assert full_case.category_ok is False and full_case.line_near is False


def test_summarize_excludes_none_from_denominator() -> None:
    cases = [
        _real_case(Category.LINT, (1, 2), "lca-1"),
        _real_case(Category.LINT, (1, 2), "lca-2"),
        _real_case(None, None, "lca-3"),
        _real_case(None, None, "lca-4"),
    ]
    results = {}
    for case in cases:
        applicable = case.truth.category is not None
        score = CaseScore(
            case_id=case.id,
            status=DiagnosisStatus.OK,
            category_ok=(case.id == "lca-1") if applicable else None,
            top_file_ok=True,
            any_file_ok=True,
            line_near=(case.id == "lca-1") if applicable else None,
            evidence_valid=True,
            calls=1,
            prompt_tokens=1,
            completion_tokens=1,
            latency_ms=1.0,
        )
        results[case.id] = CaseRecord(case_id=case.id, status="done", score=score)
    run = RunResults(
        config_hash="h",
        model="m:free",
        config={},
        started_at=datetime(2026, 12, 11, tzinfo=UTC),
        updated_at=datetime(2026, 12, 11, tzinfo=UTC),
        cases=results,
    )
    summary = summarize(run, cases, SETTINGS)
    assert summary.category_acc == 0.5  # 1 acerto em 2 aplicáveis, não em 4
    assert summary.line_near_rate == 0.5
    assert summary.top_file_acc == 1.0  # métricas de arquivo seguem sobre todos
