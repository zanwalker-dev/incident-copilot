"""Execução retomável da avaliação: grava `results.json` após cada caso."""

import hashlib
import json
import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from incident_copilot.config import Settings
from incident_copilot.diagnosis.graph import DiagnosisResult, DiagnosisStatus, diagnose
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.cases import FailureCase
from incident_copilot.evals.scoring import CaseScore, score_case
from incident_copilot.llm.client import RemoteRateLimited, ReplayMiss
from incident_copilot.llm.limits import DailyLimitReached
from incident_copilot.llm.types import LLMBackend


class CaseRecord(BaseModel):
    case_id: str
    status: Literal["done", "error"]
    result: DiagnosisResult | None = None
    score: CaseScore | None = None
    error: str | None = None


class RunResults(BaseModel):
    config_hash: str
    model: str
    config: dict[str, Any]
    started_at: datetime
    updated_at: datetime
    cases: dict[str, CaseRecord]
    stopped_reason: str | None = None


def _payload(settings: Settings, case_ids: Sequence[str]) -> dict[str, Any]:
    """Configuração que define a identidade da execução (modo e chave ficam de fora)."""
    return {
        "model": settings.llm.model,
        "prompt_version": PROMPT_VERSION,
        "temperature": settings.llm.temperature,
        "max_tokens": settings.llm.max_tokens,
        "supports_json_schema": settings.llm.supports_json_schema,
        "diagnosis": settings.diagnosis.model_dump(),
        "case_ids": sorted(case_ids),
    }


def config_hash(settings: Settings, case_ids: Sequence[str]) -> str:
    raw = json.dumps(_payload(settings, case_ids), sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def run_dir(reports_root: Path, settings: Settings, case_ids: Sequence[str]) -> Path:
    model = settings.llm.model.replace("/", "_").replace(":", "_")
    return reports_root / f"{config_hash(settings, case_ids)}-{model}"


def _default_clock() -> datetime:
    return datetime.now(UTC)


def _write_atomic(path: Path, results: RunResults) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(results.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _is_llm_failure(result: DiagnosisResult) -> bool:
    """Indica falha de infraestrutura do LLM (e não uma resposta ruim do modelo)."""
    if result.status == DiagnosisStatus.LLM_ERROR:
        return True
    return result.status == DiagnosisStatus.BUDGET_EXHAUSTED and any(
        r.status == "error" for r in result.call_records
    )


def run_eval(
    cases: Sequence[FailureCase],
    *,
    settings: Settings,
    llm: LLMBackend,
    reports_root: Path,
    clock: Callable[[], datetime] = _default_clock,
) -> RunResults:
    """Roda os casos pendentes; para de forma retomável ao atingir limites."""
    ids = [c.id for c in cases]
    directory = run_dir(reports_root, settings, ids)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "results.json"
    if path.exists():
        results = RunResults.model_validate_json(path.read_text(encoding="utf-8"))
    else:
        now = clock()
        results = RunResults(
            config_hash=config_hash(settings, ids),
            model=settings.llm.model,
            config=_payload(settings, ids),
            started_at=now,
            updated_at=now,
            cases={},
        )
    results.stopped_reason = None

    def save() -> None:
        results.updated_at = clock()
        _write_atomic(path, results)

    for case in cases:
        existing = results.cases.get(case.id)
        if existing is not None and existing.status == "done":
            continue
        try:
            result = diagnose(case.log, case.diff, llm=llm, settings=settings, allow_fallback=False)
            if _is_llm_failure(result):
                # Falha de LLM não é resultado do modelo: guarda como erro para a retomada refazer.
                results.cases[case.id] = CaseRecord(
                    case_id=case.id, status="error", result=result, error=result.reason
                )
                save()
                continue
            score = score_case(case, result, line_tolerance=settings.diagnosis.line_tolerance)
            results.cases[case.id] = CaseRecord(
                case_id=case.id, status="done", result=result, score=score
            )
        except (DailyLimitReached, RemoteRateLimited) as exc:
            results.stopped_reason = f"{type(exc).__name__}: {exc}"
            save()
            return results
        except (ReplayMiss, KeyboardInterrupt):
            save()
            raise
        except Exception as exc:
            results.cases[case.id] = CaseRecord(case_id=case.id, status="error", error=repr(exc))
        save()
    save()
    return results
