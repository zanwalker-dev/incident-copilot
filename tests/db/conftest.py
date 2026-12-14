"""Fixtures dos testes de banco: um schema novo por teste, migrado e descartado no fim.

Usa só `allow_hosts` (sem `enable_socket`): o pytest-socket dá precedência ao
`enable_socket` e ignoraria a restrição de hosts.

Atenção: o libpq (psycopg) conecta em C e ignora o pytest-socket. A restrição a
localhost para o banco é feita por `_require_local`, aplicada em `db_url`.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import ConnectionPool

from incident_copilot.online.db import make_pool, migrate

REQUIRE_DB_ENV_VAR = "INCIDENT_COPILOT_REQUIRE_DB"
_HERE = Path(__file__).parent
_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def _require_local(url: str) -> None:
    """Falha se o banco não for local (host local, vazio ou socket unix)."""
    host = str(conninfo_to_dict(url).get("host") or "")
    for part in host.split(","):
        if part not in _LOCAL_HOSTS and not part.startswith("/"):
            pytest.fail("DATABASE_URL dos testes de banco deve apontar para o host local")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if Path(item.path).is_relative_to(_HERE):
            item.add_marker(pytest.mark.db)
            item.add_marker(pytest.mark.allow_hosts(["127.0.0.1", "::1"]))


@pytest.fixture
def require_local() -> Callable[[str], None]:
    return _require_local


@pytest.fixture
def db_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        _require_local(url)
        return url
    message = "DATABASE_URL não definida"
    if os.environ.get(REQUIRE_DB_ENV_VAR) == "1":
        pytest.fail(f"{message} e {REQUIRE_DB_ENV_VAR}=1")
    pytest.skip(message)


@pytest.fixture
def db_schema(db_url: str) -> Iterator[str]:
    """Schema vazio `t_<uuid>`, descartado no fim."""
    name = f"t_{uuid.uuid4().hex}"
    with psycopg.connect(db_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            yield name
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def schema_conninfo(db_url: str, schema: str) -> str:
    return make_conninfo(db_url, options=f"-c search_path={schema}")


@pytest.fixture
def db_schema_conninfo(db_url: str, db_schema: str) -> str:
    """Conninfo que aponta o `search_path` para o schema do teste."""
    return schema_conninfo(db_url, db_schema)


@pytest.fixture
def db_conn(db_schema_conninfo: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(db_schema_conninfo, autocommit=True) as conn:
        migrate(conn)
        yield conn


@pytest.fixture
def db_pool(db_schema_conninfo: str) -> Iterator[ConnectionPool]:
    """Pool cujas conexões usam o schema do teste (para claims concorrentes)."""
    pool = make_pool(db_schema_conninfo)
    try:
        with pool.connection() as conn:
            migrate(conn)
        yield pool
    finally:
        pool.close()
