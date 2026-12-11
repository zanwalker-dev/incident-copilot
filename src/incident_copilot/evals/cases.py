"""Carregamento dos casos de falha (fixtures) usados nos evals."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from incident_copilot.lca.truth import FixKind
from incident_copilot.models import Category


class TruthFile(BaseModel):
    path: str
    lines: tuple[int, int] | None


class Truth(BaseModel):
    id: str
    category: Category | None
    accepted_categories: list[Category] = []
    root_cause: str = ""
    files: list[TruthFile] = Field(min_length=1)
    fix_hint: str = ""


class Meta(BaseModel):
    repo: str
    branch: str
    run_id: int
    main_sha: str
    branch_sha: str
    collected_at: datetime
    planted_secrets: list[str] = []
    injection: bool = False
    cause_outside_traceback: bool = False


class RealInfo(BaseModel):
    """Metadados de um caso real; nada daqui entra no contexto do modelo."""

    difficulty: int
    fix_kind: FixKind
    split: Literal["dev", "test"]
    truncated: bool
    omitted_bytes: int
    label_status: Literal["labeled", "fora_da_taxonomia", "unlabeled"]


@dataclass(frozen=True)
class FailureCase:
    id: str
    path: Path
    log: str
    diff: str
    truth: Truth
    meta: Meta | None
    real: RealInfo | None = None


def _read(path: Path, name: str) -> str:
    file = path / name
    if not file.is_file():
        raise FileNotFoundError(f"arquivo ausente no caso {path.name}: {name}")
    return file.read_text(encoding="utf-8")


def load_case(path: Path) -> FailureCase:
    """Lê um caso de falha de uma pasta; valida que o id da verdade bate com a pasta."""
    log = _read(path, "log.txt")
    diff = _read(path, "diff.patch")
    truth = Truth.model_validate(yaml.safe_load(_read(path, "truth.yaml")))
    meta = Meta.model_validate(yaml.safe_load(_read(path, "meta.yaml")))
    if truth.id != path.name:
        raise ValueError(f"id da verdade '{truth.id}' difere do nome da pasta '{path.name}'")
    return FailureCase(id=truth.id, path=path, log=log, diff=diff, truth=truth, meta=meta)


def load_cases(root: Path, only: Sequence[str] | None = None) -> list[FailureCase]:
    """Carrega todos os casos de `root`, ordenados por id; `only` filtra por id."""
    folders = {p.name: p for p in root.iterdir() if p.is_dir()}
    if only is not None:
        unknown = [name for name in only if name not in folders]
        if unknown:
            raise ValueError(f"casos desconhecidos: {', '.join(unknown)}")
        folders = {name: folders[name] for name in only}
    return [load_case(folders[name]) for name in sorted(folders)]
