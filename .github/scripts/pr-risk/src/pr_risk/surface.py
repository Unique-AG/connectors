import difflib
import html
import json
from dataclasses import dataclass

from pr_risk.jsonish import as_dict, as_list, parse_json
from pr_risk.risks import Risk


@dataclass(frozen=True, slots=True)
class DescriptionChange:
    path: str
    where: str
    old: str | None
    new: str | None


def _load(text: str | None) -> object:
    if text is None:
        return None
    try:
        return parse_json(text)
    except json.JSONDecodeError:
        return None


def tools_of(document: object) -> dict[str, dict[str, object]]:
    candidates = as_list(document) or as_list(as_dict(document).get("tools"))
    tools = (as_dict(candidate) for candidate in candidates)
    return {str(tool["name"]): tool for tool in tools if "name" in tool}


def descriptions(node: object, where: str = "") -> dict[str, str]:
    found: dict[str, str] = {}
    for key, value in as_dict(node).items():
        location = f"{where}.{key}" if where else key
        if key == "description" and isinstance(value, str):
            found[location] = value
        else:
            found.update(descriptions(value, location))
    for index, item in enumerate(as_list(node)):
        name = as_dict(item).get("name")
        label = name if isinstance(name, str) else str(index)
        found.update(descriptions(item, f"{where}[{label}]"))
    return found


def description_changes(path: str, head: str | None, base: str | None) -> list[DescriptionChange]:
    new, old = descriptions(_load(head)), descriptions(_load(base))
    return [
        DescriptionChange(path, where, old.get(where), new.get(where))
        for where in [*new, *(w for w in old if w not in new)]
        if old.get(where) != new.get(where)
    ]


def word_diff(old: str, new: str) -> str:
    old_words, new_words = old.split(), new.split()
    pieces: list[str] = []
    matcher = difflib.SequenceMatcher(a=old_words, b=new_words, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            pieces.append(html.escape(" ".join(old_words[i1:i2])))
            continue
        if i2 > i1:
            pieces.append(f"<del>{html.escape(' '.join(old_words[i1:i2]))}</del>")
        if j2 > j1:
            pieces.append(f"<ins>{html.escape(' '.join(new_words[j1:j2]))}</ins>")
    return " ".join(pieces)


def _name_line(text: str | None, tool: str) -> int:
    needle = f'"name": {json.dumps(tool)}'
    for number, line in enumerate((text or "").splitlines(), start=1):
        if needle in line:
            return number
    return 1


def _read_only(tool: dict[str, object]) -> object:
    return as_dict(tool.get("annotations")).get("readOnlyHint")


def tool_risks(path: str, head: str | None, base: str | None) -> list[Risk]:
    new, old = tools_of(_load(head)), tools_of(_load(base))
    risks: list[Risk] = []
    for name, tool in new.items():
        line = _name_line(head, name)
        if name not in old:
            risks.append(Risk("tool_added", path, line, f"`{name}`"))
        if _read_only(tool) is False and _read_only(old.get(name, {})) is not False:
            risks.append(Risk("tool_not_read_only", path, line, f"`{name}`"))
    risks.extend(
        Risk("tool_removed", path, _name_line(base, name), f"`{name}` (line in the base file)")
        for name in old
        if name not in new
    )
    return risks
