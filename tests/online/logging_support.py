"""Apoio compartilhado: restaura os níveis dos loggers mexidos por `configure_logging`.

Não fica num `conftest.py` porque o mypy (sem `__init__.py` nas pastas de teste) acusaria
módulo duplicado com `tests/db/conftest.py`. Cada arquivo registra a fixture com uma linha:
`restore_logging = pytest.fixture(saved_log_levels, name="restore_logging")`.
"""

import logging
from collections.abc import Iterator

LOGGER_NAMES = ("", "httpx", "httpcore")


def saved_log_levels() -> Iterator[None]:
    """Devolve os níveis dos loggers ao fim do teste, para não vazar estado."""
    saved = {name: logging.getLogger(name).level for name in LOGGER_NAMES}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)
