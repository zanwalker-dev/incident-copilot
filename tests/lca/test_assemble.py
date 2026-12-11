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


def test_single_huge_line_keeps_both_ends() -> None:
    line = "INICIO" + "x" * 3_000_000 + "FIM"
    result = assemble_log(make_row([("Build", line)]))
    assert result.truncated is True
    assert "INICIO" in result.text
    assert "FIM" in result.text
    assert len(result.text.encode()) <= LOG_CAP_BYTES + 200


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


def test_long_line_shortened_before_masking_and_fast() -> None:
    result = assemble_log(make_row([("Build", "a" * 200_000)]))
    assert result.shortened_lines == 1
    assert result.truncated is True
    assert "caracteres omitidos na importação" in result.text
    assert len(result.text) < 5_000


def test_normal_lines_not_shortened() -> None:
    result = assemble_log(make_row([("Build", "a" * 3_000)]))
    assert result.shortened_lines == 0
    assert result.truncated is False


_TOKEN = "ghp_" + "A1b2C3d4E5" * 3 + "Zq"
_SECRETS = [
    (_TOKEN, ["A1b2C3d4E5", "ghp_A1b2"]),
    ("password=hunter2xyz", ["hunter2", "xyz"]),
    ("alice.smith@example.com", ["alice", "smith", "example"]),
]


def _line_with(secret: str, start: int) -> str:
    filler = "word " * 2_000
    return filler[:start] + secret + " " + filler[: 8_000 - start - len(secret)]


def test_secret_straddling_head_cut_is_masked() -> None:
    for secret, fragments in _SECRETS:
        for offset in (5, 12, len(secret) // 2):
            line = _line_with(secret, 2_000 - offset)
            text = assemble_log(make_row([("Build", line)])).text
            for fragment in fragments:
                assert fragment not in text, (secret, offset, fragment)


def test_secret_straddling_tail_cut_is_masked() -> None:
    for secret, fragments in _SECRETS:
        for offset in (5, 12, len(secret) // 2):
            body = "word " * 2_000
            n = len(body)
            # coloca o segredo para que o corte do fim caia dentro dele
            line = (
                body[: n - 2_000 - (len(secret) - offset)]
                + secret
                + " "
                + body[: 2_000 - offset - 1]
            )
            text = assemble_log(make_row([("Build", line)])).text
            for fragment in fragments:
                assert fragment not in text, (secret, offset, fragment)


def test_masking_is_idempotent_on_masked_text() -> None:
    from incident_copilot.context.redact import mask_personal, mask_secrets

    sample = "token " + _TOKEN + " mail alice.smith@example.com password=hunter2xyz"
    once = mask_personal(mask_secrets(sample))
    assert mask_personal(mask_secrets(once)) == once
