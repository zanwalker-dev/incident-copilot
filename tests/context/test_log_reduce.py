"""Testes da redução de log de CI."""

from pathlib import Path

from incident_copilot.context.log_reduce import ERROR_MARKERS, reduce_log

DATA = Path(__file__).parent.parent / "data" / "logs"
TS = "2026-12-10T12:00:00.0000000Z"


def _read(name: str) -> str:
    return (DATA / name).read_text()


def _line(text: str) -> str:
    return f"ci\tTests\t{TS} {text}"


def test_strips_prefixes_timestamps_and_ansi() -> None:
    raw = "\n".join(
        [
            _line("\x1b[31mhello\x1b[0m"),
            f"{TS} sem prefixo",
            "texto puro",
        ]
    )
    out = reduce_log(raw)
    assert out.splitlines() == ["hello", "sem prefixo", "texto puro"]


def test_drops_runner_setup_groups() -> None:
    out = reduce_log(_read("pytest_failed.txt"))
    assert "Set up job" not in out
    assert "actions/checkout" not in out
    assert "Complete job" not in out
    assert "##[group]" not in out
    assert "##[endgroup]" not in out
    assert "Run pytest -q" in out


def test_keeps_window_around_markers() -> None:
    raw = _read("pytest_failed.txt")
    out = reduce_log(raw)
    assert "E   assert -10 >= 0" in out
    assert "Traceback (most recent call last):" in out
    assert len(out.splitlines()) <= len(raw.splitlines()) / 2


def test_merges_overlapping_windows() -> None:
    lines = [f"l{i}" for i in range(30)]
    lines[10] = "Traceback a"
    lines[13] = "FAILED b"
    out = reduce_log("\n".join(lines), context_lines=3, tail_lines=1).splitlines()
    assert out[0] == "... [7 lines omitted]"
    assert out[1:11] == lines[7:17]
    assert out[11] == "... [12 lines omitted]"
    assert out[12:] == [lines[29]]
    assert out.count("Traceback a") == 1
    assert out.count("FAILED b") == 1


def test_no_markers_keeps_tail() -> None:
    raw = _read("pip_failed.txt")
    assert not any(m in raw for m in ERROR_MARKERS)
    out = reduce_log(raw)
    assert out
    assert "Retrying step 49" in out


def test_omission_marker_counts_lines() -> None:
    lines = [f"l{i}" for i in range(100)]
    lines[50] = "ERROR boom"
    out = reduce_log("\n".join(lines), context_lines=2, tail_lines=5).splitlines()
    assert out[0] == "... [48 lines omitted]"
    assert out[1:6] == lines[48:53]
    assert out[6] == "... [42 lines omitted]"
    assert out[7:] == lines[95:]


def test_empty_input() -> None:
    assert reduce_log("") == ""


def test_ruff_log_keeps_error() -> None:
    out = reduce_log(_read("ruff_failed.txt"))
    assert "F841" in out


def test_unclosed_dropped_group_does_not_swallow_error_line() -> None:
    raw = "\n".join(
        [
            "##[group]Set up job",
            "Current runner version",
            "##[error]Process completed with exit code 1.",
            "linha depois do erro",
        ]
    )
    out = reduce_log(raw, tail_lines=0)
    assert "##[error]Process completed with exit code 1." in out
    assert "linha depois do erro" in out
    assert "Current runner version" not in out


def test_dropped_group_ends_at_next_group() -> None:
    raw = "\n".join(["##[group]Set up job", "ruido", "##[group]Run pytest", "conteudo"])
    out = reduce_log(raw)
    assert "ruido" not in out
    assert "Run pytest" in out
    assert "conteudo" in out


def test_lone_error_annotation_is_a_marker() -> None:
    lines = [f"linha {i}" for i in range(100)]
    lines[50] = "##[error]boom"
    out = reduce_log("\n".join(lines), context_lines=1, tail_lines=0)
    assert "##[error]boom" in out
    assert "linha 49" in out
    assert "linha 10" not in out
