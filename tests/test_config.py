from pathlib import Path

import pytest
from pydantic import ValidationError

from incident_copilot.config import Settings, api_key, load_settings

DATA = Path(__file__).parent / "data" / "config"
REPO_TOML = Path(__file__).parent.parent / "incident-copilot.toml"


def _write(tmp_path: Path, model: str, fallbacks: str = "[]") -> Path:
    path = tmp_path / "cfg.toml"
    path.write_text(
        f'[llm]\nmodel = "{model}"\nfallback_models = {fallbacks}\n'
        "[limits]\n[diagnosis]\n"
        '[eval]\nreference_model = "r"\nprice_input_per_mtok = 1.0\nprice_output_per_mtok = 2.0\n'
    )
    return path


def test_loads_valid_file() -> None:
    s = load_settings(DATA / "valid.toml", env={})
    assert s.llm.model == "test/model-a:free"
    assert s.llm.fallback_models == ["test/model-b:free"]
    assert s.llm.mode == "record"
    assert s.llm.temperature == 0.2
    assert s.llm.max_tokens == 900
    assert s.limits.requests_per_minute == 10
    assert s.limits.requests_per_day == 30
    assert s.diagnosis.max_calls_per_failure == 2
    assert s.diagnosis.context_token_budget == 4000
    assert s.eval.reference_model == "test/reference"
    assert s.eval.price_output_per_mtok == 7.5


def test_rejects_non_free_model(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match=":free"):
        load_settings(_write(tmp_path, "openai/gpt-4o"), env={})


def test_rejects_non_free_fallback(tmp_path: Path) -> None:
    path = _write(tmp_path, "a/b:free", '["openai/gpt-4o"]')
    with pytest.raises(ValidationError, match=":free"):
        load_settings(path, env={})


def test_env_overrides_mode() -> None:
    s = load_settings(DATA / "valid.toml", env={"INCIDENT_COPILOT_LLM_MODE": "live"})
    assert s.llm.mode == "live"


def test_defaults_match_design(tmp_path: Path) -> None:
    s = load_settings(_write(tmp_path, "a/b:free"), env={})
    assert s.limits.requests_per_day == 50
    assert s.limits.requests_per_minute == 20
    assert s.diagnosis.max_calls_per_failure == 3
    assert s.diagnosis.context_token_budget == 6000
    assert s.llm.mode == "replay"


def test_repo_config_loads() -> None:
    s = load_settings(REPO_TOML, env={})
    assert isinstance(s, Settings)
    assert s.llm.model.endswith(":free")


def test_api_key() -> None:
    assert api_key({"OPENROUTER_API_KEY": "k"}) == "k"
    assert api_key({"OPENROUTER_API_KEY": ""}) is None
    assert api_key({}) is None


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "a/b:free")
    path.write_text(path.read_text().replace("[limits]\n", "[limits]\nrequest_per_day = 5\n"))
    with pytest.raises(ValidationError, match="request_per_day"):
        load_settings(path, env={})
