"""Publicação de no máximo um comentário por falha, no commit que falhou."""

from typing import Literal

from incident_copilot.online.comment import marker, render_comment
from incident_copilot.online.github import GitHubCommentWriter, GitHubReader
from incident_copilot.online.store import DiagnosisRecord, DiagnosisRepo


def _find_marker(comments: list[tuple[int, str, str]], marker_line: str) -> tuple[int, str] | None:
    """Primeiro comentário cuja última linha é exatamente o marcador (sem substring)."""
    for comment_id, url, body in comments:
        lines = body.rstrip().splitlines()
        if lines and lines[-1] == marker_line:
            return comment_id, url
    return None


def publish_once(
    record: DiagnosisRecord,
    *,
    paths: frozenset[str],
    reader: GitHubReader,
    writer: GitHubCommentWriter,
    repo_store: DiagnosisRepo,
) -> Literal["published", "already", "skipped"]:
    """Publica o diagnóstico uma única vez; erros HTTP sobem como CollectError.

    A busca do marcador usa o token de leitura; só o POST usa o token de escrita.
    """
    if record.status not in {"ok", "unverified"} or record.diagnosis is None:
        return "skipped"
    if record.comment_id is not None:
        return "already"
    assert record.id is not None
    comments = reader.list_commit_comments(record.repo, record.head_sha)
    found = _find_marker(comments, marker(record.run_id, record.run_attempt))
    if found is not None:
        repo_store.mark_published(record.id, *found)
        return "already"
    body = render_comment(record, paths=paths)
    comment_id, url = writer.create_commit_comment(record.repo, record.head_sha, body)
    repo_store.mark_published(record.id, comment_id, url)
    return "published"
