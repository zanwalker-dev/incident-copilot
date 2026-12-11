from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import yaml

from incident_copilot.lca.assemble import assemble_log
from incident_copilot.lca.cases import import_cases, load_real_cases
from incident_copilot.lca.dataset import LcaRow, LcaStep
from incident_copilot.models import Category

FIX_DIFF = (
    "diff --git a/src/app/core.py b/src/app/core.py\n"
    "--- a/src/app/core.py\n"
    "+++ b/src/app/core.py\n"
    "@@ -10,3 +10,3 @@\n"
    " a\n"
    "-b\n"
    "+c\n"
    " d\n"
)


def make_row(n: int, repo: str = "repo", difficulty: int = 0) -> LcaRow:
    return LcaRow(
        id=n,
        difficulty=difficulty,
        repo_owner=f"owner{n}",
        repo_name=f"{repo}{n}",
        head_branch=f"branch-{n}",
        contributor=f"contrib-{n}",
        sha_fail=f"{n:040d}",
        sha_success=f"{n + 1000:040d}",
        commit_link=f"https://github.com/owner{n}/{repo}{n}/commit/{n}",
        diff=FIX_DIFF,
        changed_files=["src/app/core.py"],
        logs=[LcaStep(step_name="Test", log=f"AssertionError no caso {n}")],
    )


def rows3() -> list[LcaRow]:
    return [make_row(1), make_row(2, difficulty=1), make_row(3, difficulty=2)]


def write_parquet(path: Path, rows: list[LcaRow]) -> None:
    pq.write_table(pa.Table.from_pylist([r.model_dump() for r in rows]), path)


def read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def test_import_writes_truth_label_source_split(tmp_path: Path) -> None:
    written = import_cases(rows3(), tmp_path)
    assert written == ["lca-1", "lca-2", "lca-3"]
    case_dir = tmp_path / "cases" / "lca-1"
    truth = read(case_dir / "truth.yaml")
    assert truth == {
        "id": "lca-1",
        "files": [{"path": "src/app/core.py", "lines": [11, 11]}],
        "fix_kind": "code",
    }
    assert read(case_dir / "label.yaml") == {
        "status": "unlabeled",
        "category": None,
        "accepted_categories": [],
        "note": "",
    }
    source = read(case_dir / "source.yaml")
    assert source == {
        "repo_owner": "owner1",
        "repo_name": "repo1",
        "head_branch": "branch-1",
        "sha_fail": f"{1:040d}",
        "sha_success": f"{1001:040d}",
        "commit_link": "https://github.com/owner1/repo1/commit/1",
        "difficulty": 0,
    }
    split = read(tmp_path / "split.yaml")
    assert split["seed"] == 20261211
    assert split["dev_size"] == 20
    assert split["repo_rule_broken"] == []
    assert set(split["assignment"]) == {"lca-1", "lca-2", "lca-3"}
    assert set(split["assignment"].values()) <= {"dev", "test"}
    everything = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.yaml"))
    assert "contrib-" not in everything
    assert "AssertionError" not in everything


def test_import_keeps_existing_labels(tmp_path: Path) -> None:
    import_cases(rows3(), tmp_path)
    label = tmp_path / "cases" / "lca-2" / "label.yaml"
    label.write_text(
        "status: labeled\ncategory: lint\naccepted_categories: []\nnote: revisado\n",
        encoding="utf-8",
    )
    import_cases(rows3(), tmp_path, force=True)
    assert read(label)["status"] == "labeled"
    assert read(label)["note"] == "revisado"


def test_import_without_force_keeps_existing_truth(tmp_path: Path) -> None:
    import_cases(rows3(), tmp_path)
    truth = tmp_path / "cases" / "lca-1" / "truth.yaml"
    truth.write_text("editado\n", encoding="utf-8")
    assert import_cases(rows3(), tmp_path) == []
    assert truth.read_text(encoding="utf-8") == "editado\n"
    assert import_cases(rows3(), tmp_path, force=True) == ["lca-1", "lca-2", "lca-3"]
    assert read(truth)["id"] == "lca-1"


def test_load_real_cases_has_empty_diff_and_no_source_fields(tmp_path: Path) -> None:
    rows = rows3()
    parquet = tmp_path / "test.parquet"
    write_parquet(parquet, rows)
    root = tmp_path / "real"
    import_cases(rows, root)
    (root / "cases" / "lca-1" / "label.yaml").write_text(
        "status: labeled\ncategory: test_assertion\naccepted_categories: [lint]\nnote: ''\n",
        encoding="utf-8",
    )
    cases = load_real_cases(parquet, root, split="all")
    assert [c.id for c in cases] == ["lca-1", "lca-2", "lca-3"]
    for case, row in zip(cases, rows, strict=True):
        assert case.diff == ""
        assert case.meta is None
        assert case.log == assemble_log(row).text
        dumped = repr(case.truth) + repr(case.real) + case.diff
        for value in (
            row.repo_owner,
            row.repo_name,
            row.head_branch,
            row.contributor,
            row.sha_fail,
            row.sha_success,
            row.commit_link,
        ):
            assert value not in dumped
    first, second = cases[0], cases[1]
    assert first.truth.category is Category.TEST_ASSERTION
    assert first.truth.accepted_categories == [Category.LINT]
    assert first.truth.files[0].lines == (11, 11)
    assert first.truth.root_cause == "" and first.truth.fix_hint == ""
    assert first.real is not None and first.real.label_status == "labeled"
    assert second.truth.category is None
    assert second.real is not None
    assert second.real.label_status == "unlabeled"
    assert second.real.fix_kind == "code"
    assert second.real.difficulty == 1
    assert second.real.truncated is False


def test_load_real_cases_filters_by_split(tmp_path: Path) -> None:
    rows = rows3()
    parquet = tmp_path / "test.parquet"
    write_parquet(parquet, rows)
    import_cases(rows, tmp_path)
    split = read(tmp_path / "split.yaml")
    assignment: dict[str, str] = split["assignment"]
    dev = load_real_cases(parquet, tmp_path, split="dev")
    test = load_real_cases(parquet, tmp_path, split="test")
    assert {c.id for c in dev} == {k for k, v in assignment.items() if v == "dev"}
    assert {c.id for c in test} == {k for k, v in assignment.items() if v == "test"}
    assert all(c.real is not None and c.real.split == "dev" for c in dev)
    assert len(dev) + len(test) == 3
