from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from incident_copilot.config import Settings, load_settings
from incident_copilot.lca.freeze import NotFrozenError, check_frozen, write_freeze

ROOT = Path(__file__).parents[2]
PIN = ROOT / "evals" / "real" / "dataset.yaml"


def fake_git(tree: str = "tree1", status: str = "") -> Callable[[list[str]], str]:
    def run(args: list[str]) -> str:
        if args[0] == "status":
            return status
        assert args == ["rev-parse", "HEAD:src"]
        return tree + "\n"

    return run


def test_check_frozen_missing_or_mismatch_raises(tmp_path: Path) -> None:
    settings = load_settings(ROOT / "incident-copilot.real.toml", env={})
    path = tmp_path / "frozen.yaml"
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a", "b"], path)
    write_freeze(settings, ["a", "b"], path, git=fake_git(), pin_path=PIN)
    check_frozen(settings, ["b", "a"], path, git=fake_git(), pin_path=PIN)
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a", "c"], path, git=fake_git(), pin_path=PIN)
    changed = settings.model_copy(
        update={"diagnosis": settings.diagnosis.model_copy(update={"include_diff": True})}
    )
    with pytest.raises(NotFrozenError):
        check_frozen(changed, ["a", "b"], path, git=fake_git(), pin_path=PIN)


def _frozen(tmp_path: Path) -> tuple[Path, Settings]:
    settings = load_settings(ROOT / "incident-copilot.real.toml", env={})
    path = tmp_path / "frozen.yaml"
    write_freeze(settings, ["a"], path, git=fake_git(), pin_path=PIN)
    return path, settings


def test_freeze_records_src_tree_and_dataset_revision(tmp_path: Path) -> None:
    path, _ = _frozen(tmp_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["src_tree"] == "tree1"
    assert data["dataset_revision"] == "ebf12dad7a97c3c0cdc38705403d8bc8ddde47dc"


def test_check_frozen_all_equal_passes(tmp_path: Path) -> None:
    path, settings = _frozen(tmp_path)
    check_frozen(settings, ["a"], path, git=fake_git(), pin_path=PIN)


def test_check_frozen_refuses_dirty_src(tmp_path: Path) -> None:
    path, settings = _frozen(tmp_path)
    with pytest.raises(NotFrozenError, match="alterações não commitadas"):
        check_frozen(settings, ["a"], path, git=fake_git(status=" M src/x.py\n"), pin_path=PIN)


def test_check_frozen_refuses_different_tree(tmp_path: Path) -> None:
    path, settings = _frozen(tmp_path)
    with pytest.raises(NotFrozenError, match="árvore"):
        check_frozen(settings, ["a"], path, git=fake_git(tree="tree2"), pin_path=PIN)


def test_check_frozen_refuses_different_dataset_revision(tmp_path: Path) -> None:
    path, settings = _frozen(tmp_path)
    pin = tmp_path / "dataset.yaml"
    pin.write_text(PIN.read_text(encoding="utf-8").replace("ebf12dad", "00000000"))
    with pytest.raises(NotFrozenError, match="revisão do dataset"):
        check_frozen(settings, ["a"], path, git=fake_git(), pin_path=pin)


def test_check_frozen_refuses_old_freeze_without_src_tree(tmp_path: Path) -> None:
    path, settings = _frozen(tmp_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    del data["src_tree"]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a"], path, git=fake_git(), pin_path=PIN)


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


def test_check_frozen_without_src_check_ignores_src_but_not_config_or_dataset(
    tmp_path: Path,
) -> None:
    """Em replay, mudanças em src/ não bloqueiam; configuração e dataset continuam travados."""
    path, settings = _frozen(tmp_path)
    dirty = fake_git(tree="tree2", status=" M src/x.py\n")
    check_frozen(settings, ["a"], path, git=dirty, pin_path=PIN, check_src=False)
    with pytest.raises(NotFrozenError):
        check_frozen(settings, ["a", "b"], path, git=dirty, pin_path=PIN, check_src=False)
    other_pin = tmp_path / "dataset.yaml"
    pin = yaml.safe_load(PIN.read_text(encoding="utf-8"))
    pin["revision"] = "0" * 40
    other_pin.write_text(yaml.safe_dump(pin), encoding="utf-8")
    with pytest.raises(NotFrozenError, match="dataset"):
        check_frozen(settings, ["a"], path, git=dirty, pin_path=other_pin, check_src=False)
