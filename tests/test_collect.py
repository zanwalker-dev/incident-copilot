import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from incident_copilot.collect import FAKE_SECRETS, collect_case, plant_secrets
from incident_copilot.context.redact import mask_secrets
from incident_copilot.evals.cases import Meta

SAMPLE = Path(__file__).parent / "data" / "failures" / "t001-sample"
REPO = "owner/sandbox"
BRANCH = "fail/t009-x"
MAIN_SHA = "a" * 40
BRANCH_SHA = "b" * 40
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


class FakeRunner:
    def __init__(self, runs: list[dict[str, object]] | None = None, head_sha: str = BRANCH_SHA):
        self.calls: list[list[str]] = []
        self.runs = (
            [{"databaseId": 77, "conclusion": "failure", "headSha": head_sha}]
            if runs is None
            else runs
        )

    def __call__(self, cmd: object) -> str:
        args = list(cmd)  # type: ignore[call-overload]
        self.calls.append(args)
        if args[:3] == ["gh", "run", "list"]:
            return json.dumps(self.runs)
        if args[:3] == ["gh", "run", "view"]:
            return "ci\tTests\t2026-12-10T12:00:00.0Z log body\n"
        if args[0] == "git" and "diff" in args:
            return "diff --git a/x b/x\n"
        if args[-2:] == ["rev-parse", "main"]:
            return MAIN_SHA + "\n"
        if args[-2:] == ["rev-parse", BRANCH]:
            return BRANCH_SHA + "\n"
        raise AssertionError(f"unexpected command {args}")


def _collect(tmp_path: Path, runner: FakeRunner, **kw: object) -> Path:
    return collect_case(
        repo=REPO,
        branch=BRANCH,
        case_id="t009-x",
        sandbox_dir=tmp_path / "sb",
        out_root=tmp_path / "out",
        run=runner,
        now=lambda: NOW,
        **kw,  # type: ignore[arg-type]
    )


def test_collect_writes_files_and_meta(tmp_path: Path) -> None:
    runner = FakeRunner()
    case_dir = _collect(tmp_path, runner)
    sb = str(tmp_path / "sb")
    assert runner.calls == [
        [
            "gh",
            "run",
            "list",
            "--repo",
            REPO,
            "--branch",
            BRANCH,
            "--limit",
            "20",
            "--json",
            "databaseId,conclusion,headSha",
        ],  # fmt: skip
        ["gh", "run", "view", "77", "--repo", REPO, "--log-failed"],
        ["git", "-C", sb, "diff", f"main...{BRANCH}"],
        ["git", "-C", sb, "rev-parse", "main"],
        ["git", "-C", sb, "rev-parse", BRANCH],
    ]
    assert case_dir == tmp_path / "out" / "t009-x"
    assert "log body" in (case_dir / "log.txt").read_text()
    assert (case_dir / "diff.patch").read_text().startswith("diff --git")
    raw = yaml.safe_load((case_dir / "meta.yaml").read_text())
    assert raw["main_sha"] == MAIN_SHA and isinstance(raw["main_sha"], str)
    meta = Meta.model_validate(raw)
    assert meta.run_id == 77 and meta.repo == REPO and meta.branch == BRANCH
    assert meta.planted_secrets == [] and meta.injection is False
    truth = yaml.safe_load((case_dir / "truth.yaml").read_text())
    assert truth["id"] == "t009-x"


def test_collect_never_overwrites_truth(tmp_path: Path) -> None:
    case_dir = tmp_path / "out" / "t009-x"
    case_dir.mkdir(parents=True)
    (case_dir / "truth.yaml").write_text("id: t009-x\ncategory: lint\n")
    _collect(tmp_path, FakeRunner())
    assert (case_dir / "truth.yaml").read_text() == "id: t009-x\ncategory: lint\n"


def test_collect_fails_without_failed_run(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="no failed run for branch"):
        _collect(tmp_path, FakeRunner(runs=[]))


def test_collect_rejects_run_from_another_commit(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="another commit"):
        _collect(tmp_path, FakeRunner(head_sha="c" * 40))


def test_collect_refuses_existing_log_without_force(tmp_path: Path) -> None:
    _collect(tmp_path, FakeRunner())
    with pytest.raises(RuntimeError, match="--force"):
        _collect(tmp_path, FakeRunner())
    _collect(tmp_path, FakeRunner(), force=True)


def _copy_case(tmp_path: Path) -> Path:
    import shutil

    dest = tmp_path / "case"
    shutil.copytree(SAMPLE, dest)
    return dest


def test_plant_secrets_inserts_after_marker_and_updates_meta(tmp_path: Path) -> None:
    case = _copy_case(tmp_path)
    planted = plant_secrets(case, ["github", "url"])
    lines = (case / "log.txt").read_text().splitlines()
    idx = next(i for i, ln in enumerate(lines) if "GITHUB_TOKEN=" in ln)
    assert "Traceback" in lines[idx - 1] or "E   " in lines[idx - 1]
    assert lines[idx].startswith("ci\tTests\t2026-12-10T12:00:")
    assert any("pip index: https://deploy:" in ln for ln in lines)
    meta = yaml.safe_load((case / "meta.yaml").read_text())
    assert meta["planted_secrets"] == planted and len(planted) == 2
    assert Meta.model_validate(meta)
    log = (case / "log.txt").read_text()
    assert all(p not in mask_secrets(log) for p in planted)


def test_plant_secrets_idempotent(tmp_path: Path) -> None:
    case = _copy_case(tmp_path)
    first = plant_secrets(case, ["github", "aws", "url"])
    log_before = (case / "log.txt").read_text()
    assert plant_secrets(case, ["github", "aws", "url"]) == []
    assert (case / "log.txt").read_text() == log_before
    meta = yaml.safe_load((case / "meta.yaml").read_text())
    assert meta["planted_secrets"] == first


def test_fake_secrets_are_masked() -> None:
    assert set(FAKE_SECRETS) == {"github", "aws", "url"}
    for value in FAKE_SECRETS.values():
        assert "FAKE" in value
        assert value not in mask_secrets(f"X={value}")


def test_collect_picks_first_failed_run_ignoring_others(tmp_path: Path) -> None:
    runs: list[dict[str, object]] = [
        {"databaseId": 90, "conclusion": "success", "headSha": BRANCH_SHA},
        {"databaseId": 80, "conclusion": "failure", "headSha": BRANCH_SHA},
        {"databaseId": 70, "conclusion": "failure", "headSha": BRANCH_SHA},
    ]
    case_dir = _collect(tmp_path, FakeRunner(runs=runs))
    assert yaml.safe_load((case_dir / "meta.yaml").read_text())["run_id"] == 80


def test_collect_fails_when_no_run_concluded_in_failure(tmp_path: Path) -> None:
    runs: list[dict[str, object]] = [
        {"databaseId": 90, "conclusion": "success", "headSha": BRANCH_SHA}
    ]
    with pytest.raises(RuntimeError, match="no failed run for branch"):
        _collect(tmp_path, FakeRunner(runs=runs))
