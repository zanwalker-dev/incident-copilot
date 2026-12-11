from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
import yaml
from typer.testing import CliRunner

from incident_copilot.cli import app
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.evals.cases import FailureCase, RealInfo, Truth, TruthFile
from incident_copilot.evals.runner import CaseRecord, RunResults
from incident_copilot.lca.cases import import_cases, repos_shared_with_dev
from incident_copilot.lca.dataset import LcaRow, LcaStep, cache_path, load_pin
from incident_copilot.lca.freeze import NotFrozenError
from incident_copilot.lca.report import (
    ERROR_REASON_PRECEDENCE,
    render_real_report,
    summarize_real,
    wilson,
)
from incident_copilot.llm.types import CallRecord
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef

NOW = datetime(2026, 12, 11, tzinfo=UTC)
ROOT = Path(__file__).parents[2]
FIX_DIFF = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -10,3 +10,3 @@\n a\n-b\n+c\n d\n"


def rows3() -> list[LcaRow]:
    return [
        LcaRow(
            id=n, difficulty=n - 1, repo_owner=f"o{n}", repo_name=f"r{n}", head_branch="b",
            contributor="c", sha_fail=f"{n:040d}", sha_success=f"{n + 1000:040d}",
            commit_link="https://example.com", diff=FIX_DIFF, changed_files=["a.py"],
            logs=[LcaStep(step_name="Test", log=f"erro {n}")],
        )
        for n in (1, 2, 3)
    ]  # fmt: skip


def make_case(
    n: int,
    *,
    difficulty: int = 0,
    fix_kind: str = "code",
    label: str = "labeled",
    lines: tuple[int, int] | None = (10, 12),
    truncated: bool = False,
) -> FailureCase:
    category = Category.TEST_ASSERTION if label == "labeled" else None
    return FailureCase(
        id=f"lca-{n}",
        path=Path("."),
        log="",
        diff="",
        truth=Truth(id=f"lca-{n}", category=category, files=[TruthFile(path="a.py", lines=lines)]),
        meta=None,
        real=RealInfo(
            difficulty=difficulty,
            fix_kind=fix_kind,
            split="dev",
            truncated=truncated,
            omitted_bytes=5 if truncated else 0,
            label_status=label,
        ),
    )


def hit(case: FailureCase) -> CaseRecord:
    diagnosis = Diagnosis(
        category=Category.TEST_ASSERTION,
        root_cause="x",
        suspected_files=[FileRef(path="a.py", line_start=11, line_end=11)],
        evidence=[Evidence(source="log", quote="q", line=None)],
        confidence=0.5,
        needs_human=False,
    )
    result = DiagnosisResult(
        diagnosis=diagnosis,
        verified=True,
        status=DiagnosisStatus.OK,
        reason=None,
        calls=1,
        call_records=[],
        context_tokens=1,
    )
    return CaseRecord(case_id=case.id, status="done", result=result)


def run(records: list[CaseRecord]) -> RunResults:
    return RunResults(
        config_hash="h",
        model="m:free",
        config={},
        started_at=NOW,
        updated_at=NOW,
        cases={r.case_id: r for r in records},
    )


def test_wilson_known_values() -> None:
    low, high = wilson(10, 20)
    assert low == pytest.approx(0.299, abs=0.001)
    assert high == pytest.approx(0.701, abs=0.001)
    assert wilson(0, 0) == (0.0, 1.0)


def test_small_cells_flagged() -> None:
    cases = [make_case(i) for i in range(1, 5)]
    summary = summarize_real(run([hit(c) for c in cases]), cases)
    assert summary.overall["top_file"].small
    text = render_real_report(summary, baselines={}, error_analysis=None)
    assert "*" in text and "n pequeno; sem conclusão" in text
    big = [make_case(i) for i in range(1, 8)]
    assert not summarize_real(run([hit(c) for c in big]), big).overall["top_file"].small


def test_slices_by_fix_kind_and_difficulty() -> None:
    cases = [
        make_case(1, difficulty=0),
        make_case(2, difficulty=1, fix_kind="test_only"),
        make_case(3, difficulty=1, fix_kind="code"),
    ]
    summary = summarize_real(run([hit(cases[0]), hit(cases[1])]), cases)
    assert summary.by_fix_kind["code"]["top_file"].n == 2
    assert summary.by_fix_kind["test_only"]["top_file"].k == 1
    assert summary.by_fix_kind["code"]["top_file"].k == 1
    assert summary.by_difficulty[1]["top_file"].n == 2
    # caso 3 não rodou: conta como saída inválida e erro, nunca some
    assert summary.overall["invalid_output"].k == 1
    assert summary.overall["top_file"].n == 3


def test_excluded_and_truncated_listed() -> None:
    cases = [
        make_case(1, label="unlabeled"),
        make_case(2, label="fora_da_taxonomia"),
        make_case(3, lines=None, truncated=True),
        make_case(4),
    ]
    summary = summarize_real(run([hit(c) for c in cases]), cases)
    assert sorted(summary.excluded) == [
        ("lca-1", "sem rótulo"),
        ("lca-2", "fora da taxonomia"),
        ("lca-3", "sem linhas"),
    ]
    assert summary.truncated == ["lca-3"]
    assert summary.overall["category"].n == 2
    assert summary.overall["line_near"].n == 3
    assert summary.overall["top_file"].n == 4
    text = render_real_report(summary, baselines={}, error_analysis=None)
    assert "sem rótulo (categoria): 1" in text
    assert "sem linhas (linha próxima): 1" in text


def test_empty_cell_shows_dash() -> None:
    cases = [make_case(1, lines=None)]
    text = render_real_report(
        summarize_real(run([hit(cases[0])]), cases), baselines={}, error_analysis=None
    )
    assert "| - |" in text


def _analysis(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "e.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_error_analysis_renders_counts_and_one_line_per_case(tmp_path: Path) -> None:
    cases = [make_case(1), make_case(2)]
    summary = summarize_real(run([hit(c) for c in cases]), cases)
    good = _analysis(
        tmp_path,
        "lca-1: {motivo: log_cortado, justificativa: o log perdeu o meio}\n"
        "lca-2: {motivo: outro, justificativa: caso a | b}\n",
    )
    text = render_real_report(summary, baselines={}, error_analysis=good)
    assert "| log_cortado | 1 |" in text
    assert "| lca-1 | log_cortado | o log perdeu o meio |" in text
    assert "quando mais de um motivo se aplica, vale o primeiro desta ordem" in text
    assert ERROR_REASON_PRECEDENCE == (
        "saida_invalida",
        "log_cortado",
        "correcao_fora_do_codigo",
        "causa_fora_do_log",
        "arquivo_do_traceback",
        "outro",
    )


@pytest.mark.parametrize(
    "body",
    [
        "lca-1: {motivo: inventado, justificativa: x}\n",
        "lca-1: {motivo: outro, justificativa: ''}\n",
        'lca-1: {motivo: outro, justificativa: "a\\nb"}\n',
        "lca-1: {motivo: outro}\n",
        "lca-1: outro\n",
        "lca-9: {motivo: outro, justificativa: x}\n",
    ],
)
def test_error_analysis_rejects_invalid(tmp_path: Path, body: str) -> None:
    cases = [make_case(1)]
    summary = summarize_real(run([hit(cases[0])]), cases)
    with pytest.raises(ValueError):
        render_real_report(summary, baselines={}, error_analysis=_analysis(tmp_path, body))


def test_by_lint_slice() -> None:
    cases = [make_case(1), make_case(2, label="fora_da_taxonomia"), make_case(3, label="unlabeled")]
    lint = cases[0].__class__(
        **{
            **cases[0].__dict__,
            "truth": Truth(
                id="lca-1", category=Category.LINT, files=[TruthFile(path="a.py", lines=(10, 12))]
            ),
        }
    )
    cases[0] = lint
    summary = summarize_real(run([hit(c) for c in cases]), cases)
    assert summary.by_lint["lint"]["top_file"].n == 1
    assert summary.by_lint["não lint"]["top_file"].n == 2
    text = render_real_report(summary, baselines={}, error_analysis=None)
    assert "## Lint e não lint" in text


def test_sensitivity_excludes_shared_repos() -> None:
    cases = [make_case(i) for i in range(1, 5)]
    records = [hit(c) for c in cases[:3]]
    summary = summarize_real(run(records), cases, sensitivity_exclude=frozenset({"lca-1", "lca-9"}))
    assert summary.sensitivity is not None
    assert summary.sensitivity.n == 3 and summary.sensitivity.k == 2
    assert summary.sensitivity_excluded == ["lca-1"]
    text = render_real_report(summary, baselines={}, error_analysis=None, sensitivity_repos=["o/r"])
    assert "Sensibilidade: sem repositórios presentes no dev" in text
    assert "o/r" in text and "lca-1" in text
    empty = summarize_real(run(records), cases)
    assert empty.sensitivity is None
    assert "Sensibilidade" not in render_real_report(empty, baselines={}, error_analysis=None)


def test_traceability_counts_providers_and_models() -> None:
    cases = [make_case(1), make_case(2), make_case(3)]
    records = [hit(c) for c in cases]
    for rec, provider in zip(records, ["Chutes", None, "Chutes"], strict=True):
        assert rec.result is not None
        rec.result.call_records.append(
            CallRecord(model="m:free", status="replayed", latency_ms=0.0, at=NOW, provider=provider)
        )
    summary = summarize_real(run(records), cases)
    assert summary.by_provider == {"Chutes": 2, "desconhecido": 1}
    assert summary.by_model == {"m:free": 3}
    text = render_real_report(summary, baselines={}, error_analysis=None)
    assert "## Rastreabilidade" in text
    assert "2026-12-11" in text and "Chutes: 2" in text and "desconhecido: 1" in text


def test_repos_shared_with_dev(tmp_path: Path) -> None:
    import_cases(rows3(), tmp_path)
    split = tmp_path / "split.yaml"
    data = yaml.safe_load(split.read_text(encoding="utf-8"))
    data["assignment"] = {"lca-1": "dev", "lca-2": "test", "lca-3": "test"}
    split.write_text(yaml.safe_dump(data), encoding="utf-8")
    src = tmp_path / "cases" / "lca-2" / "source.yaml"
    src.write_text(src.read_text(encoding="utf-8").replace("o2", "o1").replace("r2", "r1"))
    repos, ids = repos_shared_with_dev(tmp_path)
    assert repos == ["o1/r1"]
    assert ids == frozenset({"lca-2"})


def test_cli_test_split_refuses_without_freeze(tmp_path: Path) -> None:
    out = tmp_path / "real"
    import_cases(rows3(), out)
    pin = ROOT / "evals" / "real" / "dataset.yaml"
    cache = tmp_path / "cache"
    parquet = cache_path(load_pin(pin), cache)
    parquet.parent.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([r.model_dump() for r in rows3()]), parquet)
    result = CliRunner().invoke(
        app,
        [
            "lca", "eval", "--split", "test", "--mode", "replay",
            "--pin", str(pin), "--cache", str(cache), "--root", str(out),
            "--reports", str(tmp_path / "r"), "--frozen", str(tmp_path / "none.yaml"),
            "--config", str(ROOT / "incident-copilot.real.toml"),
        ],
    )  # fmt: skip
    assert result.exit_code == 2
    assert "congelada" in result.output


@pytest.mark.parametrize(("mode", "check_src"), [("replay", False), ("record", True)])
def test_cli_test_split_checks_src_only_outside_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, check_src: bool
) -> None:
    out = tmp_path / "real"
    import_cases(rows3(), out)
    pin = ROOT / "evals" / "real" / "dataset.yaml"
    cache = tmp_path / "cache"
    parquet = cache_path(load_pin(pin), cache)
    parquet.parent.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([r.model_dump() for r in rows3()]), parquet)
    seen: dict[str, object] = {}

    def fake_check(*args: object, **kwargs: object) -> None:
        seen.update(kwargs)
        raise NotFrozenError("parada do teste")

    monkeypatch.setattr("incident_copilot.cli.check_frozen", fake_check)
    result = CliRunner().invoke(
        app,
        [
            "lca", "eval", "--split", "test", "--mode", mode,
            "--pin", str(pin), "--cache", str(cache), "--root", str(out),
            "--reports", str(tmp_path / "r"), "--frozen", str(tmp_path / "f.yaml"),
            "--config", str(ROOT / "incident-copilot.real.toml"),
        ],
    )  # fmt: skip
    assert result.exit_code == 2
    assert seen["check_src"] is check_src
