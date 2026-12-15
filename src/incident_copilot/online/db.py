"""Acesso ao Postgres do modo online: pool e migrações SQL versionadas."""

from importlib import resources

import psycopg
from psycopg_pool import ConnectionPool

MIGRATIONS_PACKAGE = "incident_copilot.online.migrations"

MIGRATE_LOCK_KEY = 7_402_001  # chave arbitrária do lock consultivo das migrações

_CREATE_VERSIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def make_pool(database_url: str, *, min_size: int = 1, max_size: int = 4) -> ConnectionPool:
    """Cria e abre um pool de conexões em autocommit."""
    pool = ConnectionPool(
        database_url,
        min_size=min_size,
        max_size=max_size,
        kwargs={"autocommit": True},
        open=False,
    )
    pool.open(wait=True, timeout=10)  # falha rápido com o banco fora do ar (padrão: 30 s)
    return pool


def _available() -> dict[str, str]:
    """Versões (nome do arquivo sem `.sql`) e seus SQLs, em ordem."""
    files = [f for f in resources.files(MIGRATIONS_PACKAGE).iterdir() if f.name.endswith(".sql")]
    return {
        f.name.removesuffix(".sql"): f.read_text(encoding="utf-8")
        for f in sorted(files, key=lambda f: f.name)
    }


def _applied(conn: psycopg.Connection) -> set[str]:
    conn.execute(_CREATE_VERSIONS_TABLE)
    return {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}


def pending_migrations(conn: psycopg.Connection) -> list[str]:
    """Versões ainda não aplicadas, em ordem."""
    applied = _applied(conn)
    return [version for version in _available() if version not in applied]


def migrate(conn: psycopg.Connection) -> list[str]:
    """Aplica as migrações pendentes, cada uma em sua transação; devolve as versões aplicadas.

    Espera uma conexão em autocommit. Um lock consultivo de transação serializa
    execuções concorrentes; a versão é conferida de novo depois de obtê-lo.
    """
    available = _available()
    done: list[str] = []
    for version in pending_migrations(conn):
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATE_LOCK_KEY,))
            if conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s", (version,)
            ).fetchone():
                continue
            conn.execute(available[version].encode())
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
        done.append(version)
    return done
