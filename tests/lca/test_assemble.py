from incident_copilot.context.redact import mask_secrets
from incident_copilot.lca.assemble import (
    LOG_CAP_BYTES,
    assemble_log,
)
from incident_copilot.lca.dataset import LcaRow, LcaStep


def make_row(steps: list[tuple[str, str]], **overrides: object) -> LcaRow:
    data: dict[str, object] = {
        "id": 1,
        "difficulty": 0,
        "repo_owner": "owner",
        "repo_name": "repo",
        "head_branch": "main",
        "contributor": "contrib",
        "sha_fail": "a" * 40,
        "sha_success": "b" * 40,
        "commit_link": "https://github.com/owner/repo/commit/abc",
        "diff": "",
        "changed_files": [],
        "logs": [LcaStep(step_name=n, log=log) for n, log in steps],
    }
    data.update(overrides)
    return LcaRow.model_validate(data)


def test_steps_concatenated_with_headers() -> None:
    row = make_row([("Build", "linha 1"), ("Test", "linha 2")])
    result = assemble_log(row)
    assert result.text == "Failed step: Build\nlinha 1\nFailed step: Test\nlinha 2"
    assert result.truncated is False
    assert result.omitted_bytes == 0


def test_ansi_removed() -> None:
    row = make_row([("Build", "\x1b[31mERRO\x1b[0m falhou")])
    assert "\x1b" not in assemble_log(row).text
    assert "ERRO falhou" in assemble_log(row).text


def test_email_and_home_path_masked() -> None:
    row = make_row([("Build", "autor fulano@example.com em /home/fulano/proj")])
    text = assemble_log(row).text
    assert "fulano@example.com" not in text
    assert "[EMAIL]" in text
    assert "/home/fulano" not in text


def test_cap_keeps_head_and_tail_and_marks() -> None:
    lines = [f"linha {i:07d} " + "x" * 40 for i in range(60_000)]
    row = make_row([("Build", "\n".join(lines))])
    assert len("\n".join(lines).encode()) > 3_000_000
    result = assemble_log(row)
    assert result.truncated is True
    assert result.omitted_bytes > 0
    assert f"[... {result.omitted_bytes} bytes omitidos na importação ...]" in result.text
    assert lines[0] in result.text
    assert lines[-1] in result.text
    assert len(result.text.encode()) <= LOG_CAP_BYTES + 200
    # cortes em fronteira de linha: nenhuma linha partida
    for line in result.text.split("\n")[1:]:
        assert line.startswith(("linha ", "[... "))


def test_metadata_never_added() -> None:
    row = make_row([("Build", "falhou")], contributor="zé-dev")
    text = assemble_log(row).text
    for value in ("zé-dev", row.commit_link, row.sha_fail, row.sha_success):
        assert value not in text


def test_huge_line_bytes_slice_when_cap_is_small() -> None:
    row = make_row([("Build", "ERROR\n" + "y" * 3_900 + "FIM")])
    result = assemble_log(row, cap_bytes=1_000)
    assert result.truncated is True
    assert result.text.endswith("FIM")
    assert "Failed step: Build" in result.text
    assert len(result.text.encode()) <= 1_000 + 200


def test_tail_nonempty_when_last_line_exceeds_tail_budget() -> None:
    row = make_row([("Build", "ERROR\n" + "y" * 3_900 + "FIM")])
    result = assemble_log(row, cap_bytes=400)
    assert result.text.endswith("FIM")


_TOKEN = "ghp_" + "A1b2C3d4E5" * 3 + "A1b2C3"
_PASSWORD = "password=hunter2xyz"
_EMAIL = "alice.smith@example.com"


def test_token_fixture_is_really_masked() -> None:
    assert len(_TOKEN) == 40
    assert _TOKEN not in mask_secrets(_TOKEN)
    assert "A1b2C3d4E5" not in mask_secrets(_TOKEN)


def test_long_line_omitted_whole_with_secrets_inside() -> None:
    for position in (0, 1_990, 2_010, 3_990, 5_000):
        line = "w " * 3_000
        line = line[:position] + f" {_TOKEN} {_PASSWORD} {_EMAIL} " + line[position:]
        row = make_row([("Build", f"antes ERRO\n{line}\ndepois {_EMAIL}")])
        result = assemble_log(row)
        for fragment in ("ghp_", "A1b2C3", "hunter2", "xyz", "alice", "smith", "example"):
            assert fragment not in result.text, (position, fragment)
        assert f"[linha de {len(line)} caracteres omitida na importação]" in result.text
        assert "antes ERRO" in result.text
        assert "depois [EMAIL]" in result.text
        assert result.omitted_lines == 1
        assert result.truncated is True


def test_normal_line_kept() -> None:
    result = assemble_log(make_row([("Build", "a" * 3_000)]))
    assert result.omitted_lines == 0
    assert result.truncated is False
    assert "a" * 3_000 in result.text


def test_three_mb_single_line_becomes_marker() -> None:
    line = "INICIO" + "x" * 3_000_000 + "FIM"
    result = assemble_log(make_row([("Build", line)]))
    assert result.text == (
        f"Failed step: Build\n[linha de {len(line)} caracteres omitida na importação]"
    )
    assert result.truncated is True
    assert result.omitted_bytes == 0


def test_long_lines_and_cap_report_lines_and_bytes_separately() -> None:
    normal = [f"linha {i:04d} " + "x" * 40 for i in range(200)]
    log_lines = [*normal[:100], "L" * 5_000, "M" * 4_500, *normal[100:]]
    row = make_row([("Build", "\n".join(log_lines))])
    expected_pre_cap = "\n".join(
        [
            "Failed step: Build",
            *normal[:100],
            "[linha de 5000 caracteres omitida na importação]",
            "[linha de 4500 caracteres omitida na importação]",
            *normal[100:],
        ]
    )
    total = len(expected_pre_cap.encode())
    cap = 2_000
    assert total > cap

    result = assemble_log(row, cap_bytes=cap)

    assert result.truncated is True
    assert result.omitted_lines == 2
    marker = f"[... {result.omitted_bytes} bytes omitidos na importação ...]"
    head_text, tail_text = result.text.split(f"\n{marker}\n")
    assert expected_pre_cap.startswith(head_text + "\n")
    assert expected_pre_cap.endswith("\n" + tail_text)
    kept = len(head_text.encode()) + 1 + len(tail_text.encode()) + 1
    assert result.omitted_bytes == total - kept
