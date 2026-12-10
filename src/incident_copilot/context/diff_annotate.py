"""Anotação de diffs com o número da linha no arquivo novo."""

import re

_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NO_GUTTER = "    |"


def annotate_diff(diff: str) -> str:
    """Prefixa linhas de hunk com `L{n} |` (contexto/adição) ou `    |` (remoção).

    Cabeçalhos e a marcação `\\ No newline` ficam inalterados. A contagem de
    linhas do hunk evita confundir remoções como `--- x` com cabeçalhos.
    """
    out: list[str] = []
    new_no = 0
    old_left = 0
    new_left = 0
    for line in diff.splitlines():
        if old_left > 0 or new_left > 0:
            if line.startswith("\\"):
                out.append(line)
                continue
            if line.startswith("-"):
                old_left -= 1
                out.append(f"{_NO_GUTTER}{line}")
                continue
            if line.startswith("+"):
                new_left -= 1
            else:  # contexto (inclui linha vazia sem o espaço inicial)
                old_left -= 1
                new_left -= 1
            out.append(f"L{new_no} |{line}")
            new_no += 1
            continue
        match = _HUNK.match(line)
        if match:
            old_left = int(match.group(1)) if match.group(1) is not None else 1
            new_left = int(match.group(3)) if match.group(3) is not None else 1
            new_no = int(match.group(2))
        out.append(line)
    return "\n".join(out) + ("\n" if diff.endswith("\n") else "")
