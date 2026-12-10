from itertools import groupby

from mcp_drift_report.compare import Kind, Movement
from mcp_drift_report.models import ServiceSnapshot, Snapshot
from mcp_drift_report.pull_requests import Candidate

BASELINE_NOTE = {
    "missing": "No earlier numbers were found (the first run, or the stored ones expired), so this "
    "run is the baseline and nothing is compared.",
    "unreadable": "The earlier numbers are in a format this version cannot read, so this run is "
    "the new baseline.",
}
CATEGORY_LABEL = {
    "exports": "interface width",
    "module_lines": "module",
    "feature_lines": "feature",
    "tool_lines": "tool file",
    "suppressions": "suppressions",
}


def render_report(
    current: Snapshot,
    movements: list[Movement],
    candidates: list[Candidate],
    baseline: str | None,
    previous: Snapshot | None,
) -> str:
    """The Markdown report. Where it goes is not decided here: the caller writes it out."""
    if baseline is None and not movements:
        return _quiet_line(current, previous, candidates)
    sections = [f"## Architecture drift, {current.generated_at[:10]}"]
    if baseline:
        sections.append(BASELINE_NOTE[baseline])
    else:
        assert previous is not None
        sections.append(f"Compared with the run of {previous.generated_at[:10]}.")
        sections.append(_movements(movements))
    if candidates:
        sections.append(_candidates(candidates))
    sections.append(_current_numbers(current))
    return "\n\n".join(sections) + "\n"


def _quiet_line(current: Snapshot, previous: Snapshot | None, candidates: list[Candidate]) -> str:
    assert previous is not None
    measured = sum(1 for service in current.services.values() if not service.error)
    line = (
        f"Nothing moved in {measured} MCPs since {previous.generated_at[:10]} "
        "(no growth, no new suppression, no raised budget)."
    )
    if candidates:
        numbers = ", ".join(f"#{candidate.number}" for candidate in candidates)
        line += f" Spot-audit candidates: {numbers}."
    return line + "\n"


def _movements(movements: list[Movement]) -> str:
    blocks = [
        f"### {service}\n\n" + "\n".join(_bullet(movement) for movement in group)
        for service, items in groupby(movements, key=lambda movement: movement.service)
        for group in [list(items)]
    ]
    return "\n\n".join(blocks)


def _bullet(movement: Movement) -> str:
    what = CATEGORY_LABEL.get(movement.category, movement.category)
    subject = (
        f"{what} `{movement.name}`"
        if movement.name and movement.category != "suppressions"
        else what
    )
    change = f"{movement.previous if movement.previous is not None else 'none'} → " + (
        str(movement.current) if movement.current is not None else "gone"
    )
    match movement.kind:
        case Kind.SERVICE_ADDED | Kind.SERVICE_REMOVED:
            return f"- **{movement.kind}**"
        case Kind.UNMEASURABLE:
            return f"- **{movement.kind}**: {movement.detail}"
        case Kind.SCAFFOLD_BEHIND if movement.detail:
            return f"- **{movement.kind}**: {movement.detail}"
        case Kind.SCAFFOLD_BEHIND:
            return f"- **{movement.kind}**: oldest stamp {change} commits behind"
        case Kind.NEW_SUPPRESSION:
            return f"- **{movement.kind}**: `{movement.name}` {change}"
        case _:
            return f"- **{movement.kind}**: {subject} {change}"


def _candidates(candidates: list[Candidate]) -> str:
    rows = "\n".join(
        f"- [#{candidate.number}]({candidate.url}) {candidate.title} "
        f"({candidate.files} files, {candidate.lines} lines)"
        for candidate in candidates
    )
    return (
        "### Spot-audit candidates\n\nMerged in the last day, every changed file low risk by "
        f"path (feature internals, tests, generated code, lock files):\n\n{rows}"
    )


def _current_numbers(current: Snapshot) -> str:
    header = (
        "| MCP | widest interface | largest module | largest feature | largest tool file "
        "| suppressions | scaffold |\n| --- | ---: | ---: | ---: | ---: | ---: | --- |"
    )
    rows = "\n".join(_row(name, service) for name, service in sorted(current.services.items()))
    return f"<details><summary>Current numbers</summary>\n\n{header}\n{rows}\n\n</details>"


def _row(name: str, service: ServiceSnapshot) -> str:
    if service.error:
        return f"| {name} | not measurable: {service.error} | | | | | |"
    measured = service.measurements
    return (
        f"| {name} | {_largest(measured.get('exports'))} "
        f"| {_largest(measured.get('module_lines'))} "
        f"| {_largest(measured.get('feature_lines'))} | {_largest(measured.get('tool_lines'))} "
        f"| {sum(measured.get('suppressions', {}).values())} | {_scaffold(service)} |"
    )


def _largest(entries: dict[str, int] | None) -> str:
    if not entries:
        return "-"
    name, value = max(sorted(entries.items()), key=lambda entry: entry[1])
    return f"{value} (`{name}`)"


def _scaffold(service: ServiceSnapshot) -> str:
    scaffold = service.scaffold
    if scaffold is None:
        return "not covered"
    unknown = sum(1 for stamp in scaffold.stamps.values() if stamp.ahead is None)
    if unknown == len(scaffold.stamps):
        return f"unknown, the stamped commit is not in this clone ({scaffold.files} files)"
    text = f"{scaffold.oldest_ahead} commits behind, {scaffold.files} files"
    return f"{text}, {unknown} stamp(s) unknown to this clone" if unknown else text
