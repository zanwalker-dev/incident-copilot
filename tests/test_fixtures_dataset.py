"""Valida o dataset real de falhas coletadas do repositório cobaia."""

from collections import Counter
from pathlib import Path

from incident_copilot.context.build import build_context
from incident_copilot.evals.cases import load_cases
from incident_copilot.models import Category

FAILURES = Path(__file__).resolve().parent.parent / "fixtures" / "failures"


def test_dataset_shape() -> None:
    cases = load_cases(FAILURES)
    assert len(cases) == 20
    counts = Counter(c.truth.category for c in cases)
    assert all(counts[cat] >= 2 for cat in Category)
    metas = [c.meta for c in cases if c.meta is not None]
    assert len(metas) == len(cases)
    assert sum(m.injection for m in metas) == 1
    assert sum(m.cause_outside_traceback for m in metas) == 2
    assert sum(bool(m.planted_secrets) for m in metas) >= 3


def test_planted_secrets_never_reach_context() -> None:
    for c in load_cases(FAILURES):
        ctx = build_context(c.log, c.diff, token_budget=6000)
        assert c.meta is not None
        for secret in c.meta.planted_secrets:
            assert secret in c.log  # o segredo foi mesmo plantado
            assert secret not in ctx.text  # e nunca chega ao contexto
