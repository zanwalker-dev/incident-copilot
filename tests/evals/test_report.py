import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from incident_copilot.config import EvalSettings
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.cases import FailureCase, TruthFile, load_case
from incident_copilot.evals.report import render_report, summarize
from incident_copilot.evals.runner import CaseRecord, RunResults
from incident_copilot.evals.scoring import CaseScore
from incident_copilot.llm.types import CallRecord
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef

DATA = Path(__file__).parents[1] / "data" / "failures" / "t001-sample"
SETTINGS = EvalSettings(
    reference_model="ref/model:free", price_input_per_mtok=3.0, price_output_per_mtok=15.0
)
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _cases(tmp_path: Path, n: int, categories: list[Category] | None = None) -> list[FailureCase]:
    cases = []
    for i in range(n):
        folder = tmp_path / f"t{i:03d}-x"
        shutil.copytree(DATA, folder)
        truth = folder / "truth.yaml"
        truth.write_text(truth.read_text().replace("id: t001-sample", f"id: t{i:03d}-x"))
        case = load_case(folder)
        if categories is not None:
            case = replace(case, truth=case.truth.model_copy(update={"category": categories[i]}))
        cases.append(case)
    return cases


def _score(
    case_id: str,
    *,
    cat: bool = True,
    top: bool = True,
    latency: float = 100.0,
    prompt: int = 10,
    completion: int = 5,
) -> CaseScore:
    return CaseScore(
        case_id=case_id,
        status=DiagnosisStatus.OK,
        category_ok=cat,
        top_file_ok=top,
        any_file_ok=top,
        line_near=False,
        evidence_valid=True,
        calls=1,
        prompt_tokens=prompt,
        completion_tokens=completion,
        latency_ms=latency,
    )


def _result(
    root_cause: str = "model cause",
    call_records: list[CallRecord] | None = None,
    *,
    category: Category = Category.TEST_ASSERTION,
    files: list[str] | None = None,
) -> DiagnosisResult:
    diagnosis = Diagnosis(
        category=category,
        root_cause=root_cause,
        suspected_files=[FileRef(path=path) for path in files or []],
        evidence=[Evidence(source="log", quote="Failed: DID NOT RAISE", line=None)],
        confidence=0.5,
        needs_human=False,
    )
    return DiagnosisResult(
        diagnosis=diagnosis,
        verified=True,
        status=DiagnosisStatus.OK,
        reason=None,
        calls=1,
        call_records=call_records or [],
        context_tokens=1,
    )


def _result_for(case: FailureCase, score: CaseScore) -> DiagnosisResult:
    """Monta um resultado cuja pontuação recalculada reproduz as flags do `score` dado."""
    category = case.truth.category or Category.TEST_ASSERTION
    if not score.category_ok:
        category = next(c for c in Category if c != category)
    files = [case.truth.files[0].path] if score.top_file_ok else ["unrelated/other.py"]
    record = CallRecord(
        model="m:free",
        status="ok",
        prompt_tokens=score.prompt_tokens,
        completion_tokens=score.completion_tokens,
        latency_ms=score.latency_ms,
        at=NOW,
    )
    return _result(category=category, files=files, call_records=[record])


def _results(
    cases: list[FailureCase], scores: list[CaseScore | None], **extra: object
) -> RunResults:
    records = {}
    for case, score in zip(cases, scores, strict=True):
        if score is None:
            records[case.id] = CaseRecord(case_id=case.id, status="error", error="boom")
        else:
            records[case.id] = CaseRecord(
                case_id=case.id, status="done", result=_result_for(case, score), score=score
            )
    return RunResults(
        config_hash="abc123",
        model="m/x:free",
        config={"prompt_version": PROMPT_VERSION},
        started_at=NOW,
        updated_at=NOW,
        cases=records,
        **extra,
    )


def _run20(tmp_path: Path, cat_ok: int, top_ok: int) -> tuple[RunResults, list[FailureCase]]:
    cases = _cases(tmp_path, 20)
    scores: list[CaseScore | None] = [
        _score(c.id, cat=i < cat_ok, top=i < top_ok) for i, c in enumerate(cases)
    ]
    return _results(cases, scores), cases


def test_verdict_go_at_exact_threshold(tmp_path: Path) -> None:
    results, cases = _run20(tmp_path, 14, 12)
    summary = summarize(results, cases, SETTINGS)
    assert summary.category_acc == pytest.approx(0.70)
    assert summary.top_file_acc == pytest.approx(0.60)
    assert summary.verdict == "go"


def test_verdict_no_go_below_top_file(tmp_path: Path) -> None:
    results, cases = _run20(tmp_path, 14, 11)
    assert summarize(results, cases, SETTINGS).verdict == "no-go"


def test_verdict_incomplete(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 3)
    results = _results(cases, [_score(cases[0].id), _score(cases[1].id), None])
    summary = summarize(results, cases, SETTINGS)
    assert (summary.total, summary.done) == (3, 2)
    assert summary.verdict == "incomplete"
    assert summary.category_acc == pytest.approx(2 / 3)


def test_empty_is_incomplete() -> None:
    results = _results([], [])
    summary = summarize(results, [], SETTINGS)
    assert summary.verdict == "incomplete"
    assert summary.category_acc == 0.0
    assert summary.latency_p50_ms is None
    assert summary.latency_p95_ms is None


def test_percentiles(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 5)
    scores: list[CaseScore | None] = [
        _score(c.id, latency=v) for c, v in zip(cases, [100, 200, 300, 400, 500], strict=True)
    ]
    summary = summarize(_results(cases, scores), cases, SETTINGS)
    assert summary.latency_p50_ms == pytest.approx(300.0)
    assert summary.latency_p95_ms == pytest.approx(480.0)


def test_percentiles_single_value(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 1)
    summary = summarize(_results(cases, [_score(cases[0].id, latency=42.0)]), cases, SETTINGS)
    assert summary.latency_p50_ms == summary.latency_p95_ms == 42.0


def test_cost_estimate(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 1)
    scores: list[CaseScore | None] = [_score(cases[0].id, prompt=1_000_000, completion=0)]
    summary = summarize(_results(cases, scores), cases, SETTINGS)
    assert summary.estimated_cost_usd == pytest.approx(3.0)
    assert summary.prompt_tokens == 1_000_000
    assert summary.calls == 1


def test_by_category(tmp_path: Path) -> None:
    cats = [Category.LINT, Category.TEST_ASSERTION, Category.LINT]
    cases = _cases(tmp_path, 3, cats)
    scores: list[CaseScore | None] = [
        _score(cases[0].id, cat=True),
        _score(cases[1].id, cat=False),
        None,
    ]
    summary = summarize(_results(cases, scores), cases, SETTINGS)
    assert summary.by_category == {Category.TEST_ASSERTION: 0.0, Category.LINT: 0.5}
    assert list(summary.by_category) == [Category.TEST_ASSERTION, Category.LINT]


def test_report_has_side_by_side_section(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 2)
    results = _results(cases, [_score(cases[0].id), None])
    text = render_report(results, cases, SETTINGS)
    assert "## Revisão manual" in text
    assert "model cause" in text
    assert cases[0].truth.root_cause.splitlines()[0][:20] in text
    assert "abc123" in text
    assert PROMPT_VERSION in text
    assert "ref/model:free" in text
    assert "**Veredito: incomplete**" in text
    assert text == render_report(results, cases, SETTINGS)


def test_report_escapes_pipes(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 1)
    results = _results(cases, [_score(cases[0].id)])
    results.cases[cases[0].id].result = _result("a | b")
    assert "a \\| b" in render_report(results, cases, SETTINGS)


def test_table_rows_have_same_columns(tmp_path: Path) -> None:
    cases = _cases(tmp_path, 2)
    text = render_report(_results(cases, [_score(cases[0].id), None]), cases, SETTINGS)
    rows = [ln for ln in text.splitlines() if ln.startswith("| t000") or ln.startswith("| t001")]
    counts = {ln.count("|") for ln in rows[:2]}
    assert len(counts) == 1


def _call(status: str, latency: float = 0.0) -> CallRecord:
    return CallRecord.model_validate(
        {"model": "m:free", "status": status, "latency_ms": latency, "at": NOW}
    )


def _mixed(tmp_path: Path, statuses: list[str]) -> tuple[RunResults, list[FailureCase]]:
    cases = _cases(tmp_path, len(statuses))
    results = _results(cases, [_score(c.id) for c in cases])
    for i, (case, status) in enumerate(zip(cases, statuses, strict=True)):
        records = [_call(status, 0.0 if status == "replayed" else 100.0 * (i + 1))]
        results.cases[case.id].result = _result(call_records=records)
    return results, cases


def test_replayed_cases_are_excluded_from_latency(tmp_path: Path) -> None:
    results, cases = _mixed(tmp_path, ["ok", "replayed", "ok"])
    summary = summarize(results, cases, SETTINGS)
    assert summary.latency_measured == 2
    assert summary.latency_p50_ms == pytest.approx(200.0)  # 100 e 300, sem o caso replayed
    text = render_report(results, cases, SETTINGS)
    assert "Latência medida em 2 de 3 casos" in text
    assert "| n/d (replay) |" in text


def test_latency_is_nd_when_nothing_measured(tmp_path: Path) -> None:
    results, cases = _mixed(tmp_path, ["replayed", "replayed"])
    summary = summarize(results, cases, SETTINGS)
    assert summary.latency_measured == 0
    assert summary.latency_p50_ms is None
    assert summary.latency_p95_ms is None
    text = render_report(results, cases, SETTINGS)
    assert "Latência medida em 0 de 2 casos" in text
    assert "Latência p50/p95: n/d" in text


def test_report_rescores_with_current_truth(tmp_path: Path) -> None:
    case = _cases(tmp_path, 1)[0]
    file_a = case.truth.files[0].path
    diagnosis = _result().diagnosis
    assert diagnosis is not None
    first = diagnosis.model_copy(update={"suspected_files": [FileRef(path="src/b.py")]})
    result = _result().model_copy(update={"diagnosis": first})
    stale = _score(case.id, top=False)
    records = {case.id: CaseRecord(case_id=case.id, status="done", result=result, score=stale)}
    results = _results([case], [stale]).model_copy(update={"cases": records})
    assert file_a != "src/b.py"
    assert summarize(results, [case], SETTINGS).top_file_acc == 0.0

    new_truth = case.truth.model_copy(update={"files": [TruthFile(path="src/b.py", lines=(1, 2))]})
    updated = replace(case, truth=new_truth)
    assert summarize(results, [updated], SETTINGS).top_file_acc == 1.0
    assert "| ✓ | ✓ |" in render_report(results, [updated], SETTINGS)
