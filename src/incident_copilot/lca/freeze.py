"""Trava da rodada de teste: só roda com a configuração congelada."""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import yaml

from incident_copilot.config import Settings
from incident_copilot.diagnosis.prompts import PROMPT_VERSION
from incident_copilot.evals.runner import config_hash

DEFAULT_FROZEN_PATH = Path("evals/real/frozen.yaml")


class NotFrozenError(Exception):
    """A configuração não foi congelada, ou mudou depois do congelamento."""


def write_freeze(
    settings: Settings, test_ids: Sequence[str], path: Path = DEFAULT_FROZEN_PATH
) -> None:
    """Grava a versão do prompt e o hash da configuração que vale para o teste."""
    data = {
        "prompt_version": PROMPT_VERSION,
        "config_hash": config_hash(settings, test_ids),
        "frozen_at": datetime.now(UTC).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def check_frozen(
    settings: Settings, test_ids: Sequence[str], path: Path = DEFAULT_FROZEN_PATH
) -> None:
    """Levanta `NotFrozenError` se faltar o congelamento ou se o hash divergir."""
    if not path.is_file():
        raise NotFrozenError(f"configuração não congelada: {path} não existe")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    frozen = data.get("config_hash") if isinstance(data, dict) else None
    current = config_hash(settings, test_ids)
    if frozen != current:
        raise NotFrozenError(
            f"a configuração mudou depois do congelamento (congelado {frozen}, atual {current})"
        )
