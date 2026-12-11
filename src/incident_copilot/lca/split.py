"""Divisão dev/teste estratificada por dificuldade, determinística e com semente fixa."""

import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal

Side = Literal["dev", "test"]


@dataclass(frozen=True)
class SplitCase:
    id: str
    difficulty: int
    repo: str


@dataclass(frozen=True)
class SplitResult:
    assignment: dict[str, Side]
    repo_rule_broken: list[str]


def compute_targets(counts: Counter[int], dev_size: int) -> dict[int, int]:
    """Meta de dev por dificuldade: proporcional, com ajuste pelo maior resto."""
    total = sum(counts.values())
    targets = {d: dev_size * n // total for d, n in counts.items()}
    # Resto exato em inteiros; empate resolvido pela menor dificuldade.
    remainders = sorted(counts, key=lambda d: (-(dev_size * counts[d] % total), d))
    missing = dev_size - sum(targets.values())
    for difficulty in remainders[:missing]:
        targets[difficulty] += 1
    return targets


def make_split(cases: list[SplitCase], *, dev_size: int = 20, seed: int = 20261211) -> SplitResult:
    targets = compute_targets(Counter(c.difficulty for c in cases), dev_size)

    groups: dict[str, list[SplitCase]] = defaultdict(list)
    for case in sorted(cases, key=lambda c: c.id):
        groups[case.repo].append(case)
    # Ordem inicial estável (por nome do repositório) antes de embaralhar.
    ordered = [groups[repo] for repo in sorted(groups)]
    random.Random(seed).shuffle(ordered)

    assignment: dict[str, Side] = {}
    dev_counts: Counter[int] = Counter()
    for group in ordered:
        group_counts = Counter(c.difficulty for c in group)
        if all(dev_counts[d] + n <= targets[d] for d, n in group_counts.items()):
            dev_counts.update(group_counts)
            side: Side = "dev"
        else:
            side = "test"
        for case in group:
            assignment[case.id] = side

    # Completa com casos avulsos de teste, quebrando a regra do repositório.
    for group in ordered:
        for case in group:
            if (
                assignment[case.id] == "test"
                and dev_counts[case.difficulty] < targets[case.difficulty]
            ):
                assignment[case.id] = "dev"
                dev_counts[case.difficulty] += 1

    sides: dict[str, set[str]] = defaultdict(set)
    for case in cases:
        sides[case.repo].add(assignment[case.id])
    broken = sorted(repo for repo, s in sides.items() if len(s) > 1)
    return SplitResult(assignment=assignment, repo_rule_broken=broken)
