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
_BASIC = re.compile(
    r"(Authorization[\"']?\s*[:=]\s*Basic\s+)(?!\[REDACTED\])[A-Za-z0-9+/=]+",
    re.IGNORECASE,
)
# Credenciais na URL: "usuário:senha@" ou só "token@".
_URL_CREDENTIALS = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://)[^\s/@:]+(?::[^\s/@]+)?@")
# Flag de CLI com o valor separado por espaço: --password hunter2.
_CLI_FLAG = re.compile(
    r"(--[\w-]*(?:api[_-]?key|token|secret|passw(?:or)?d)[\w-]*\s+)"
    r"(?!\[REDACTED\]|-)\S+",
    re.IGNORECASE,
)
# Mantém nome e separador; mascara o valor inteiro (inclusive entre aspas).
# Aceita aspas após a chave (JSON), nomes compostos (AWS_SECRET_ACCESS_KEY),
# aspas escapadas dentro do valor e aspas sem fechamento (vai até o fim da linha).
_ASSIGNMENT = re.compile(
    r"([\w-]*(?:api[_-]?key|token|secret|passw(?:or)?d)[\w-]*[\"']?\s*[=:]\s*)"
    r"(?!\[REDACTED\])"
    r"(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|[\"'][^\n]*|\S+)",
    re.IGNORECASE,
)

EMAIL = "[EMAIL]"
USER = "[USER]"
# TLD só com letras: evita falso positivo em pacotes (lodash@4.17.21).
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
# "runner" é o usuário genérico do GitHub Actions e fica de fora.
_UNIX_HOME = re.compile(r"(/(?:home|Users)/)(?!runner(?:/|\b))[^/\s]+")
# Aceita \\, \\\\ (repr/JSON) e /, em qualquer caixa; preserva os separadores.
_WIN_HOME = re.compile(
    r"([A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/))[^\\/\s]+", re.IGNORECASE
)


def mask_secrets(text: str) -> str:
    """Substitui segredos reconhecidos por [REDACTED]; é idempotente."""
    for pattern in _TOKEN_PATTERNS:
        text = pattern.sub(REDACTED, text)
    text = _BEARER.sub(rf"\1{REDACTED}", text)
    text = _BASIC.sub(rf"\1{REDACTED}", text)
    text = _URL_CREDENTIALS.sub(rf"\1{REDACTED}@", text)
    text = _CLI_FLAG.sub(rf"\1{REDACTED}", text)
    return _ASSIGNMENT.sub(rf"\1{REDACTED}", text)


def mask_personal(text: str) -> str:
    """Troca e-mails e nomes de usuário em caminhos; é idempotente."""
    text = _EMAIL.sub(EMAIL, text)
    text = _UNIX_HOME.sub(rf"\1{USER}", text)
    return _WIN_HOME.sub(lambda m: m.group(1) + USER, text)
