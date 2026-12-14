"""Comentário de diagnóstico para o GitHub; toda saída do modelo é dado não confiável."""

import re
import unicodedata
from urllib.parse import quote

from incident_copilot.online.store import DiagnosisRecord

MAX_ROOT_CAUSE = 1000
MAX_COMMENT = 6000
MAX_FILES = 5
MAX_EVIDENCE = 5
MAX_QUOTE = 500

_REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_SHA_RE = re.compile(r"[0-9a-f]{40}")

# Ordem importa: a URL vem antes das menções, para não partir "@" ou "#" dentro dela.
_ACTIVE_RE = re.compile(
    r"(?i:(?:https?|ftp)://\S+|www\.\S+)"
    r"|[\w.-]+/[\w.-]+#\d+"
    r"|@[\w-]+(?:/[\w.-]+)?"
    r"|#\d+"
    r"|(?i:GH-\d+)"
)
_MD_SPECIALS = set("\\`*_[]()#!|~$")
_HTML = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}


def marker(run_id: int, run_attempt: int) -> str:
    return f"<!-- incident-copilot:run={run_id}:attempt={run_attempt} -->"


def _clean(text: str) -> str:
    """Remove controles e caracteres invisíveis (formato), exceto a quebra de linha."""
    return "".join(
        c for c in text if c == "\n" or unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Co"}
    )


def _html(text: str) -> str:
    return "".join(_HTML.get(c, c) for c in text)


def _escape(text: str) -> str:
    """Escapa HTML e Markdown de um trecho de texto comum."""
    return "".join("\\" + c if c in _MD_SPECIALS else c for c in _html(text))


def _code(text: str) -> str:
    """Inline code: sem crases e sem quebra de linha; o conteúdo não recebe escape Markdown."""
    flat = _clean(text).replace("`", "").replace("\n", " ").strip()
    return f"`{flat}`" if flat else ""


def _neutralize(text: str) -> str:
    """Menções, referências e URLs viram inline code; o resto é escapado."""
    text = re.sub(r"\s*\n\s*", " ", _clean(text)).strip()
    parts: list[str] = []
    pos = 0
    for m in _ACTIVE_RE.finditer(text):
        parts.append(_escape(text[pos : m.start()]))
        parts.append(_code(m.group(0)))
        pos = m.end()
    parts.append(_escape(text[pos:]))
    return "".join(parts)


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _normalize_path(path: str) -> str:
    path = _clean(path).strip()
    while path.startswith(("./", "/")):
        path = path[2:] if path.startswith("./") else path[1:]
    return path


def _file_line(path: str, line: int | None, repo: str, sha: str, paths: frozenset[str]) -> str:
    norm = _normalize_path(path)
    linkable = norm in paths and ".." not in norm.split("/")
    if linkable:
        label = f"{norm}:{line}" if line is not None else norm
        anchor = f"#L{line}" if line is not None else ""
        url = f"https://github.com/{repo}/blob/{sha}/{quote(norm, safe='/')}{anchor}"
        text = f"[{_escape(label)}]({url})"
    else:
        text = _code(norm) or "`(vazio)`"
    if line is None:
        text += " (linha não informada no log)"
    elif not linkable:
        text += f" (linha {line})"
    return f"- {text}"


def _fence(quote_text: str) -> str:
    # Dentro do bloco o texto fica literal (o GitHub não interpreta nem decodifica entidades).
    body = _truncate(_clean(quote_text), MAX_QUOTE)
    longest = max((len(m) for m in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{body}\n{fence}"


def render_comment(record: DiagnosisRecord, *, paths: frozenset[str]) -> str:
    """Renderiza o comentário; só o marcador da última linha é válido.

    Quem publica só reconhece o marcador quando ele é a última linha do corpo do
    comentário; um marcador forjado dentro de um bloco de evidência não gera dedupe falso.
    """
    if record.status not in {"ok", "unverified"} or record.diagnosis is None:
        raise ValueError(f"status sem comentário: {record.status}")
    repo, sha = record.repo, record.head_sha
    if not _REPO_RE.fullmatch(repo) or not _SHA_RE.fullmatch(sha):
        raise ValueError("repo ou sha inválido")
    d = record.diagnosis

    condition = "só log" if record.condition == "log_only" else "log + diff"
    checked = "Evidências conferidas" if record.status == "ok" else "evidências não conferidas"
    info = (
        f"Categoria: {_code(str(d.category.value))} · Confiança: {round(d.confidence * 100)}% · "
        f"Condição: {condition} · {checked}"
    )
    if d.needs_human:
        info += " · Precisa de revisão humana"
    files = [
        _file_line(f.path, f.line_start, repo, sha, paths) for f in d.suspected_files[:MAX_FILES]
    ]
    evidence = [_fence(e.quote) for e in d.evidence[:MAX_EVIDENCE]]
    # Os links são montados só pelo código, com repo e sha já validados.
    origin = (
        f"Repositório: {_code(repo)} · Commit [{sha[:7]}](https://github.com/{repo}/commit/{sha})"
        f" · [Execução {record.run_id}](https://github.com/{repo}/actions/runs/{record.run_id})"
        f" (tentativa {record.run_attempt})"
    )
    footer = f"modelo {_code(record.model)}"
    tail = f"{footer}\n{marker(record.run_id, record.run_attempt)}"
    raw_cause = _truncate(_clean(d.root_cause), MAX_ROOT_CAUSE)

    def build(cause: str, n_files: int, n_evidence: int) -> str:
        blocks = [
            "**incident-copilot** · diagnóstico automático (não revisado por humanos)",
            origin,
            f"{info}\nCausa provável: {_neutralize(cause)}",
        ]
        if n_files:
            blocks.append("Arquivos suspeitos:\n" + "\n".join(files[:n_files]))
        if n_evidence:
            blocks.append("Evidências:\n" + "\n".join(evidence[:n_evidence]))
        if n_evidence < len(evidence):
            blocks.append("… (evidências omitidas por tamanho)")
        blocks.append(tail)
        return "\n\n".join(blocks)

    n_ev, n_files, cause = len(evidence), len(files), raw_cause
    text = build(cause, n_files, n_ev)
    while len(text) > MAX_COMMENT and n_ev:
        n_ev -= 1
        text = build(cause, n_files, n_ev)
    keep = len(raw_cause)
    while len(text) > MAX_COMMENT and keep > 0:
        keep = max(0, keep - max(1, (len(text) - MAX_COMMENT) // 6))
        cause = raw_cause[:keep].rstrip() + "…"
        text = build(cause, n_files, n_ev)
    while len(text) > MAX_COMMENT and n_files:
        n_files -= 1
        text = build(cause, n_files, n_ev)
    return text
