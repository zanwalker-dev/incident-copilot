import socket
from urllib.parse import urlparse

import psycopg
import pytest
from psycopg_pool import ConnectionPool
from pytest_socket import SocketBlockedError, SocketConnectBlockedError
from typer.testing import CliRunner

from incident_copilot.cli import app
from incident_copilot.online.db import migrate, pending_migrations


def test_migrate_applies_all_then_nothing(db_conn: psycopg.Connection) -> None:
    # db_conn já migrou uma vez; um schema novo mostra o primeiro resultado.
    assert migrate(db_conn) == []
    assert pending_migrations(db_conn) == []
    versions = [r[0] for r in db_conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]
    assert versions == ["0001_jobs", "0002_diagnoses"]


def test_migrate_on_empty_schema_returns_versions(db_schema_conninfo: str) -> None:
    with psycopg.connect(db_schema_conninfo, autocommit=True) as conn:
        assert pending_migrations(conn) == ["0001_jobs", "0002_diagnoses"]
        assert migrate(conn) == ["0001_jobs", "0002_diagnoses"]
        assert migrate(conn) == []


@pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")
def test_db_tests_cannot_reach_external_hosts(db_conn: psycopg.Connection) -> None:
    with pytest.raises((SocketBlockedError, SocketConnectBlockedError)):
        socket.create_connection(("1.1.1.1", 443), timeout=1)


def test_cli_db_migrate_does_not_echo_url(
    db_url: str, db_schema_conninfo: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_schema_conninfo)
    password = urlparse(db_url).password
    assert password
    first = CliRunner().invoke(app, ["db", "migrate"])
    assert first.exit_code == 0, first.output
    assert "0001_jobs" in first.output and "0002_diagnoses" in first.output
    second = CliRunner().invoke(app, ["db", "migrate"])
    assert second.exit_code == 0
    assert "nada a aplicar" in second.output
    assert password not in first.output + second.output
    assert "postgresql://" not in first.output + second.output


def test_pool_uses_test_schema(db_pool: ConnectionPool) -> None:
    with db_pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone() == (0,)
