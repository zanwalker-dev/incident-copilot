"""Trava da rodada de teste: só roda com a configuração, o código e o dataset congelados."""

import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import yaml

from incident_copilot.config import Settings
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.runner import config_hash
from incident_copilot.lca.dataset import DEFAULT_PIN_PATH, load_pin

DEFAULT_FROZEN_PATH = Path("evals/real/frozen.yaml")

GitRunner = Callable[[list[str]], str]
"""Executa `git <args>` e devolve a saída padrão; injetável para os testes."""


class NotFrozenError(Exception):
    """A configuração, o código ou o dataset não foram congelados, ou mudaram depois."""


def run_git(args: list[str]) -> str:
    try:
        done = subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True, encoding="utf-8"
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise NotFrozenError(f"não foi possível consultar o git ({' '.join(args)}): {exc}") from exc
    return done.stdout


def _src_tree(git: GitRunner) -> str:
    return git(["rev-parse", "HEAD:src"]).strip()


def write_freeze(
    settings: Settings,
    test_ids: Sequence[str],
    path: Path = DEFAULT_FROZEN_PATH,
    *,
    git: GitRunner = run_git,
    pin_path: Path = DEFAULT_PIN_PATH,
) -> None:
    """Grava prompt, hash da configuração, árvore `src/` do commit e revisão do dataset."""
    data = {
        "prompt_version": PROMPT_VERSION,
        "config_hash": config_hash(settings, test_ids),
        "src_tree": _src_tree(git),
        "dataset_revision": load_pin(pin_path).revision,
        "frozen_at": datetime.now(UTC).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _check_src(data: dict[str, object], git: GitRunner) -> None:
    if git(["status", "--porcelain", "--", "src/"]).strip():
        raise NotFrozenError("src/ tem alterações não commitadas; commite e congele de novo")
    tree = _src_tree(git)
    if data.get("src_tree") != tree:
        raise NotFrozenError(
            f"a árvore src/ mudou depois do congelamento (congelada {data.get('src_tree')}, "
            f"atual {tree})"
        )


def check_frozen(
    settings: Settings,
    test_ids: Sequence[str],
    path: Path = DEFAULT_FROZEN_PATH,
    *,
    git: GitRunner = run_git,
    pin_path: Path = DEFAULT_PIN_PATH,
    check_src: bool = True,
) -> None:
    """Levanta `NotFrozenError` se faltar o congelamento ou se algo divergir dele.

    Com `check_src=False` (modo replay), a árvore `src/` não é conferida: o replay só lê
    as respostas gravadas, e uma mudança de código que altere o contexto troca a chave da
    requisição e falha com `ReplayMiss`. Configuração e revisão do dataset seguem travadas.
    """
    if not path.is_file():
        raise NotFrozenError(f"configuração não congelada: {path} não existe")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {}
    frozen = data.get("config_hash")
    current = config_hash(settings, test_ids)
    if frozen != current:
        raise NotFrozenError(
            f"a configuração mudou depois do congelamento (congelado {frozen}, atual {current})"
        )
    if check_src:
        _check_src(data, git)
    revision = load_pin(pin_path).revision
    if data.get("dataset_revision") != revision:
        raise NotFrozenError(
            f"a revisão do dataset mudou depois do congelamento "
            f"(congelada {data.get('dataset_revision')}, atual {revision})"
        )
