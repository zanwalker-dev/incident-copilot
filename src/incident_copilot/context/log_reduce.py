"""Redução de logs de CI para caber no orçamento de contexto do LLM."""

import re

ERROR_MARKERS: tuple[str, ...] = (
    "Traceback",
    "FAILED",
    "error:",
    "::error",
    "E   ",
    "Error:",
    "ERROR",
)

# Anotação de erro do GitHub Actions, tratada como marcador adicional.
_ALL_MARKERS = (*ERROR_MARKERS, "##[error]")

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_PREFIX = re.compile(r"^[^\t\n]*\t[^\t\n]*\t")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?")
_GROUP = "##[group]"
_ENDGROUP = "##[endgroup]"
_DROPPED_GROUPS = (
    "Set up job",
    "Run actions/",
    "Run astral-sh/setup-uv",
    "Complete job",
    "Post ",
)


def _clean(line: str) -> str:
    line = _ANSI.sub("", line)
    line = _PREFIX.sub("", line, count=1)
    return _TIMESTAMP.sub("", line, count=1)


def _strip_groups(lines: list[str]) -> list[str]:
    """Remove grupos de setup do runner; mantém o conteúdo dos demais."""
    result: list[str] = []
    dropping = False
    for line in lines:
        if dropping:
            if line.startswith(_ENDGROUP):
                dropping = False
                continue
            # Grupo sem endgroup: termina no próximo grupo ou numa linha de erro.
            if not line.startswith(_GROUP) and not any(m in line for m in _ALL_MARKERS):
                continue
            dropping = False
        if line.startswith(_GROUP):
            title = line[len(_GROUP) :]
            if title.startswith(_DROPPED_GROUPS):
                dropping = True
                continue
            result.append(title)
            continue
        if line.startswith(_ENDGROUP):
            continue
        result.append(line)
    return result


def reduce_log(raw: str, *, context_lines: int = 15, tail_lines: int = 40) -> str:
    """Reduz o log mantendo janelas ao redor de marcadores de erro e o final."""
    if not raw:
        return ""
    lines = _strip_groups([_clean(line) for line in raw.splitlines()])
    total = len(lines)
    if total == 0:
        return ""

    ranges: list[tuple[int, int]] = []  # intervalos [início, fim) ordenados
    for idx, line in enumerate(lines):
        if any(marker in line for marker in _ALL_MARKERS):
            ranges.append((max(0, idx - context_lines), min(total, idx + context_lines + 1)))
    if tail_lines > 0:
        ranges.append((max(0, total - tail_lines), total))
    ranges.sort()

    merged: list[tuple[int, int]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    out: list[str] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            out.append(f"... [{start - cursor} lines omitted]")
        out.extend(lines[start:end])
        cursor = end
    if cursor < total:
        out.append(f"... [{total - cursor} lines omitted]")
    return "\n".join(out)
