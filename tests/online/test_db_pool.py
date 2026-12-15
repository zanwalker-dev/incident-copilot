"""Abertura do pool do Postgres sem banco: só confere os parâmetros (sem rede)."""

from typing import Any

import pytest

from incident_copilot.online import db


def test_make_pool_waits_at_most_ten_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    # Com o banco fora do ar, `diagnoses list` não deve esperar os 30 s padrão do psycopg_pool.
    opened: dict[str, Any] = {}

    class FakePool:
        def __init__(self, conninfo: str, **kwargs: Any) -> None:
            opened["open_on_init"] = kwargs["open"]

        def open(self, **kwargs: Any) -> None:
            opened.update(kwargs)

    monkeypatch.setattr(db, "ConnectionPool", FakePool)
    db.make_pool("postgresql://u@localhost/x")
    assert opened == {"open_on_init": False, "wait": True, "timeout": 10}
