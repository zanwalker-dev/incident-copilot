"""Pontuação do diagnóstico contra o gabarito escrito à mão."""

import re

from pydantic import BaseModel

from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus
from incident_copilot.evals.cases import FailureCase

_RUNNER_PREFIX = re.compile(r"^/home/runner/work/[^/]+/[^/]+/")


def normalize_path(path: str) -> str:
    """Normaliza um caminho para comparação por igualdade exata.

    Remove espaços nas pontas, o prefixo do runner (`/home/runner/work/<x>/<y>/`),
    depois `./`, `a/` e `b/` (uma vez cada, nessa ordem, só no início) e barras iniciais.
    Limitação: um diretório real de topo chamado `a` ou `b` seria normalizado por engano
    (não existe no sandbox).
    """
    result = _RUNNER_PREFIX.sub("", path.strip())
    for prefix in ("./", "a/", "b/"):
        result = result.removeprefix(prefix)
    return result.lstrip("/")


class CaseScore(BaseModel):
    case_id: str
    status: DiagnosisStatus
    category_ok: bool | None
    top_file_ok: bool
    any_file_ok: bool
    line_near: bool | None
    evidence_valid: bool
    calls: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float


def score_case(case: FailureCase, result: DiagnosisResult, *, line_tolerance: int = 5) -> CaseScore:
    """Compara o resultado do diagnóstico com o gabarito do caso."""
    records = result.call_records
    base = {
        "case_id": case.id,
        "status": result.status,
        "calls": result.calls,
        "prompt_tokens": sum(r.prompt_tokens or 0 for r in records),
        "completion_tokens": sum(r.completion_tokens or 0 for r in records),
        "latency_ms": sum(r.latency_ms for r in records),
    }
    diagnosis = result.diagnosis
    truth = case.truth
    # `None` = não se aplica: sem categoria no gabarito ou sem linhas em nenhum arquivo dele.
    has_category = truth.category is not None
    has_lines = any(f.lines is not None for f in truth.files)
    if diagnosis is None:
        return CaseScore(
            **base,
            category_ok=False if has_category else None,
            top_file_ok=False,
            any_file_ok=False,
            line_near=False if has_lines else None,
            evidence_valid=False,
        )

    truth_files: dict[str, list[tuple[int, int]]] = {}
    for truth_file in truth.files:
        ranges_of = truth_files.setdefault(normalize_path(truth_file.path), [])
        if truth_file.lines is not None:
            ranges_of.append(truth_file.lines)
    suspected = diagnosis.suspected_files
    matches = [f for f in suspected if normalize_path(f.path) in truth_files]

    line_near = False
    for ref in matches:
        if ref.line_start is None:
            continue
        ref_end = ref.line_end if ref.line_end is not None else ref.line_start
        ranges = truth_files[normalize_path(ref.path)]
        if any(
            ref.line_start <= end + line_tolerance and ref_end >= start - line_tolerance
            for start, end in ranges
        ):
            line_near = True
            break

    return CaseScore(
        **base,
        category_ok=(
            diagnosis.category in {truth.category, *truth.accepted_categories}
            if has_category
            else None
        ),
        top_file_ok=bool(suspected) and normalize_path(suspected[0].path) in truth_files,
        any_file_ok=bool(matches),
        line_near=line_near if has_lines else None,
        evidence_valid=result.verified,
    )


def latency_measured(result: DiagnosisResult | None) -> bool:
    """Diz se a latência do caso é real: chamadas só de replay têm latência zero artificial."""
    if result is None or not result.call_records:
        return True
    return any(r.status != "replayed" for r in result.call_records)
