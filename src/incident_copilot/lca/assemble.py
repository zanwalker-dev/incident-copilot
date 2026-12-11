"""Montagem do log único de um caso real a partir dos passos que falharam."""

import re
from dataclasses import dataclass

from incident_copilot.context.redact import mask_personal, mask_secrets
from incident_copilot.lca.dataset import LcaRow

LOG_CAP_BYTES = 2_000_000
HEAD_BYTES = 500_000
TAIL_BYTES = 1_500_000

ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


MAX_LINE_CHARS = 4_000


@dataclass(frozen=True)
class AssembledLog:
    """Log montado. `omitted_bytes` conta só o teto de bytes. Linhas maiores que
    `MAX_LINE_CHARS` são substituídas inteiras, antes da máscara, e contadas em
    `omitted_lines` (o que também marca `truncated`)."""

    text: str
    truncated: bool
    omitted_bytes: int
    omitted_lines: int = 0


def _omit_long_lines(text: str) -> tuple[str, int]:
    """Substitui linhas gigantes inteiras, pois a máscara é quadrática nelas.

    Cortar uma linha poderia partir um segredo ao meio; omitir inteira não vaza.
    """
    omitted = 0
    out: list[str] = []
    for line in text.split("\n"):
        if len(line) > MAX_LINE_CHARS:
            line = f"[linha de {len(line)} caracteres omitida na importação]"
            omitted += 1
        out.append(line)
    return "\n".join(out), omitted


def _head_lines(lines: list[str], budget: int) -> tuple[list[str], int]:
    """Linhas iniciais que cabem no orçamento e os bytes cobertos do original.

    Se nem a primeira linha cabe, usa um pedaço dela em bytes.
    """
    used = 0
    kept: list[str] = []
    for line in lines:
        size = len(line.encode("utf-8")) + 1
        if used + size > budget:
            break
        used += size
        kept.append(line)
    if kept or not lines:
        return kept, used
    piece = lines[0].encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return [piece], len(piece.encode("utf-8"))


def _tail_lines(lines: list[str], budget: int) -> tuple[list[str], int]:
    """Linhas finais que cabem no orçamento e os bytes cobertos do original.

    Se nem a última linha cabe, usa o fim dela em bytes.
    """
    used = 0
    kept: list[str] = []
    for line in reversed(lines):
        size = len(line.encode("utf-8")) + 1
        if used + size > budget:
            break
        used += size
        kept.append(line)
    kept.reverse()
    if kept or not lines:
        return kept, used
    piece = lines[-1].encode("utf-8")[-budget:].decode("utf-8", errors="ignore")
    return [piece], len(piece.encode("utf-8"))


def assemble_log(row: LcaRow, *, cap_bytes: int = LOG_CAP_BYTES) -> AssembledLog:
    parts: list[str] = []
    for step in row.logs:
        parts.append(f"Failed step: {step.step_name}")
        parts.append(step.log)
    text = "\n".join(parts)
    text = ANSI_PATTERN.sub("", text)
    text, omitted_lines = _omit_long_lines(text)
    text = mask_personal(mask_secrets(text))

    total = len(text.encode("utf-8"))
    if total <= cap_bytes:
        return AssembledLog(
            text=text,
            truncated=omitted_lines > 0,
            omitted_bytes=0,
            omitted_lines=omitted_lines,
        )

    # Mantém a proporção 1:3 entre início e fim (500 mil / 1,5 milhão no teto padrão).
    head_budget = cap_bytes * HEAD_BYTES // LOG_CAP_BYTES
    tail_budget = cap_bytes - head_budget
    lines = text.split("\n")
    head, head_bytes = _head_lines(lines, head_budget)
    rest = lines[len(head) :] if head_bytes else lines
    tail, tail_bytes = _tail_lines(rest, tail_budget)
    omitted_bytes = max(total - head_bytes - tail_bytes, 0)
    marker = f"[... {omitted_bytes} bytes omitidos na importação ...]"
    return AssembledLog(
        text="\n".join([*head, marker, *tail]),
        truncated=True,
        omitted_bytes=omitted_bytes,
        omitted_lines=omitted_lines,
    )
