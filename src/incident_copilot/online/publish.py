"""Publicação de no máximo um comentário por falha na issue fixa do sandbox."""

from typing import Literal

from incident_copilot.online.comment import marker, render_comment
from incident_copilot.online.github import GitHubCommenter
from incident_copilot.online.store import DiagnosisRecord, DiagnosisRepo


def publish_once(
    record: DiagnosisRecord,
    *,
    paths: frozenset[str],
    commenter: GitHubCommenter,
    repo_store: DiagnosisRepo,
    issue_number: int,
) -> Literal["published", "already", "skipped"]:
    """Publica o diagnóstico uma única vez; erros HTTP sobem como CollectError."""
    if record.status not in {"ok", "unverified"} or record.diagnosis is None:
        return "skipped"
    if record.comment_id is not None:
        return "already"
    assert record.id is not None
    found = commenter.find_marker(
        record.repo, issue_number, marker(record.run_id, record.run_attempt)
    )
    if found is not None:
        repo_store.mark_published(record.id, *found)
        return "already"
    body = render_comment(record, paths=paths)
    comment_id, url = commenter.create_comment(record.repo, issue_number, body)
    repo_store.mark_published(record.id, comment_id, url)
    return "published"
