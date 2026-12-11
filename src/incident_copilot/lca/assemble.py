"""Montagem do log único de um caso real a partir dos passos que falharam."""

import re
from dataclasses import dataclass

from incident_copilot.context.redact import mask_personal, mask_secrets
from incident_copilot.lca.dataset import LcaRow

LOG_CAP_BYTES = 2_000_000
HEAD_BYTES = 500_000
TAIL_BYTES = 1_500_000

ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass(frozen=True)
class AssembledLog:
    text: str
    truncated: bool
    omitted_bytes: int


def _head_lines(lines: list[str], budget: int) -> int:
    """Quantas linhas iniciais cabem no orçamento (contando o `\\n` de cada uma)."""
    used = 0
    count = 0
    for line in lines:
        size = len(line.encode("utf-8")) + 1
        if used + size > budget:
            break
        used += size
        count += 1
    return count


def _tail_lines(lines: list[str], budget: int) -> int:
    """Quantas linhas finais cabem no orçamento (contando o `\\n` de cada uma)."""
    used = 0
    count = 0
    for line in reversed(lines):
        size = len(line.encode("utf-8")) + 1
        if used + size > budget:
            break
        used += size
        count += 1
    return count


def assemble_log(row: LcaRow, *, cap_bytes: int = LOG_CAP_BYTES) -> AssembledLog:
    parts: list[str] = []
    for step in row.logs:
        parts.append(f"Failed step: {step.step_name}")
        parts.append(step.log)
    text = "\n".join(parts)
    text = ANSI_PATTERN.sub("", text)
    text = mask_personal(mask_secrets(text))

    total = len(text.encode("utf-8"))
    if total <= cap_bytes:
        return AssembledLog(text=text, truncated=False, omitted_bytes=0)

    # Mantém a proporção 1:3 entre início e fim (500 mil / 1,5 milhão no teto padrão).
    head_budget = cap_bytes * HEAD_BYTES // LOG_CAP_BYTES
    tail_budget = cap_bytes - head_budget
    lines = text.split("\n")
    n_head = _head_lines(lines, head_budget)
    n_tail = min(_tail_lines(lines, tail_budget), len(lines) - n_head)
    head = lines[:n_head]
    tail = lines[len(lines) - n_tail :]
    kept = sum(len(line.encode("utf-8")) + 1 for line in head + tail)
    omitted = max(total + 1 - kept, 0)
    marker = f"[... {omitted} bytes omitidos na importação ...]"
    return AssembledLog(
        text="\n".join([*head, marker, *tail]),
        truncated=True,
        omitted_bytes=omitted,
    )
