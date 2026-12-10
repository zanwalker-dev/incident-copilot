"""Limitador de requisições (por minuto e por dia) com estado persistido em JSON."""

import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

_WINDOW = timedelta(seconds=60)


class DailyLimitReached(Exception):
    """Cota diária esgotada; a execução deve parar de forma retomável."""


def _default_clock() -> datetime:
    return datetime.now(UTC)


class RateLimiter:
    """Janela deslizante de 60 s e contador diário (dia em UTC).

    O estado é gravado antes de a requisição sair, pois requisições com erro
    também consomem cota.
    """

    def __init__(
        self,
        state_path: Path,
        *,
        per_minute: int,
        per_day: int,
        clock: Callable[[], datetime] = _default_clock,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._path = state_path
        self._per_minute = per_minute
        self._per_day = per_day
        self._clock = clock
        self._sleep = sleep

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return now.astimezone(UTC)

    def _load(self, today: str) -> tuple[int, list[datetime]]:
        """Lê o estado; arquivo corrompido ou de outro dia recomeça do zero."""
        try:
            data = json.loads(self._path.read_text())
            day, count, recent = data["day"], data["count"], data["recent"]
            if (
                not isinstance(day, str)
                or isinstance(count, bool)
                or not isinstance(count, int)
                or count < 0
                or not isinstance(recent, list)
            ):
                return 0, []
            stamps = [datetime.fromisoformat(item) for item in recent]
            if any(s.tzinfo is None for s in stamps):
                return 0, []
        except (OSError, ValueError, KeyError, TypeError):
            return 0, []
        if day != today:
            return 0, []
        return count, [s.astimezone(UTC) for s in stamps]

    def _save(self, today: str, count: int, recent: list[datetime]) -> None:
        payload = {"day": today, "count": count, "recent": [s.isoformat() for s in recent]}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_text(json.dumps(payload))
        os.replace(tmp, self._path)

    def used_today(self) -> int:
        today = self._now().date().isoformat()
        return self._load(today)[0]

    def acquire(self) -> None:
        """Registra e persiste uma requisição; bloqueia se a janela do minuto estiver cheia."""
        now = self._now()
        today = now.date().isoformat()
        count, recent = self._load(today)
        if count >= self._per_day:
            raise DailyLimitReached(f"daily limit of {self._per_day} requests reached")

        in_window = [s for s in recent if s > now - _WINDOW]
        if len(in_window) >= self._per_minute:
            # Espera o registro que libera uma vaga na janela.
            blocking = sorted(in_window)[len(in_window) - self._per_minute]
            self._sleep(max(0.0, (blocking + _WINDOW - now).total_seconds()))
            now = self._now()
            new_today = now.date().isoformat()
            if new_today != today:  # virou o dia UTC durante a espera
                today, count, recent = new_today, 0, []

        recent = [s for s in [*recent, now] if s > now - _WINDOW]
        self._save(today, count + 1, recent)
