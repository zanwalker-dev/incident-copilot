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
LINE_KEEP_CHARS = 2_000
LINE_WINDOW_EXTRA = 500
_NO_SPACE_TRIM = 64


@dataclass(frozen=True)
class AssembledLog:
    """Log montado. `omitted_bytes` conta só o teto de bytes; linhas encurtadas
    antes da máscara ficam em `shortened_lines` (e também marcam `truncated`)."""

    text: str
    truncated: bool
    omitted_bytes: int
    shortened_lines: int = 0


def _mask(text: str) -> str:
    return mask_personal(mask_secrets(text))


def _drop_partial_word(text: str, *, at_end: bool) -> str:
    """Remove a palavra parcial na borda do corte.

    Sem nenhum espaço no trecho (linha sem palavras), remove só `_NO_SPACE_TRIM`
    caracteres da borda, em vez de descartar tudo.
    """
    stripped = re.sub(r"\S+$" if at_end else r"^\S+", "", text)
    if stripped.strip():
        return stripped
    return text[:-_NO_SPACE_TRIM] if at_end else text[_NO_SPACE_TRIM:]


def _shorten_line(line: str) -> str:
    """Encurta uma linha gigante mascarando antes de cortar.

    Mascara uma janela maior que a parte mantida, corta o texto já mascarado e
    descarta a palavra parcial na borda interna, para que nenhum pedaço de
    segredo cortado ao meio escape da máscara. O N da marca é aproximado: conta
    os caracteres originais não representados na saída.
    """
    window = LINE_KEEP_CHARS + LINE_WINDOW_EXTRA
    head = _mask(line[:window])
    if len(head) > LINE_KEEP_CHARS:
        head = _drop_partial_word(head[:LINE_KEEP_CHARS], at_end=True)
    tail = _mask(line[-window:])
    if len(tail) > LINE_KEEP_CHARS:
        tail = _drop_partial_word(tail[-LINE_KEEP_CHARS:], at_end=False)
    removed = max(len(line) - len(head) - len(tail), 0)
    return f"{head} [... {removed} caracteres omitidos na importação ...] {tail}"


def _shorten_long_lines(text: str) -> tuple[str, int]:
    """Encurta linhas gigantes antes da máscara geral (que é quadrática nelas)."""
    shortened = 0
    out: list[str] = []
    for line in text.split("\n"):
        if len(line) > MAX_LINE_CHARS:
            line = _shorten_line(line)
            shortened += 1
        out.append(line)
    return "\n".join(out), shortened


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
    text, shortened = _shorten_long_lines(text)
    text = _mask(text)

    total = len(text.encode("utf-8"))
    if total <= cap_bytes:
        return AssembledLog(
            text=text,
            truncated=shortened > 0,
            omitted_bytes=0,
            shortened_lines=shortened,
        )

    # Mantém a proporção 1:3 entre início e fim (500 mil / 1,5 milhão no teto padrão).
    head_budget = cap_bytes * HEAD_BYTES // LOG_CAP_BYTES
    tail_budget = cap_bytes - head_budget
    lines = text.split("\n")
    head, head_bytes = _head_lines(lines, head_budget)
    rest = lines[len(head) :] if head_bytes else lines
    tail, tail_bytes = _tail_lines(rest, tail_budget)
    omitted = max(total - head_bytes - tail_bytes, 0)
    marker = f"[... {omitted} bytes omitidos na importação ...]"
    return AssembledLog(
        text="\n".join([*head, marker, *tail]),
        truncated=True,
        omitted_bytes=omitted,
        shortened_lines=shortened,
    )
