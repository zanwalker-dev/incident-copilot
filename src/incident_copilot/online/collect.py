"""Coleta de uma falha do GitHub Actions: log dos jobs, diff opcional e árvore de arquivos."""

from typing import Literal

from pydantic import BaseModel

from incident_copilot.lca.assemble import assemble_parts
from incident_copilot.online.github import CollectError, GitHubReader, RunAttempt


class NotAFailure(Exception):
    """A execução não terminou em falha, então não há o que diagnosticar."""


class CollectedFailure(BaseModel):
    attempt: RunAttempt
    log: str
    diff: str | None
    condition: Literal["log_only", "log_and_diff"]
    log_truncated: bool
    paths: frozenset[str]


def collect_failure(
    reader: GitHubReader, repo: str, run_id: int, run_attempt: int, *, max_diff_bytes: int
) -> CollectedFailure:
    attempt = reader.attempt(repo, run_id, run_attempt)
    if attempt.conclusion != "failure":
        raise NotAFailure(f"execução {run_id} terminou com {attempt.conclusion!r}")
    jobs = reader.failed_jobs(repo, run_id, run_attempt)
    if not jobs:
        raise CollectError(f"execução {run_id} não tem job com falha")
    parts = [(f"Failed job: {job.name}", reader.job_log(repo, job.id)) for job in jobs]
    log = assemble_parts(parts)
    diff = reader.commit_diff(repo, attempt.head_sha, max_bytes=max_diff_bytes)
    return CollectedFailure(
        attempt=attempt,
        log=log.text,
        diff=diff,
        condition="log_only" if diff is None else "log_and_diff",
        log_truncated=log.truncated,
        paths=reader.tree_paths(repo, attempt.head_sha),
    )
