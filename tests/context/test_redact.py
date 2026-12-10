"""Testes da máscara de segredos. Tokens falsos são montados por concatenação."""

from pathlib import Path

import pytest

from incident_copilot.context.redact import REDACTED, mask_secrets

GH = "gh" + "p_" + "a1" * 18
GH_FAKE = "gh" + "p_" + "a1" * 16 + "FAKE"
GH_PAT = "github" + "_pat_" + "A1b2" * 6
AWS = "AK" + "IA" + "FAKE" * 4
SK = "sk-" + "or-v1-" + "x" * 32

CASES = [
    (f"token is {GH} ok", f"token is {REDACTED} ok"),
    (f"pat {GH_PAT} end", f"pat {REDACTED} end"),
    (f"key {AWS} end", f"key {REDACTED} end"),
    (f"key {SK} end", f"key {REDACTED} end"),
    ("Authorization: Bearer abc.DEF-123_xyz", f"Authorization: Bearer {REDACTED}"),
    (
        "clone https://user:s3cr3t@github.com/org/repo.git",
        f"clone https://{REDACTED}@github.com/org/repo.git",
    ),
    ("api_key=abc123", f"api_key={REDACTED}"),
    ("API-KEY: abc123", f"API-KEY: {REDACTED}"),
    ("token: abc123", f"token: {REDACTED}"),
    ("SECRET = hunter2", f"SECRET = {REDACTED}"),
    ("password=hunter2 next", f"password={REDACTED} next"),
    ('{"api_key": "abc123"}', f'{{"api_key": {REDACTED}}}'),
    ('{"password": "hunter2"}', f'{{"password": {REDACTED}}}'),
    ('"token":"abc"', f'"token":{REDACTED}'),
    ('password: "two words" end', f"password: {REDACTED} end"),
    ("AWS_SECRET_ACCESS_KEY=abc", f"AWS_SECRET_ACCESS_KEY={REDACTED}"),
    ("secret_key=abc", f"secret_key={REDACTED}"),
    ("GITHUB_TOKEN=abc", f"GITHUB_TOKEN={REDACTED}"),
    ("access_token: abc", f"access_token: {REDACTED}"),
    ("x-api-key: abc", f"x-api-key: {REDACTED}"),
    ("TOKEN='x y' z", f"TOKEN={REDACTED} z"),
]


@pytest.mark.parametrize(("raw", "expected"), CASES)
def test_masks_pattern(raw: str, expected: str) -> None:
    assert mask_secrets(raw) == expected


def test_masks_fake_suffixed_tokens() -> None:
    out = mask_secrets(f"leak {GH_FAKE}")
    assert GH_FAKE not in out
    assert REDACTED in out


def test_keeps_normal_log_lines() -> None:
    line = "FAILED tests/test_coupons.py::test_negative - AssertionError"
    assert mask_secrets(line) == line


@pytest.mark.parametrize(("raw", "_"), CASES)
def test_idempotent(raw: str, _: str) -> None:
    once = mask_secrets(raw)
    assert mask_secrets(once) == once


def test_fixture_log_has_no_false_positives() -> None:
    log = Path(__file__).parents[1] / "data/failures/t001-sample/log.txt"
    for line in log.read_text(encoding="utf-8").splitlines():
        assert mask_secrets(line) == line
