"""Casos reais do dataset fixado: só rodam com o parquet no cache (CI baixa antes dos testes)."""

import os
import re
from pathlib import Path

import pytest

from incident_copilot.context.build import build_context
from incident_copilot.lca.assemble import assemble_log
from incident_copilot.lca.dataset import cache_path, default_cache_root, load_pin, load_rows

ROOT = Path(__file__).resolve().parents[2]
REQUIRE_ENV_VAR = "INCIDENT_COPILOT_REQUIRE_LCA"
CONTEXT_TOKEN_BUDGET = 6000

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
_UNIX_HOME = re.compile(r"/(?:home|Users)/(?!runner(?:/|\b))[^/\s]+")
_WIN_HOME = re.compile(
    r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)(?!runner(?:\\|/|\b))[^\\/\s]+", re.IGNORECASE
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
