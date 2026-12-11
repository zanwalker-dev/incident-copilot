"""Casos reais do dataset fixado: só rodam com o parquet no cache (CI baixa antes dos testes)."""

import os
import re
from pathlib import Path

import pytest
import yaml

from incident_copilot.context.build import build_context
from incident_copilot.lca.assemble import assemble_log
from incident_copilot.lca.dataset import cache_path, default_cache_root, load_pin, load_rows

ROOT = Path(__file__).resolve().parents[2]
REQUIRE_ENV_VAR = "INCIDENT_COPILOT_REQUIRE_LCA"
CONTEXT_TOKEN_BUDGET = 6000

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
_UNIX_HOME = re.compile(r"/(?:home|Users)/(?!runner/|\[USER\])[^/\s]+")
_WIN_HOME = re.compile(
    r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)(?!runner(?:\\|/)|\[USER\])[^\\/\s]+",
    re.IGNORECASE,
)


def require_parquet() -> Path:
    """Devolve o parquet em cache; sem ele, pula (local) ou falha (REQUIRE_LCA=1)."""
    pin = load_pin(ROOT / "evals" / "real" / "dataset.yaml")
    parquet = cache_path(pin, default_cache_root())
    if not parquet.exists():
        message = f"dataset ausente no cache: {parquet}"
        if os.environ.get(REQUIRE_ENV_VAR) == "1":
            pytest.fail(message)
        pytest.skip(message)
    return parquet


def test_real_contexts_have_no_personal_data() -> None:
    rows = load_rows(require_parquet())
    assert rows
    for row in rows:
        log = assemble_log(row).text
        for label, text in (
            ("log", log),
            ("contexto", build_context(log, "", token_budget=CONTEXT_TOKEN_BUDGET).text),
        ):
            for pattern in (_EMAIL, _UNIX_HOME, _WIN_HOME):
                found = pattern.search(text)
                assert found is None, f"caso {row.id} ({label}): dado pessoal {pattern.pattern}"


REAL_CONFIG = ROOT / "incident-copilot.real.toml"
REAL_RUNS = {
    "dev": ROOT / "reports" / "real" / "cf4af49bedf1-meta_muse-ember-1.1_free" / "results.json",
    "test": ROOT / "reports" / "real" / "f917abedf329-meta_muse-ember-1.1_free" / "results.json",
}
SCORE_FIELDS = ("category_ok", "top_file_ok", "any_file_ok", "line_near", "evidence_valid")


@pytest.mark.parametrize("split", ["dev", "test"])
def test_real_run_replays_offline(split: str, tmp_path: Path) -> None:
    """A rodada real é refeita em replay e reproduz as pontuações do results.json comitado."""
    from incident_copilot.cli import build_backend
    from incident_copilot.config import load_settings
    from incident_copilot.evals.runner import RunResults, run_eval
    from incident_copilot.evals.scoring import score_case
    from incident_copilot.lca.cases import load_real_cases

    parquet = require_parquet()
    settings = load_settings(REAL_CONFIG, env={"INCIDENT_COPILOT_LLM_MODE": "replay"})
    settings.llm.recordings_dir = ROOT / settings.llm.recordings_dir
    cases = load_real_cases(parquet, ROOT / "evals" / "real", split=split)  # type: ignore[arg-type]
    results = run_eval(
        cases,
        settings=settings,
        llm=build_backend(settings, state_dir=tmp_path),
        reports_root=tmp_path,
    )
    committed = RunResults.model_validate_json(REAL_RUNS[split].read_text(encoding="utf-8"))
    assert results.stopped_reason is None
    assert results.config_hash == committed.config_hash
    assert results.cases.keys() == committed.cases.keys()
    by_id = {case.id: case for case in cases}
    tolerance = settings.diagnosis.line_tolerance
    for case_id, record in results.cases.items():
        replayed, recorded = record.result, committed.cases[case_id].result
        assert replayed is not None and recorded is not None, case_id
        got = score_case(by_id[case_id], replayed, line_tolerance=tolerance)
        expected = score_case(by_id[case_id], recorded, line_tolerance=tolerance)
        for field in SCORE_FIELDS:
            assert getattr(got, field) == getattr(expected, field), (case_id, field)


def test_home_patterns_flag_users_but_not_runner_or_mask() -> None:
    for text in ("/home/alice/x", "/home/runner-foo/x", "/Users/bob/x"):
        assert _UNIX_HOME.search(text), text
    for text in ("/home/runner/x", "/home/[USER]/x"):
        assert _UNIX_HOME.search(text) is None, text
    for text in ("C:\\Users\\alice\\x", "C:/Users/runner-foo/x"):
        assert _WIN_HOME.search(text), text
    for text in (
        "C:\\Users\\runner\\x",
        "C:/Users/runner/x",
        "C:\\Users\\[USER]\\x",
    ):
        assert _WIN_HOME.search(text) is None, text


def test_published_test_report_matches_regeneration() -> None:
    """O report.md comitado da rodada de teste é exatamente o que o CLI gera hoje."""
    from incident_copilot.config import load_settings
    from incident_copilot.evals.runner import RunResults
    from incident_copilot.lca.cases import load_real_cases, repos_shared_with_dev
    from incident_copilot.lca.report import render_real_report, summarize_real

    parquet = require_parquet()
    root = ROOT / "evals" / "real"
    settings = load_settings(REAL_CONFIG, env={})
    cases = load_real_cases(parquet, root, split="test")
    run_directory = REAL_RUNS["test"].parent
    results = RunResults.model_validate_json(REAL_RUNS["test"].read_text(encoding="utf-8"))
    shared_repos, shared_ids = repos_shared_with_dev(root)
    summary = summarize_real(
        results,
        cases,
        line_tolerance=settings.diagnosis.line_tolerance,
        sensitivity_exclude=shared_ids,
    )
    text = render_real_report(
        summary,
        baselines={
            "sintético só log": ROOT
            / "reports"
            / "72d3022a7668-meta_muse-ember-1.1_free"
            / "results.json",
            "sintético com diff": ROOT
            / "reports"
            / "82712df39bb2-meta_muse-ember-1.1_free"
            / "results.json",
        },
        error_analysis=root / "error_analysis.yaml",
        sensitivity_repos=shared_repos,
    )
    assert text == (run_directory / "report.md").read_text(encoding="utf-8")


def test_error_analysis_covers_exactly_the_missed_test_cases() -> None:
    """Todo caso de teste que errou arquivo ou linha tem motivo registrado, e só eles."""
    from incident_copilot.config import load_settings
    from incident_copilot.evals.runner import RunResults
    from incident_copilot.evals.scoring import score_case
    from incident_copilot.lca.cases import load_real_cases

    parquet = require_parquet()
    root = ROOT / "evals" / "real"
    settings = load_settings(REAL_CONFIG, env={})
    cases = load_real_cases(parquet, root, split="test")
    results = RunResults.model_validate_json(REAL_RUNS["test"].read_text(encoding="utf-8"))
    missed = set()
    for case in cases:
        result = results.cases[case.id].result
        assert result is not None, case.id
        score = score_case(case, result, line_tolerance=settings.diagnosis.line_tolerance)
        if score.top_file_ok is False or score.line_near is False:
            missed.add(case.id)
    documented = yaml.safe_load((root / "error_analysis.yaml").read_text(encoding="utf-8"))
    assert set(documented) == missed
