from mcp_drift_report.pull_requests import (
    Author,
    ChangedFile,
    PullRequest,
    candidates,
    is_low_risk,
)

FEATURE = "services/kiosk-mcp/src/kiosk_mcp/contexts/prices/fetch.py"


def pull(number: int, *paths: str, lines: int = 10, bot: bool = False) -> PullRequest:
    return PullRequest(
        number=number,
        title=f"change {number}",
        url=f"https://github.com/o/r/pull/{number}",
        author=Author(login="x", is_bot=bot),
        files=[ChangedFile(path=path, additions=lines) for path in paths],
    )


def test_low_risk_paths() -> None:
    low = [
        FEATURE,
        "services/kiosk-mcp/tests/test_prices.py",
        "packages/mcp-auth/tests/test_a.py",
        "services/kiosk-mcp/src/kiosk_mcp/upstream/generated/models.py",
        "services/kiosk-mcp/tests/tool_surface.generated.py",
        "services/kiosk-mcp/uv.lock",
        "pnpm-lock.yaml",
        "services/kiosk-mcp/deploy/helm-charts/kiosk-mcp/Chart.lock",
    ]

    assert all(is_low_risk(path) for path in low)


def test_contracts_and_everything_else_are_not_low_risk() -> None:
    high = [
        "services/kiosk-mcp/src/kiosk_mcp/contexts/prices/__init__.py",
        "services/kiosk-mcp/tests/architecture_budget.generated.json",
        "services/kiosk-mcp/tests/tool_surface.generated.json",
        "services/kiosk-mcp/src/kiosk_mcp/mcp/tools/get_price.py",
        "services/kiosk-mcp/pyproject.toml",
        ".github/workflows/ci-python.yaml",
        "packages/mcp-auth/src/mcp_auth/token.py",
    ]

    assert not any(is_low_risk(path) for path in high)


def test_a_pull_request_with_one_risky_file_is_not_a_candidate() -> None:
    merged = [pull(1, FEATURE, "services/kiosk-mcp/pyproject.toml"), pull(2, FEATURE)]

    assert [candidate.number for candidate in candidates(merged)] == [2]


def test_at_most_five_candidates_the_largest_first() -> None:
    merged = [pull(number, FEATURE, lines=number) for number in range(1, 9)]

    assert [candidate.number for candidate in candidates(merged)] == [8, 7, 6, 5, 4]


def test_a_bot_and_a_pull_request_without_files_are_skipped() -> None:
    merged = [pull(1, "services/kiosk-mcp/uv.lock", bot=True), pull(2)]

    assert candidates(merged) == []
