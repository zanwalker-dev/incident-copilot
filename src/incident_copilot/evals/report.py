"""Resumo e relatório em Markdown da avaliação, com veredito go/no-go."""

import statistics
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from incident_copilot.config import EvalSettings
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.cases import FailureCase
from incident_copilot.evals.runner import CaseRecord, RunResults
from incident_copilot.evals.scoring import CaseScore, latency_measured, score_case
from incident_copilot.models import Category


class Summary(BaseModel):
    total: int
    done: int
    category_acc: float
    top_file_acc: float
    any_file_acc: float
    line_near_rate: float
    evidence_valid_rate: float
    latency_measured: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    prompt_tokens: int
    completion_tokens: int
    calls: int
    estimated_cost_usd: float
    verdict: Literal["go", "no-go", "incomplete"]
    by_category: dict[Category, float]


def _done_scores(
    results: RunResults, cases: Sequence[FailureCase], line_tolerance: int
) -> dict[str, CaseScore]:
    """Recalcula a pontuação com o gabarito atual; o score gravado só vale sem `result`."""
    scores: dict[str, CaseScore] = {}
    for case in cases:
        record = results.cases.get(case.id)
        if record is None or record.status != "done":
            continue
        if record.result is not None:
            scores[case.id] = score_case(case, record.result, line_tolerance=line_tolerance)
        elif record.score is not None:
            scores[case.id] = record.score
    return scores


def _percentiles(values: list[float]) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], values[0]
    cuts = statistics.quantiles(values, n=100, method="inclusive")
    return cuts[49], cuts[94]


def summarize(
    results: RunResults,
    cases: Sequence[FailureCase],
    settings: EvalSettings,
    line_tolerance: int = 5,
) -> Summary:
    """Agrega as pontuações; caso sem diagnóstico conta como erro nas taxas."""
    scores = _done_scores(results, cases, line_tolerance)
    total = len(cases)
    done = list(scores.values())

    def rate(count: int, denominator: int = total) -> float:
        return count / denominator if denominator else 0.0

    # Métricas que não se aplicam (`None`) saem do denominador, não do numerador.
    with_category = sum(1 for c in cases if c.truth.category is not None)
    with_lines = sum(1 for c in cases if any(f.lines is not None for f in c.truth.files))

    category_acc = rate(sum(s.category_ok is True for s in done), with_category)
    top_file_acc = rate(sum(s.top_file_ok for s in done))
    # Casos servidos só de gravação (replay) ficam fora: a latência deles não é real.
    measured = [
        scores[c.id].latency_ms
        for c in cases
        if c.id in scores and latency_measured(results.cases[c.id].result)
    ]
    p50, p95 = _percentiles(measured)
    prompt_tokens = sum(s.prompt_tokens for s in done)
    completion_tokens = sum(s.completion_tokens for s in done)
    cost = (
        prompt_tokens / 1e6 * settings.price_input_per_mtok
        + completion_tokens / 1e6 * settings.price_output_per_mtok
    )

    verdict: Literal["go", "no-go", "incomplete"]
    if total == 0 or len(done) < total:
        verdict = "incomplete"
    elif category_acc >= settings.go_category and top_file_acc >= settings.go_top_file:
        verdict = "go"
    else:
        verdict = "no-go"

    by_category: dict[Category, float] = {}
    for category in Category:
        group = [c for c in cases if c.truth.category == category]
        if group:
            hits = sum(1 for c in group if c.id in scores and scores[c.id].category_ok is True)
            by_category[category] = hits / len(group)

    return Summary(
        total=total,
        done=len(done),
        category_acc=category_acc,
        top_file_acc=top_file_acc,
        any_file_acc=rate(sum(s.any_file_ok for s in done)),
        line_near_rate=rate(sum(s.line_near is True for s in done), with_lines),
        evidence_valid_rate=rate(sum(s.evidence_valid for s in done)),
        latency_measured=len(measured),
        latency_p50_ms=p50,
        latency_p95_ms=p95,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        calls=sum(s.calls for s in done),
        estimated_cost_usd=cost,
        verdict=verdict,
        by_category=by_category,
    )


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _mark(value: bool | None) -> str:
    if value is None:
        return "-"
    return "✓" if value else "✗"


def _cell(text: str) -> str:
    """Deixa o texto livre seguro para uma célula de tabela Markdown."""
    return " ".join(text.split()).replace("|", "\\|")


def _latency_summary(summary: Summary) -> str:
    if summary.latency_p50_ms is None or summary.latency_p95_ms is None:
        return "n/d"
    return f"{summary.latency_p50_ms:.0f} ms / {summary.latency_p95_ms:.0f} ms"


def _row(case: FailureCase, record: CaseRecord | None, s: CaseScore | None) -> str:
    if record is None or s is None:
        status = record.status if record is not None else "ausente"
        return f"| {_cell(case.id)} | {status} | - | - | - | - | - | - | - | - |"
    latency = f"{s.latency_ms:.0f}" if latency_measured(record.result) else "n/d (replay)"
    return (
        f"| {_cell(case.id)} | {s.status.value} | {_mark(s.category_ok)} | "
        f"{_mark(s.top_file_ok)} | {_mark(s.any_file_ok)} | {_mark(s.line_near)} | "
        f"{_mark(s.evidence_valid)} | {s.calls} | {s.prompt_tokens}/{s.completion_tokens} | "
        f"{latency} |"
    )


def _model_cause(record: CaseRecord | None) -> str:
    if record is None or record.result is None:
        return "(sem diagnóstico)"
    if record.result.diagnosis is None:
        return "(sem diagnóstico)"
    return record.result.diagnosis.root_cause


def render_report(
    results: RunResults,
    cases: Sequence[FailureCase],
    settings: EvalSettings,
    line_tolerance: int = 5,
) -> str:
    """Gera o `report.md`; a saída é determinística (sem horário atual)."""
    summary = summarize(results, cases, settings, line_tolerance)
    scores = _done_scores(results, cases, line_tolerance)
    prompt_version = results.config.get("prompt_version", PROMPT_VERSION)
    lines = [
        "# Relatório de avaliação",
        "",
        "## Configuração",
        "",
        f"- Modelo: `{results.model}`",
        f"- Hash da configuração: `{results.config_hash}`",
        f"- Versão do prompt: `{prompt_version}`",
        f"- Início: {results.started_at.isoformat()}",
        f"- Última atualização: {results.updated_at.isoformat()}",
        f"- Motivo da parada: {results.stopped_reason or 'nenhum'}",
        "",
        "## Resumo",
        "",
        f"**Veredito: {summary.verdict}**",
        "",
        f"Limiares: categoria >= {_pct(settings.go_category)} e "
        f"arquivo no topo >= {_pct(settings.go_top_file)}.",
        "",
        f"- Casos concluídos: {summary.done}/{summary.total}",
        f"- Acerto de categoria: {_pct(summary.category_acc)}",
        f"- Arquivo no topo: {_pct(summary.top_file_acc)}",
        f"- Algum arquivo: {_pct(summary.any_file_acc)}",
        f"- Linha próxima: {_pct(summary.line_near_rate)}",
        f"- Evidência válida: {_pct(summary.evidence_valid_rate)}",
        f"- Latência medida em {summary.latency_measured} de {summary.done} casos",
        f"- Latência p50/p95: {_latency_summary(summary)}",
        "",
        "## Por falha",
        "",
        "| id | status | categoria | arquivo no topo | algum arquivo | linha próxima "
        "| evidência | chamadas | tokens ent/saí | latência ms |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [_row(c, results.cases.get(c.id), scores.get(c.id)) for c in cases]
    lines += [
        "",
        "## Por categoria",
        "",
        "| categoria | acerto |",
        "| --- | --- |",
    ]
    lines += [f"| {cat.value} | {_pct(v)} |" for cat, v in summary.by_category.items()]
    lines += [
        "",
        "## Custo estimado",
        "",
        f"Modelo de referência: `{settings.reference_model}` "
        f"(US$ {settings.price_input_per_mtok}/M entrada, "
        f"US$ {settings.price_output_per_mtok}/M saída).",
        "",
        f"- Chamadas: {summary.calls}",
        f"- Tokens de entrada: {summary.prompt_tokens}",
        f"- Tokens de saída: {summary.completion_tokens}",
        f"- Custo estimado: US$ {summary.estimated_cost_usd:.4f}",
        "",
        "## Revisão manual",
        "",
        "| id | causa raiz do modelo | causa raiz do gabarito |",
        "| --- | --- | --- |",
    ]
    for case in cases:
        model_cause = _cell(_model_cause(results.cases.get(case.id)))
        lines.append(f"| {_cell(case.id)} | {model_cause} | {_cell(case.truth.root_cause)} |")
    return "\n".join(lines) + "\n"
