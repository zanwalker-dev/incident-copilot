from pathlib import Path

from incident_copilot.context.build import Context, build_context
from incident_copilot.diagnosis.evidence import find_invalid_evidence, normalize
from incident_copilot.models import Category, Diagnosis, Evidence

FIXTURE = Path(__file__).parents[1] / "data" / "failures" / "t001-sample"


def _ctx() -> Context:
    log = (FIXTURE / "log.txt").read_text()
    diff = (FIXTURE / "diff.patch").read_text()
    return build_context(log, diff, token_budget=2000)


def _diag(*evidence: Evidence) -> Diagnosis:
    return Diagnosis(
        category=Category.TEST_ASSERTION,
        root_cause="x",
        suspected_files=[],
        evidence=list(evidence),
        confidence=0.5,
        needs_human=False,
    )


def _log(quote: str) -> Evidence:
    return Evidence(source="log", quote=quote)


def test_literal_quote_found() -> None:
    quote = "Failed: DID NOT RAISE <class 'ValueError'>"
    assert find_invalid_evidence(_diag(_log(quote)), _ctx()) == []


def test_quote_with_line_prefix_found() -> None:
    ctx = build_context("E   assert -10 >= 0\n", "", token_budget=2000)
    assert find_invalid_evidence(_diag(_log("0012| E   assert -10 >= 0")), ctx) == []
    assert find_invalid_evidence(_diag(_log("0002| E   assert -10 >= 0")), ctx) == []


def test_multiline_quote_found() -> None:
    quote = "def test_negative_percent_rejected():\n        coupon = Coupon(code='NEG', percent=-5)"
    assert find_invalid_evidence(_diag(_log(quote)), _ctx()) == []


def test_whitespace_differences_tolerated() -> None:
    quote = "E     Failed:   DID NOT RAISE   <class 'ValueError'>"
    assert find_invalid_evidence(_diag(_log(quote)), _ctx()) == []


def test_short_quote_rejected() -> None:
    ctx = _ctx()
    assert "E" in ctx.log_text and "error" in ctx.log_text
    diag = _diag(_log("E"), _log("error"))
    assert find_invalid_evidence(diag, ctx) == ["E", "error"]


def test_quote_in_wrong_section_rejected() -> None:
    ctx = _ctx()
    quote = 'raise ValueError(f"percentual invalido: {coupon.percent}")'
    assert find_invalid_evidence(_diag(Evidence(source="diff", quote=quote)), ctx) == []
    assert find_invalid_evidence(_diag(_log(quote)), ctx) == [quote]


def test_diff_quote_with_gutter_found() -> None:
    quote = "L41 |     if coupon.expired:"
    ctx = _ctx()
    assert find_invalid_evidence(_diag(Evidence(source="diff", quote=quote)), ctx) == []


def test_quote_of_masked_secret_rejected() -> None:
    secret = "gh" + "p_" + "a1" * 16 + "FAKE"
    ctx = build_context(f"ERROR token={secret}\n", "", token_budget=2000)
    assert "[REDACTED]" in ctx.log_text
    assert find_invalid_evidence(_diag(_log(f"ERROR token={secret}")), ctx) == [
        f"ERROR token={secret}"
    ]


def test_normalize_strips_prefixes_and_collapses() -> None:
    assert normalize("0012| a   b\n0013| c") == "a b c"
    assert normalize("L41 |   x\n    |-  y") == "x - y"


def test_marker_only_quotes_are_invalid() -> None:
    ctx = build_context("[REDACTED] [REDACTED]\n... [truncated]\n", "", token_budget=2000)
    for quote in ("[REDACTED] [REDACTED]", "... [truncated]"):
        assert find_invalid_evidence(_diag(_log(quote)), ctx) == [quote]


def test_quote_with_marker_inside_and_enough_text_is_valid() -> None:
    line = "token=[REDACTED] failed for user alice"
    ctx = build_context(line + "\n", "", token_budget=2000)
    assert find_invalid_evidence(_diag(_log(line)), ctx) == []
