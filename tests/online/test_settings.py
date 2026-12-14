from pathlib import Path

import pytest
from pydantic import ValidationError

from incident_copilot.config import load_settings
from incident_copilot.evals.runner import config_hash
from incident_copilot.online.settings import (
    MissingEnv,
    OnlineSettings,
    QueueSettings,
    load_online_env,
)

REPO_TOML = Path(__file__).parent.parent.parent / "incident-copilot.toml"


def test_online_defaults_and_toml_section() -> None:
    s = load_settings(REPO_TOML, env={})
    assert s.online.allowed_repos == ["zanwalker-dev/incident-copilot-sandbox"]
    assert s.online.publish == "off"
    assert s.online.recovery_window_hours == 48
    assert s.online.max_diff_bytes == 1_000_000
    assert s.queue.lease_seconds == 600
    assert s.queue.backoff_seconds == [60, 300, 1500]
    assert s.queue.max_attempts == 3


def test_publish_rejects_other_values() -> None:
    with pytest.raises(ValidationError):
        OnlineSettings.model_validate({"publish": "issue"})


def test_sections_forbid_extra_keys() -> None:
    with pytest.raises(ValidationError):
        OnlineSettings.model_validate({"nope": 1})
    with pytest.raises(ValidationError):
        QueueSettings.model_validate({"nope": 1})


def test_config_hash_unchanged_by_online_sections() -> None:
    s = load_settings(REPO_TOML, env={})
    before = config_hash(s, ["f001"])
    changed = s.model_copy(
        update={
            "online": OnlineSettings(allowed_repos=["a/b"], publish="comment"),
            "queue": QueueSettings(lease_seconds=1, max_attempts=9),
        }
    )
    assert config_hash(changed, ["f001"]) == before


def test_load_online_env_requires_comment_token_only_when_publishing() -> None:
    env = {"DATABASE_URL": "postgresql://u:secret-pw@h/db", "GITHUB_WEBHOOK_SECRET": "whs"}
    loaded = load_online_env(env, need_comment=False)
    assert loaded.database_url == "postgresql://u:secret-pw@h/db"
    assert loaded.webhook_secret == "whs"
    assert loaded.read_token is None
    assert loaded.comment_token is None
    with pytest.raises(MissingEnv) as exc:
        load_online_env(env, need_comment=True)
    assert exc.value.name == "GITHUB_COMMENT_TOKEN"
    assert "GITHUB_COMMENT_TOKEN" in str(exc.value)
    assert "secret-pw" not in str(exc.value)
    assert "whs" not in str(exc.value)


def test_missing_database_url_raises() -> None:
    with pytest.raises(MissingEnv) as exc:
        load_online_env({}, need_comment=False)
    assert exc.value.name == "DATABASE_URL"
    with pytest.raises(MissingEnv):
        load_online_env({"DATABASE_URL": ""}, need_comment=False)


def test_settings_have_no_issue_number() -> None:
    assert "issue_number" not in OnlineSettings.model_fields
    ok = OnlineSettings.model_validate({"publish": "comment"})
    assert ok.publish == "comment"
    with pytest.raises(ValidationError):
        OnlineSettings.model_validate({"publish": "comment", "issue_number": 7})


def test_comment_token_not_read_without_need_comment() -> None:
    env = {"DATABASE_URL": "postgresql://x", "GITHUB_COMMENT_TOKEN": "ghs_secret"}
    assert load_online_env(env, need_comment=False).comment_token is None
    assert load_online_env(env, need_comment=True).comment_token == "ghs_secret"
