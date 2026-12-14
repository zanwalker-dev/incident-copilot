from datetime import UTC, datetime, timedelta

import pytest
from queue_contract import CONTRACTS, Advance, ContractQueue

from incident_copilot.online.queue import InMemoryJobQueue
from incident_copilot.online.settings import QueueSettings


@pytest.mark.parametrize(
    ("contract", "settings"), CONTRACTS, ids=[c.__name__ for c, _ in CONTRACTS]
)
def test_contract(contract, settings: QueueSettings) -> None:  # type: ignore[no-untyped-def]
    current = [datetime(2026, 1, 1, tzinfo=UTC)]
    queue = InMemoryJobQueue(settings, lambda: current[0])

    def advance(seconds: float) -> None:
        current[0] += timedelta(seconds=seconds)

    q: ContractQueue = queue  # type: ignore[assignment]
    adv: Advance = advance
    contract(q, adv)
