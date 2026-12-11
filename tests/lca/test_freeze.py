from pathlib import Path

import pytest

from incident_copilot.config import load_settings
from incident_copilot.lca.freeze import NotFrozenError, check_frozen, write_freeze

ROOT = Path(__file__).parents[2]


def test_check_frozen_missing_or_mismatch_raises(tmp_path: Path) -> None:
    settings = load_settings(ROOT / "incident-copilot.real.toml", env={})
    path = tmp_path / "frozen.yaml"
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a", "b"], path)
    write_freeze(settings, ["a", "b"], path)
    check_frozen(settings, ["b", "a"], path)
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a", "c"], path)
    changed = settings.model_copy(
        update={"diagnosis": settings.diagnosis.model_copy(update={"include_diff": True})}
    )
    with pytest.raises(NotFrozenError):
        check_frozen(changed, ["a", "b"], path)


def test_real_config_differs_only_in_three_keys() -> None:
    main = load_settings(ROOT / "incident-copilot.toml", env={})
    real = load_settings(ROOT / "incident-copilot.real.toml", env={})
    assert real.llm.recordings_dir == Path("evals/real/recordings")
    assert real.llm.store_request_body is False
    assert real.diagnosis.include_diff is False
    normalized = real.model_copy(
        update={
            "llm": real.llm.model_copy(
                update={
                    "recordings_dir": main.llm.recordings_dir,
                    "store_request_body": main.llm.store_request_body,
                }
            ),
            "diagnosis": real.diagnosis.model_copy(update={"include_diff": True}),
        }
    )
    assert normalized == main
