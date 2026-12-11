from collections import Counter

from incident_copilot.lca.split import SplitCase, compute_targets, make_split

DISTRIBUTION = {0: 36, 1: 7, 2: 19, 3: 6}


def _synthetic_cases() -> list[SplitCase]:
    cases: list[SplitCase] = []
    index = 0
    for difficulty, count in DISTRIBUTION.items():
        for _ in range(count):
            # 29 repositórios, com alguns concentrando vários casos.
            repo = f"org/repo{index % 29:02d}"
            cases.append(SplitCase(id=f"case{index:03d}", difficulty=difficulty, repo=repo))
            index += 1
    return cases


def test_split_sizes_and_strata() -> None:
    cases = _synthetic_cases()
    assert len(cases) == 68
    targets = compute_targets(Counter(c.difficulty for c in cases), 20)
    assert sum(targets.values()) == 20

    result = make_split(cases)

    assert len(result.assignment) == 68
    assert Counter(result.assignment.values()) == {"dev": 20, "test": 48}
    by_id = {c.id: c for c in cases}
    dev_counts = Counter(by_id[i].difficulty for i, s in result.assignment.items() if s == "dev")
    for difficulty, target in targets.items():
        assert dev_counts[difficulty] == target


def test_split_is_deterministic() -> None:
    cases = _synthetic_cases()
    first = make_split(cases)
    second = make_split(list(reversed(cases)))
    assert first == second


def test_repo_not_on_both_sides_when_possible() -> None:
    cases = [SplitCase(id=f"a{i}", difficulty=0, repo=f"org/r{i // 2}") for i in range(20)]
    result = make_split(cases, dev_size=10)
    assert result.repo_rule_broken == []
    sides: dict[str, set[str]] = {}
    for case in cases:
        sides.setdefault(case.repo, set()).add(result.assignment[case.id])
    assert all(len(s) == 1 for s in sides.values())
    assert Counter(result.assignment.values())["dev"] == 10


def test_repo_rule_broken_reported() -> None:
    cases = [SplitCase(id=f"c{i}", difficulty=0, repo="org/big") for i in range(10)]
    result = make_split(cases, dev_size=3)
    assert Counter(result.assignment.values()) == {"dev": 3, "test": 7}
    assert result.repo_rule_broken == ["org/big"]
