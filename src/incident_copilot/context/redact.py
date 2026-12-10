"""Máscara de segredos aplicada antes de enviar qualquer texto ao LLM.

Funciona apenas por padrões (sem lista de segredos conhecidos).
"""

import re

REDACTED = "[REDACTED]"

# Tokens inteiros: o texto todo vira [REDACTED].
_TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9\-_]{20,}"),
]

_BEARER = re.compile(r"(Bearer\s+)(?!\[REDACTED\])[A-Za-z0-9._~+/=\-]+")
_URL_CREDENTIALS = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://)[^\s/@:]+:[^\s/@]+@")
# Mantém nome e separador; mascara o valor inteiro (inclusive entre aspas).
# Aceita aspas após a chave (JSON) e nomes compostos (AWS_SECRET_ACCESS_KEY).
_ASSIGNMENT = re.compile(
    r"([\w-]*(?:api[_-]?key|token|secret|passw(?:or)?d)[\w-]*[\"']?\s*[=:]\s*)"
    r"(?!\[REDACTED\])(\"[^\"]*\"|'[^']*'|\S+)",
    re.IGNORECASE,
)


def mask_secrets(text: str) -> str:
    """Substitui segredos reconhecidos por [REDACTED]; é idempotente."""
    for pattern in _TOKEN_PATTERNS:
        text = pattern.sub(REDACTED, text)
    text = _BEARER.sub(rf"\1{REDACTED}", text)
    text = _URL_CREDENTIALS.sub(rf"\1{REDACTED}@", text)
    return _ASSIGNMENT.sub(rf"\1{REDACTED}", text)
