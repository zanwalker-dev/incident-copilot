"""Importação e carga dos casos reais: gabarito, rótulo e origem versionados, sem os logs."""

from pathlib import Path
from typing import Any, Literal

import yaml

from incident_copilot.evals.cases import FailureCase, RealInfo, Truth, TruthFile
from incident_copilot.lca.assemble import assemble_log
from incident_copilot.lca.dataset import LcaRow, load_rows
from incident_copilot.lca.split import SplitCase, make_split
from incident_copilot.lca.truth import derive_files, fix_kind
from incident_copilot.models import Category

SEED = 20261211
DEV_SIZE = 20
DEFAULT_ROOT = Path("evals/real")


def _dump(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    path.write_text(text, encoding="utf-8")


def _write(path: Path, data: dict[str, Any], *, force: bool) -> bool:
    if path.exists() and not force:
        return False
    _dump(path, data)
    return True


def _repo(row: LcaRow) -> str:
    return f"{row.repo_owner}/{row.repo_name}"


def _case_id(row: LcaRow) -> str:
    return f"lca-{row.id}"


def _truth_data(row: LcaRow) -> dict[str, Any]:
    derived = derive_files(row.diff)
    if derived:
        files = [{"path": f.path, "lines": list(f.lines) if f.lines else None} for f in derived]
    else:
        files = [{"path": path, "lines": None} for path in row.changed_files]
    return {"id": _case_id(row), "files": files, "fix_kind": fix_kind(row.changed_files)}


def _source_data(row: LcaRow) -> dict[str, Any]:
    # `contributor` fica de fora de propósito: é dado pessoal e nunca é versionado.
    return {
        "repo_owner": row.repo_owner,
        "repo_name": row.repo_name,
        "head_branch": row.head_branch,
        "sha_fail": row.sha_fail,
        "sha_success": row.sha_success,
        "commit_link": row.commit_link,
        "difficulty": row.difficulty,
    }


def import_cases(rows: list[LcaRow], out: Path, *, force: bool = False) -> list[str]:
    """Grava truth, label e source de cada caso e o split; devolve os ids com truth gravado.

    Sem `force`, arquivos existentes são preservados. O `label.yaml` nunca é sobrescrito,
    nem com `force`: o rótulo é trabalho manual.
    """
    ordered = sorted(rows, key=lambda r: _case_id(r))
    written: list[str] = []
    for row in ordered:
        case_dir = out / "cases" / _case_id(row)
        if _write(case_dir / "truth.yaml", _truth_data(row), force=force):
            written.append(_case_id(row))
        _write(case_dir / "source.yaml", _source_data(row), force=force)
        _write(
            case_dir / "label.yaml",
            {"status": "unlabeled", "category": None, "accepted_categories": [], "note": ""},
            force=False,
        )
    split = make_split(
        [SplitCase(id=_case_id(r), difficulty=r.difficulty, repo=_repo(r)) for r in ordered],
        dev_size=DEV_SIZE,
        seed=SEED,
    )
    _write(
        out / "split.yaml",
        {
            "seed": SEED,
            "dev_size": DEV_SIZE,
            "repo_rule_broken": split.repo_rule_broken,
            "assignment": dict(sorted(split.assignment.items())),
        },
        force=force,
    )
    return written


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"arquivo ausente: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"formato inválido em {path}")
    return data


def load_real_cases(
    parquet: Path,
    root: Path = DEFAULT_ROOT,
    *,
    split: Literal["dev", "test", "all"],
) -> list[FailureCase]:
    """Reconstrói os casos reais: log do parquet, gabarito e rótulo dos YAML versionados.

    `source.yaml` não é lido aqui; o diff fica vazio e `meta` é `None`.
    """
    assignment: dict[str, Literal["dev", "test"]] = _load_yaml(root / "split.yaml")["assignment"]
    cases: list[FailureCase] = []
    for row in sorted(load_rows(parquet), key=_case_id):
        case_id = _case_id(row)
        side = assignment.get(case_id)
        if side is None or (split != "all" and side != split):
            continue
        case_dir = root / "cases" / case_id
        truth_data = _load_yaml(case_dir / "truth.yaml")
        label = _load_yaml(case_dir / "label.yaml")
        labeled = label["status"] == "labeled"
        truth = Truth(
            id=case_id,
            category=Category(label["category"]) if labeled else None,
            accepted_categories=[Category(c) for c in label["accepted_categories"]]
            if labeled
            else [],
            files=[
                TruthFile(path=f["path"], lines=tuple(f["lines"]) if f["lines"] else None)
                for f in truth_data["files"]
            ],
        )
        log = assemble_log(row)
        real = RealInfo(
            difficulty=row.difficulty,
            fix_kind=truth_data["fix_kind"],
            split=side,
            truncated=log.truncated,
            omitted_bytes=log.omitted_bytes,
            label_status=label["status"],
        )
        cases.append(
            FailureCase(
                id=case_id, path=case_dir, log=log.text, diff="", truth=truth, meta=None, real=real
            )
        )
    return cases


def repos_shared_with_dev(root: Path = DEFAULT_ROOT) -> tuple[list[str], frozenset[str]]:
    """Repositórios com caso em dev e os ids de teste que pertencem a eles.

    O repositório vem de `source.yaml` (`repo_owner/repo_name`); o lado, de `split.yaml`.
    """
    split = _load_yaml(root / "split.yaml")
    assignment: dict[str, str] = split.get("assignment") or {}
    repo_of: dict[str, str] = {}
    for case_id in assignment:
        source = _load_yaml(root / "cases" / case_id / "source.yaml")
        repo_of[case_id] = f"{source['repo_owner']}/{source['repo_name']}"
    dev_repos = {repo_of[i] for i, side in assignment.items() if side == "dev"}
    test_ids = frozenset(
        i for i, side in assignment.items() if side == "test" and repo_of[i] in dev_repos
    )
    return sorted({repo_of[i] for i in test_ids}), test_ids
