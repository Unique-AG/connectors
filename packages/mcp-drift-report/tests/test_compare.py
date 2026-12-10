from mcp_drift_report.compare import Kind, Movement, compare
from mcp_drift_report.models import Numbers, Scaffold, ServiceSnapshot, Snapshot, Stamp


def snapshot(
    measurements: Numbers | None = None,
    budget: Numbers | None = None,
    scaffold: Scaffold | None = None,
    name: str = "kiosk-mcp",
) -> Snapshot:
    service = ServiceSnapshot(
        measurements=measurements or {}, budget=budget or {}, scaffold=scaffold
    )
    return Snapshot(
        generated_at="2026-12-10T06:00:00+00:00", commit="abc", services={name: service}
    )


def kinds(previous: Snapshot, current: Snapshot) -> list[Kind]:
    return [movement.kind for movement in compare(previous, current)]


def test_identical_snapshots_move_nothing() -> None:
    numbers = {"module_lines": {"a.py": 500}, "suppressions": {"noqa": 2}}

    assert compare(snapshot(numbers), snapshot(numbers)) == []


def test_a_module_above_its_threshold_that_grows_grew() -> None:
    moved = compare(
        snapshot({"module_lines": {"a.py": 500}}), snapshot({"module_lines": {"a.py": 520}})
    )

    assert moved == [Movement("kiosk-mcp", Kind.GREW, "module_lines", "a.py", 500, 520)]


def test_a_module_above_its_threshold_that_shrinks_shrank() -> None:
    assert kinds(
        snapshot({"module_lines": {"a.py": 500}}), snapshot({"module_lines": {"a.py": 450}})
    ) == [Kind.SHRANK]


def test_a_module_that_falls_below_its_threshold_shrank_to_it() -> None:
    assert kinds(
        snapshot({"module_lines": {"a.py": 500}}), snapshot({"module_lines": {"a.py": 300}})
    ) == [Kind.SHRANK]


def test_a_module_that_crosses_its_threshold_is_new_above_it() -> None:
    assert kinds(
        snapshot({"module_lines": {"a.py": 390}}), snapshot({"module_lines": {"a.py": 410}})
    ) == [Kind.NEW_ABOVE_THRESHOLD]


def test_a_new_module_above_its_threshold_is_new_above_it() -> None:
    assert kinds(snapshot({"module_lines": {}}), snapshot({"module_lines": {"b.py": 401}})) == [
        Kind.NEW_ABOVE_THRESHOLD
    ]


def test_a_number_below_its_threshold_moves_unreported() -> None:
    assert (
        compare(snapshot({"tool_lines": {"t.py": 20}}), snapshot({"tool_lines": {"t.py": 140}}))
        == []
    )


def test_a_removed_module_above_its_threshold_shrank_to_gone() -> None:
    moved = compare(snapshot({"module_lines": {"a.py": 500}}), snapshot({"module_lines": {}}))

    assert moved == [Movement("kiosk-mcp", Kind.SHRANK, "module_lines", "a.py", 500, None)]


def test_a_suppression_count_that_grows_is_a_new_suppression() -> None:
    assert kinds(
        snapshot({"suppressions": {"noqa": 1}}), snapshot({"suppressions": {"noqa": 2}})
    ) == [Kind.NEW_SUPPRESSION]


def test_a_suppression_kind_seen_for_the_first_time_is_a_new_suppression() -> None:
    assert kinds(
        snapshot({"suppressions": {}}), snapshot({"suppressions": {"type_ignore": 1}})
    ) == [Kind.NEW_SUPPRESSION]


def test_a_suppression_count_that_falls_shrank() -> None:
    assert kinds(
        snapshot({"suppressions": {"noqa": 2}}), snapshot({"suppressions": {"noqa": 1}})
    ) == [Kind.SHRANK]


def test_a_raised_budget_is_reported_with_its_old_and_new_limit() -> None:
    moved = compare(
        snapshot(budget={"module_lines": {"a.py": 500}}),
        snapshot(budget={"module_lines": {"a.py": 600}}),
    )

    assert moved == [Movement("kiosk-mcp", Kind.BUDGET_RAISED, "module_lines", "a.py", 500, 600)]


def test_a_new_entry_in_the_budget_raises_it_from_the_default_threshold() -> None:
    moved = compare(snapshot(budget={}), snapshot(budget={"module_lines": {"a.py": 450}}))

    assert moved == [Movement("kiosk-mcp", Kind.BUDGET_RAISED, "module_lines", "a.py", 400, 450)]


def test_a_new_suppression_entry_in_the_budget_raises_it_from_zero() -> None:
    moved = compare(snapshot(budget={}), snapshot(budget={"suppressions": {"noqa": 2}}))

    assert moved == [Movement("kiosk-mcp", Kind.BUDGET_RAISED, "suppressions", "noqa", 0, 2)]


def test_a_lowered_budget_is_not_a_raise() -> None:
    assert (
        compare(
            snapshot(budget={"module_lines": {"a.py": 600}}),
            snapshot(budget={"module_lines": {"a.py": 500}}),
        )
        == []
    )


def test_the_scaffold_lag_that_changes_is_reported() -> None:
    def scaffold(ahead: int) -> Scaffold:
        return Scaffold(stamps={"abc": Stamp(files=3, ahead=ahead)})

    moved = compare(snapshot(scaffold=scaffold(4)), snapshot(scaffold=scaffold(6)))

    assert moved == [Movement("kiosk-mcp", Kind.SCAFFOLD_BEHIND, previous=4, current=6)]


def test_a_service_that_appears_or_disappears_is_reported_by_name() -> None:
    previous, current = snapshot(name="old-mcp"), snapshot(name="new-mcp")

    assert compare(previous, current) == [
        Movement("new-mcp", Kind.SERVICE_ADDED),
        Movement("old-mcp", Kind.SERVICE_REMOVED),
    ]


def test_a_service_that_stops_being_measurable_is_reported() -> None:
    broken = Snapshot(
        generated_at="2026-12-10T06:00:00+00:00",
        commit="abc",
        services={"kiosk-mcp": ServiceSnapshot(error="KeyError: 'project'")},
    )

    assert kinds(snapshot(), broken) == [Kind.UNMEASURABLE]
