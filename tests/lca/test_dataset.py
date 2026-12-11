"""Testes do download e da leitura do dataset (sem rede: MockTransport)."""

import hashlib
from pathlib import Path

import httpx
import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest

from incident_copilot.lca.dataset import (
    DatasetIntegrityError,
    DatasetPin,
    cache_path,
    fetch,
    load_rows,
)

REVISION = "a" * 40


def _make_parquet(path: Path) -> bytes:
    step = pa.struct([("step_name", pa.string()), ("log", pa.string())])
    table = pa.table(
        {
            "id": pa.array([7], pa.int64()),
            "difficulty": pa.array([1], pa.int64()),
            "repo_owner": ["o"],
            "repo_name": ["r"],
            "head_branch": ["main"],
            "contributor": ["c"],
            "sha_fail": ["f" * 40],
            "sha_success": ["s" * 40],
            "commit_link": ["https://example.test/c"],
            "diff": ["diff --git"],
            "changed_files": pa.array([["a.py", "b.py"]], pa.list_(pa.string())),
            "logs": pa.array(
                [[{"step_name": "build", "log": "boom"}, {"step_name": "test", "log": "ok"}]],
                pa.list_(step),
            ),
            "language": ["Python"],
        }
    )
    pq.write_table(table, path)
    return path.read_bytes()


def _pin(content: bytes, *, sha256: str | None = None) -> DatasetPin:
    return DatasetPin(
        repo="org/ds",
        revision=REVISION,
        path="data/python/test.parquet",
        sha256=sha256 or hashlib.sha256(content).hexdigest(),
        url="https://example.test/card",
    )


def test_fetch_downloads_and_verifies(tmp_path: Path) -> None:
    content = _make_parquet(tmp_path / "src.parquet")
    pin = _pin(content)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=content)

    cache = tmp_path / "cache"
    result = fetch(pin, cache, transport=httpx.MockTransport(handler))
    assert result == cache_path(pin, cache) == cache / REVISION / "test.parquet"
    assert result.read_bytes() == content
    assert seen == [f"https://huggingface.co/datasets/org/ds/resolve/{REVISION}/{pin.path}"]


def test_fetch_uses_cache_without_http(tmp_path: Path) -> None:
    content = _make_parquet(tmp_path / "src.parquet")
    pin = _pin(content)
    cache = tmp_path / "cache"
    target = cache_path(pin, cache)
    target.parent.mkdir(parents=True)
    target.write_bytes(content)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("não deveria baixar")

    assert fetch(pin, cache, transport=httpx.MockTransport(handler)) == target


def test_fetch_rejects_wrong_hash_and_removes_file(tmp_path: Path) -> None:
    content = _make_parquet(tmp_path / "src.parquet")
    pin = _pin(content, sha256="0" * 64)
    cache = tmp_path / "cache"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content))
    with pytest.raises(DatasetIntegrityError):
        fetch(pin, cache, transport=transport)
    assert not cache_path(pin, cache).exists()
    assert list(cache_path(pin, cache).parent.glob("*")) == []


def test_load_rows_parses_logs_list(tmp_path: Path) -> None:
    parquet = tmp_path / "t.parquet"
    _make_parquet(parquet)
    rows = load_rows(parquet)
    assert len(rows) == 1
    row = rows[0]
    assert row.id == 7
    assert row.changed_files == ["a.py", "b.py"]
    assert [(s.step_name, s.log) for s in row.logs] == [("build", "boom"), ("test", "ok")]
