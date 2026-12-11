import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from incident_copilot.evals.cases import load_case, load_cases
from incident_copilot.models import Category, Diagnosis, Evidence, FileRef

DATA = Path(__file__).parent.parent / "data" / "failures"


def _copy_sample(tmp_path: Path, name: str = "t001-sample") -> Path:
    dest = tmp_path / name
    shutil.copytree(DATA / "t001-sample", dest)
    return dest


def test_load_sample_case() -> None:
    case = load_case(DATA / "t001-sample")
    assert case.id == "t001-sample"
    assert case.truth.category is Category.TEST_ASSERTION
    assert case.truth.files[0].path == "src/freight/coupons.py"
    assert case.truth.files[0].lines == (40, 48)
    assert "test_negative_percent_rejected" in case.log
    assert case.diff.startswith("diff --git")
    assert case.meta is not None
    assert case.meta.collected_at.tzinfo is not None
    assert case.meta.injection is False


def test_truth_id_must_match_folder(tmp_path: Path) -> None:
    folder = _copy_sample(tmp_path)
    truth = folder / "truth.yaml"
    truth.write_text(truth.read_text(encoding="utf-8").replace("t001-sample", "outro"))
    with pytest.raises(ValueError, match="outro"):
        load_case(folder)


def test_missing_file_names_the_file(tmp_path: Path) -> None:
    folder = _copy_sample(tmp_path)
    (folder / "diff.patch").unlink()
    with pytest.raises(FileNotFoundError, match=r"diff\.patch"):
        load_case(folder)


def test_load_cases_sorted_and_filtered(tmp_path: Path) -> None:
    for name in ("t003-c", "t001-sample", "t002-b"):
        folder = _copy_sample(tmp_path, name)
        truth = folder / "truth.yaml"
        truth.write_text(truth.read_text(encoding="utf-8").replace("t001-sample", name))
    (tmp_path / "README.md").write_text("ignorado")
    assert [c.id for c in load_cases(tmp_path)] == ["t001-sample", "t002-b", "t003-c"]
    assert [c.id for c in load_cases(tmp_path, only=["t003-c"])] == ["t003-c"]
    with pytest.raises(ValueError, match="t999"):
        load_cases(tmp_path, only=["t999"])


def _diagnosis(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "category": Category.LINT,
        "root_cause": "x",
        "suspected_files": [FileRef(path="a.py")],
        "evidence": [Evidence(source="log", quote="some quote here")],
        "confidence": 0.5,
        "needs_human": False,
    }
    data.update(overrides)
    return data


def test_diagnosis_rejects_empty_evidence() -> None:
    with pytest.raises(ValidationError):
        Diagnosis.model_validate(_diagnosis(evidence=[]))


def test_diagnosis_rejects_confidence_above_one() -> None:
    with pytest.raises(ValidationError):
        Diagnosis.model_validate(_diagnosis(confidence=1.5))
