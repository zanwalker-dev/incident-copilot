"""Download verificado e leitura do dataset JetBrains CI builds repair."""

import hashlib
import os
import tempfile
from pathlib import Path

import httpx
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import yaml
from pydantic import BaseModel

CACHE_ENV_VAR = "INCIDENT_COPILOT_LCA_CACHE"
DEFAULT_PIN_PATH = Path("evals/real/dataset.yaml")
_CHUNK = 1 << 20


class DatasetIntegrityError(Exception):
    """O arquivo baixado não tem o sha256 fixado."""


class DatasetPin(BaseModel):
    repo: str
    revision: str
    path: str
    sha256: str
    url: str


class LcaStep(BaseModel):
    step_name: str
    log: str


class LcaRow(BaseModel):
    id: int
    difficulty: int
    repo_owner: str
    repo_name: str
    head_branch: str
    contributor: str
    sha_fail: str
    sha_success: str
    commit_link: str
    diff: str
    changed_files: list[str]
    logs: list[LcaStep]


def load_pin(path: Path = DEFAULT_PIN_PATH) -> DatasetPin:
    return DatasetPin.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def default_cache_root() -> Path:
    env = os.environ.get(CACHE_ENV_VAR)
    return Path(env) if env else Path.home() / ".cache" / "incident-copilot" / "lca"


def cache_path(pin: DatasetPin, cache_root: Path) -> Path:
    return cache_root / pin.revision / "test.parquet"


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(
    pin: DatasetPin, cache_root: Path, *, transport: httpx.BaseTransport | None = None
) -> Path:
    """Baixa a revisão fixa para o cache e confere o sha256; reaproveita o cache válido."""
    target = cache_path(pin, cache_root)
    if target.exists():
        if _sha256_of(target) == pin.sha256:
            return target
        target.unlink()  # cache corrompido: baixa de novo
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/datasets/{pin.repo}/resolve/{pin.revision}/{pin.path}"
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".part")
    tmp = Path(tmp_name)
    try:
        with (
            os.fdopen(fd, "wb") as out,
            httpx.Client(transport=transport, follow_redirects=True, timeout=60.0) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            for chunk in response.iter_bytes(_CHUNK):
                out.write(chunk)
        if _sha256_of(tmp) != pin.sha256:
            raise DatasetIntegrityError(
                f"sha256 diferente do fixado para {pin.repo}@{pin.revision}; arquivo descartado"
            )
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def load_rows(parquet: Path) -> list[LcaRow]:
    """Lê as linhas do parquet; chame só com um arquivo já verificado por fetch."""
    table = pq.read_table(parquet)
    return [LcaRow.model_validate(record) for record in table.to_pylist()]
