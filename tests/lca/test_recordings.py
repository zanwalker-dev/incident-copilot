"""Gravações reais comitadas: nunca guardam o corpo da requisição (prompt com o log inteiro)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_real_recordings_have_no_request_body() -> None:
    files = sorted((ROOT / "evals" / "real" / "recordings").glob("*.json"))
    assert files
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "request" not in data, path.name
