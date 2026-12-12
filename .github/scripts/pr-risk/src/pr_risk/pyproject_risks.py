import re

from pr_risk.jsonish import as_dict, as_list, parse_toml
from pr_risk.risks import Risk

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _parse(text: str | None) -> dict[str, object]:
    return parse_toml(text) if text is not None else {}


def _requirements(data: dict[str, object]) -> dict[str, str]:
    project = as_dict(data.get("project"))
    groups = [
        project.get("dependencies"),
        *as_dict(project.get("optional-dependencies")).values(),
        *as_dict(data.get("dependency-groups")).values(),
    ]
    found: dict[str, str] = {}
    for group in groups:
        for requirement in as_list(group):
            match = _NAME.match(requirement) if isinstance(requirement, str) else None
            if match and isinstance(requirement, str):
                found.setdefault(re.sub(r"[-_.]+", "-", match.group()).lower(), requirement)
    return found


def _ignore_imports(data: dict[str, object]) -> list[str]:
    contracts = as_list(as_dict(as_dict(data.get("tool")).get("importlinter")).get("contracts"))
    return [
        entry
        for contract in contracts
        for entry in as_list(as_dict(contract).get("ignore_imports"))
        if isinstance(entry, str)
    ]


def _line_of(text: str, needle: str) -> int:
    for number, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return number
    return 1


def detect_pyproject_risks(path: str, head: str | None, base: str | None) -> list[Risk]:
    if head is None:
        return []
    head_data, base_data = _parse(head), _parse(base)
    base_requirements = _requirements(base_data)
    risks = [
        Risk("new_dependency", path, _line_of(head, requirement), f"`{requirement}`")
        for name, requirement in _requirements(head_data).items()
        if name not in base_requirements
    ]
    known = set(_ignore_imports(base_data))
    risks.extend(
        Risk("new_ignore_imports", path, _line_of(head, entry), f"`{entry}`")
        for entry in _ignore_imports(head_data)
        if entry not in known
    )
    return risks
