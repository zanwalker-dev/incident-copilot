"""Gabarito de arquivo e linha derivado do diff da correção de um caso real."""

import re
from dataclasses import dataclass
from typing import Literal

FixKind = Literal["code", "test_only", "other"]

_HEADER_SAME = re.compile(r"^diff --git a/(.+) b/\1$")
_HEADER_ANY = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")


@dataclass(frozen=True)
class DerivedFile:
    path: str
    lines: tuple[int, int] | None


def is_test_file(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    if any(part in ("tests", "test") for part in parts):
        return True
    return (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def fix_kind(changed_files: list[str]) -> FixKind:
    if any(f.endswith(".py") and not is_test_file(f) for f in changed_files):
        return "code"
    if any(is_test_file(f) for f in changed_files):
        return "test_only"
    return "other"


def _header_path(line: str) -> str:
    match = _HEADER_SAME.match(line) or _HEADER_ANY.match(line)
    return match.group(1) if match else ""


def _parse_hunk(
    body: list[str], start: int, old_count: int, new_count: int, ranges: list[tuple[int, int]]
) -> int:
    """Consome o corpo de um hunk; devolve quantas linhas leu."""
    old_line = start
    # No formato `-0,0` o contador de linhas "antes" aponta para o ponto de inserção.
    if old_count == 0:
        old_line = start + 1
    prev = ""
    consumed = 0
    for raw in body:
        if old_count <= 0 and new_count <= 0 and not raw.startswith("\\"):
            break
        consumed += 1
        tag = raw[:1]
        if tag == "\\":
            continue
        if tag == "-":
            if prev == "-":
                first, _ = ranges[-1]
                ranges[-1] = (first, old_line)
            else:
                ranges.append((old_line, old_line))
            old_line += 1
            old_count -= 1
        elif tag == "+":
            if prev not in ("-", "+"):
                point = max(old_line - 1, 1)
                ranges.append((point, point))
            new_count -= 1
        else:
            old_line += 1
            old_count -= 1
            new_count -= 1
        prev = tag if tag in ("-", "+") else " "
    return consumed


def derive_files(fix_diff: str) -> list[DerivedFile]:
    """Faixas de linhas do lado "antes" de cada arquivo alterado pela correção."""
    # Só `\n` separa linhas: `splitlines()` também quebraria em \x0c, U+2028, `\r` solto etc.
    lines = fix_diff.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    result: list[DerivedFile] = []
    i = 0
    while i < len(lines):
        if not lines[i].startswith("diff --git "):
            i += 1
            continue
        path = _header_path(lines[i])
        is_new = False
        ranges: list[tuple[int, int]] = []
        i += 1
        while i < len(lines) and not lines[i].startswith("diff --git "):
            line = lines[i].rstrip("\r")
            hunk = _HUNK.match(line)
            if hunk:
                old_count = int(hunk.group(2)) if hunk.group(2) is not None else 1
                new_count = int(hunk.group(3)) if hunk.group(3) is not None else 1
                i += 1
                i += _parse_hunk(lines[i:], int(hunk.group(1)), old_count, new_count, ranges)
                continue
            if line.startswith("rename from "):
                path = line[len("rename from ") :]
            elif line == "--- /dev/null":
                is_new = True
            elif line.startswith("--- a/"):
                path = line[len("--- a/") :].split("\t")[0]
            i += 1
        if is_new or not ranges:
            result.append(DerivedFile(path, None))
        else:
            result.extend(DerivedFile(path, r) for r in ranges)
    return result
