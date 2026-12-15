"""Publicação de no máximo um comentário por falha, no commit que falhou."""

import logging
from typing import Literal

from incident_copilot.online.comment import marker, render_comment
from incident_copilot.online.github import CommitComment, GitHubCommentWriter, GitHubReader
from incident_copilot.online.store import DiagnosisRecord, DiagnosisRepo

logger = logging.getLogger(__name__)


def _find_marker(
    comments: list[CommitComment], marker_line: str, author: str
) -> tuple[int, str] | None:
    """Primeiro comentário de `author` cuja última linha é exatamente o marcador.

    Comentário de outra conta nunca conta: em repositório público qualquer um comenta
    no commit e poderia forjar o marcador para suprimir a publicação.
    """
    for comment in comments:
        if comment.author != author:
            continue
        lines = comment.body.rstrip().splitlines()
        if lines and lines[-1] == marker_line:
            return comment.id, comment.html_url
    return None


def publish_once(
    record: DiagnosisRecord,
    *,
    paths: frozenset[str],
    reader: GitHubReader,
    writer: GitHubCommentWriter,
    repo_store: DiagnosisRepo,
    author: str,
) -> Literal["published", "already", "skipped"]:
    """Publica o diagnóstico uma única vez; erros HTTP sobem como CollectError.

    A busca do marcador usa o token de leitura e só aceita comentários de `author`, o
    login da conta dona dos tokens; só o POST usa o token de escrita.
    """
    if record.status not in {"ok", "unverified"} or record.diagnosis is None:
        return "skipped"
    if record.comment_id is not None:
        return "already"
    assert record.id is not None
    comments = reader.list_commit_comments(record.repo, record.head_sha)
    found = _find_marker(comments, marker(record.run_id, record.run_attempt), author)
    if found is not None:
        repo_store.mark_published(record.id, *found)
        return "already"
    body = render_comment(record, paths=paths)
    created = writer.create_commit_comment(record.repo, record.head_sha, body)
    if created.author is not None and created.author != author:
        # Sem o autor certo, o próximo retry não reconhece o marcador e publicaria de novo.
        logger.warning(
            "comentário %s publicado pela conta %s, mas o worker espera %s (login do token de"
            " leitura): os tokens de leitura e de escrita devem ser da mesma conta",
            created.id,
            created.author,
            author,
        )
    repo_store.mark_published(record.id, created.id, created.html_url)
    return "published"
