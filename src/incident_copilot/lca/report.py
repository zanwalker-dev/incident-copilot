"""Relatório das falhas reais: taxas com intervalo de Wilson e fatias."""

import math
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import yaml
from pydantic import BaseModel

from incident_copilot.diagnosis.graph import DiagnosisStatus
from incident_copilot.evals.cases import FailureCase
from incident_copilot.evals.runner import RunResults
from incident_copilot.evals.scoring import CaseScore, score_case
from incident_copilot.lca.truth import FixKind
from incident_copilot.models import Category

METRICS = ("top_file", "any_file", "line_near", "evidence_valid", "invalid_output", "category")
_LABELS = {
    "top_file": "arquivo no topo",
    "any_file": "algum arquivo",
    "line_near": "linha próxima",
    "evidence_valid": "evidência válida",
    "invalid_output": "saída inválida",
    "category": "categoria",
}
# Quando mais de um motivo se aplica a um erro, vale o primeiro desta ordem.
ERROR_REASON_PRECEDENCE = (
    "saida_invalida",
    "log_cortado",
    "correcao_fora_do_codigo",
    "causa_fora_do_log",
    "arquivo_do_traceback",
    "outro",
)
SMALL_N = 5
_NO_LABEL = "sem rótulo"
_OUT_OF_TAXONOMY = "fora da taxonomia"
_NO_LINES = "sem linhas"
_LINT = "lint"
_NOT_LINT = "não lint"
_UNKNOWN = "desconhecido"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de Wilson para uma proporção; sem amostra, devolve o intervalo todo."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


class Cell(NamedTuple):
    k: int
    n: int
    rate: float
    low: float
    high: float
    small: bool


def make_cell(k: int, n: int) -> Cell:
    low, high = wilson(k, n)
    return Cell(k, n, k / n if n else 0.0, low, high, n < SMALL_N)


class RealSummary(BaseModel):
    overall: dict[str, Cell]
    by_fix_kind: dict[FixKind, dict[str, Cell]]
    by_difficulty: dict[int, dict[str, Cell]]
    by_lint: dict[str, dict[str, Cell]]
    excluded: list[tuple[str, str]]
    truncated: list[str]
    case_ids: list[str]
    sensitivity: Cell | None = None
    sensitivity_excluded: list[str] = []
    started_at: datetime
    updated_at: datetime
    by_provider: dict[str, int] = {}
    by_model: dict[str, int] = {}


class _Outcome(NamedTuple):
    category_ok: bool | None
    top_file_ok: bool
    any_file_ok: bool
    line_near: bool | None
    evidence_valid: bool
    invalid: bool


def _outcome(case: FailureCase, results: RunResults, line_tolerance: int) -> _Outcome:
    """Resultado do caso; sem diagnóstico válido (ou sem rodar) tudo o que se aplica falha."""
    has_category = case.truth.category is not None
    has_lines = any(f.lines is not None for f in case.truth.files)
    record = results.cases.get(case.id)
    if record is not None and record.status == "done":
        score: CaseScore | None
        if record.result is not None:
            score = score_case(case, record.result, line_tolerance=line_tolerance)
            invalid = record.result.diagnosis is None
        else:
            score = record.score
            invalid = score is None or score.status not in (
                DiagnosisStatus.OK,
                DiagnosisStatus.UNVERIFIED,
            )
        if score is not None:
            return _Outcome(
                score.category_ok,
                score.top_file_ok,
                score.any_file_ok,
                score.line_near,
                score.evidence_valid,
                invalid,
            )
    return _Outcome(
        False if has_category else None, False, False, False if has_lines else None, False, True
    )


def _cells(cases: Sequence[FailureCase], outcomes: dict[str, _Outcome]) -> dict[str, Cell]:
    group = [outcomes[c.id] for c in cases]
    with_category = [o for o in group if o.category_ok is not None]
    with_lines = [o for o in group if o.line_near is not None]
    return {
        "top_file": make_cell(sum(o.top_file_ok for o in group), len(group)),
        "any_file": make_cell(sum(o.any_file_ok for o in group), len(group)),
        "line_near": make_cell(sum(o.line_near is True for o in with_lines), len(with_lines)),
        "evidence_valid": make_cell(sum(o.evidence_valid for o in group), len(group)),
        "invalid_output": make_cell(sum(o.invalid for o in group), len(group)),
        "category": make_cell(
            sum(o.category_ok is True for o in with_category), len(with_category)
        ),
    }


def _traceability(results: RunResults) -> tuple[dict[str, int], dict[str, int]]:
    """Respostas recebidas por provedor e por modelo, a partir dos registros de chamada."""
    providers: Counter[str] = Counter()
    models: Counter[str] = Counter()
    for record in results.cases.values():
        if record.result is None:
            continue
        for call in record.result.call_records:
            if call.status == "error":
                continue
            providers[call.provider or _UNKNOWN] += 1
            models[call.model or _UNKNOWN] += 1
    return dict(sorted(providers.items())), dict(sorted(models.items()))


def summarize_real(
    results: RunResults,
    cases: list[FailureCase],
    *,
    line_tolerance: int = 5,
    sensitivity_exclude: frozenset[str] = frozenset(),
) -> RealSummary:
    """Taxas gerais e por fatia; exclusões valem só para a métrica afetada."""
    outcomes = {c.id: _outcome(c, results, line_tolerance) for c in cases}
    by_fix_kind: dict[FixKind, dict[str, Cell]] = {}
    by_difficulty: dict[int, dict[str, Cell]] = {}
    excluded: list[tuple[str, str]] = []
    truncated: list[str] = []
    for case in cases:
        if case.real is not None:
            if case.real.truncated:
                truncated.append(case.id)
            if case.real.label_status == "unlabeled":
                excluded.append((case.id, _NO_LABEL))
            elif case.real.label_status == "fora_da_taxonomia":
                excluded.append((case.id, _OUT_OF_TAXONOMY))
        if not any(f.lines is not None for f in case.truth.files):
            excluded.append((case.id, _NO_LINES))
    for kind in sorted({c.real.fix_kind for c in cases if c.real}):
        by_fix_kind[kind] = _cells(
            [c for c in cases if c.real and c.real.fix_kind == kind], outcomes
        )
    for level in sorted({c.real.difficulty for c in cases if c.real}):
        by_difficulty[level] = _cells(
            [c for c in cases if c.real and c.real.difficulty == level], outcomes
        )
    lint_cases = [c for c in cases if c.truth.category == Category.LINT]
    other_cases = [c for c in cases if c.truth.category != Category.LINT]
    sensitivity: Cell | None = None
    sensitivity_excluded = sorted(c.id for c in cases if c.id in sensitivity_exclude)
    if sensitivity_exclude:
        kept = [c for c in cases if c.id not in sensitivity_exclude]
        sensitivity = _cells(kept, outcomes)["top_file"]
    by_provider, by_model = _traceability(results)
    return RealSummary(
        overall=_cells(cases, outcomes),
        by_fix_kind=by_fix_kind,
        by_difficulty=by_difficulty,
        by_lint={_LINT: _cells(lint_cases, outcomes), _NOT_LINT: _cells(other_cases, outcomes)},
        excluded=excluded,
        truncated=truncated,
        case_ids=[c.id for c in cases],
        sensitivity=sensitivity,
        sensitivity_excluded=sensitivity_excluded,
        started_at=results.started_at,
        updated_at=results.updated_at,
        by_provider=by_provider,
        by_model=by_model,
    )


def _fmt(cell: Cell) -> str:
    if cell.n == 0:
        return "-"
    star = "*" if cell.small else ""
    return (
        f"{cell.rate * 100:.1f}%{star} ({cell.k}/{cell.n}; "
        f"IC95% {cell.low * 100:.1f}-{cell.high * 100:.1f}%)"
    )


def _table(title_col: str, rows: dict[str, dict[str, Cell]]) -> list[str]:
    lines = [
        "| " + " | ".join([title_col, *(_LABELS[m] for m in METRICS)]) + " |",
        "| " + " | ".join("---" for _ in range(len(METRICS) + 1)) + " |",
    ]
    for name, cells in rows.items():
        lines.append("| " + " | ".join([name, *(_fmt(cells[m]) for m in METRICS)]) + " |")
    return lines


def _baseline_cell(results: RunResults) -> Cell:
    """Arquivo no topo a partir dos scores gravados (sem os casos para repontuar)."""
    records = list(results.cases.values())
    hits = sum(1 for r in records if r.score is not None and r.score.top_file_ok)
    return make_cell(hits, len(records))


def _error_entries(path: Path, case_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
    """Lê e valida `id: {motivo, justificativa}`; levanta `ValueError` se algo estiver errado."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"formato inválido em {path}: esperado id -> {{motivo, justificativa}}")
    entries: dict[str, tuple[str, str]] = {}
    for key, value in data.items():
        case_id = str(key)
        if case_id not in case_ids:
            raise ValueError(f"id fora dos casos da rodada em {path}: {case_id}")
        if not isinstance(value, dict):
            raise ValueError(f"{case_id} em {path}: esperado {{motivo, justificativa}}")
        reason, note = value.get("motivo"), value.get("justificativa")
        if reason not in ERROR_REASON_PRECEDENCE:
            raise ValueError(
                f"{case_id} em {path}: motivo inválido {reason!r}; "
                f"válidos: {list(ERROR_REASON_PRECEDENCE)}"
            )
        if not isinstance(note, str) or not note.strip():
            raise ValueError(f"{case_id} em {path}: justificativa obrigatória")
        if "\n" in note or "\r" in note:
            raise ValueError(f"{case_id} em {path}: justificativa deve ter uma linha só")
        entries[case_id] = (reason, note.strip())
    return entries


def _error_section(path: Path, case_ids: Sequence[str]) -> list[str]:
    entries = _error_entries(path, case_ids)
    lines = [
        "## Análise dos erros",
        "",
        "Regra: quando mais de um motivo se aplica, vale o primeiro desta ordem: "
        + " > ".join(ERROR_REASON_PRECEDENCE)
        + ".",
        "",
        "| motivo | casos |",
        "| --- | --- |",
    ]
    for reason in ERROR_REASON_PRECEDENCE:
        count = sum(1 for r, _ in entries.values() if r == reason)
        lines.append(f"| {reason} | {count} |")
    lines += ["", "| caso | motivo | justificativa |", "| --- | --- | --- |"]
    for case_id in sorted(entries):
        reason, note = entries[case_id]
        lines.append(f"| {case_id} | {reason} | {note.replace('|', chr(92) + '|')} |")
    return [*lines, ""]


def _sensitivity_section(summary: RealSummary, repos: Sequence[str]) -> list[str]:
    if summary.sensitivity is None:
        return []
    return [
        "## Sensibilidade: sem repositórios presentes no dev",
        "",
        "| conjunto | arquivo no topo |",
        "| --- | --- |",
        f"| sem repositórios do dev | {_fmt(summary.sensitivity)} |",
        "",
        f"Repositórios excluídos: {', '.join(repos) if repos else 'nenhum'}.",
        "",
        f"Casos excluídos ({len(summary.sensitivity_excluded)}): "
        f"{', '.join(summary.sensitivity_excluded) or 'nenhum'}.",
        "",
    ]


def _traceability_section(summary: RealSummary) -> list[str]:
    def counts(data: dict[str, int]) -> list[str]:
        return [f"- {name}: {n}" for name, n in data.items()] or [f"- {_UNKNOWN}"]

    return [
        "## Rastreabilidade",
        "",
        f"Rodada: de {summary.started_at.isoformat()} a {summary.updated_at.isoformat()}.",
        "",
        "Respostas por provedor:",
        "",
        *counts(summary.by_provider),
        "",
        "Respostas por modelo:",
        "",
        *counts(summary.by_model),
        "",
    ]


def render_real_report(
    summary: RealSummary,
    *,
    baselines: dict[str, Path],
    error_analysis: Path | None,
    sensitivity_repos: Sequence[str] = (),
) -> str:
    """Relatório em PT-BR; `baselines` mapeia o rótulo ao `results.json` de referência."""
    lines = ["# Relatório de falhas reais", "", "## Geral", ""]
    lines += _table("conjunto", {"todos": summary.overall})
    lines += ["", "## Por tipo de correção", ""]
    lines += _table("tipo", {str(k): v for k, v in summary.by_fix_kind.items()})
    lines += ["", "## Por dificuldade", ""]
    lines += _table("dificuldade", {str(k): v for k, v in summary.by_difficulty.items()})
    lines += ["", "## Lint e não lint", ""]
    lines += _table("grupo", summary.by_lint)
    lines += [
        "",
        f'\\* n pequeno; sem conclusão (n < {SMALL_N}). "-" indica que nenhum caso se aplica.',
        "",
        "## Comparação (arquivo no topo)",
        "",
        "| conjunto | arquivo no topo |",
        "| --- | --- |",
        f"| real | {_fmt(summary.overall['top_file'])} |",
    ]
    for label, path in baselines.items():
        base = RunResults.model_validate_json(path.read_text(encoding="utf-8"))
        lines.append(f"| {label} | {_fmt(_baseline_cell(base))} |")
    lines += ["", "## Exclusões por métrica", ""]
    for reason, metric in (
        (_NO_LABEL, "categoria"),
        (_OUT_OF_TAXONOMY, "categoria"),
        (_NO_LINES, "linha próxima"),
    ):
        ids = [i for i, r in summary.excluded if r == reason]
        lines.append(f"- {reason} ({metric}): {len(ids)}" + (f" ({', '.join(ids)})" if ids else ""))
    lines += [
        "",
        f"## Logs truncados na importação: {len(summary.truncated)}",
        "",
        *[f"- {i}" for i in summary.truncated],
        "",
    ]
    lines += _sensitivity_section(summary, sensitivity_repos)
    lines += _traceability_section(summary)
    if error_analysis is not None and error_analysis.is_file():
        lines += _error_section(error_analysis, summary.case_ids)
    return "\n".join(lines) + "\n"
