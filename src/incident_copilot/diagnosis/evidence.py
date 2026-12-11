"""Conferência literal das citações de evidência contra o contexto enviado ao LLM."""

import re

from incident_copilot.context.build import Context
from incident_copilot.models import Diagnosis

# Mínimo de caracteres não-espaço de uma citação.
MIN_EVIDENCE_CHARS = 12

_NUMBERING = re.compile(r"^\d{4,}\| ?")
_MARKERS = re.compile(r"\[truncated\]|\[REDACTED\]|\.\.\.")
_GUTTER = re.compile(r"^(?:L\d+ |    )\|")


def normalize(text: str) -> str:
    """Remove numeração e gutter de diff por linha e colapsa todo espaço em branco."""
    lines = []
    for line in text.splitlines():
        line = _NUMBERING.sub("", line, count=1)
        line = _GUTTER.sub("", line, count=1)
        lines.append(line)
    return " ".join(" ".join(lines).split())


def find_invalid_evidence(
    diagnosis: Diagnosis, context: Context, *, min_chars: int = MIN_EVIDENCE_CHARS
) -> list[str]:
    """Devolve as citações (originais, na ordem) ausentes da seção indicada ou curtas demais."""
    sections = {
        "log": normalize(context.log_text),
        "diff": normalize(context.diff_text),
    }
    invalid: list[str] = []
    for item in diagnosis.evidence:
        needle = normalize(item.quote)
        # Marcadores de truncamento e máscara não contam como conteúdo.
        meaningful = _MARKERS.sub("", needle).replace(" ", "")
        too_short = len(meaningful) < min_chars
        if too_short or needle not in sections[item.source]:
            invalid.append(item.quote)
    return invalid
