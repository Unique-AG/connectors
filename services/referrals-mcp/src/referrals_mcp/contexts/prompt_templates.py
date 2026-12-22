"""Prompt templates a deployment may override, checked before the server serves a call."""

from string import Formatter


def check_template(template: str, fields: frozenset[str]) -> str:
    """Accepts a template that names each of `fields` at least once, in braces, and nothing
    else in braces. A literal brace is doubled, `{{` or `}}`.

    A template may come from the deployment, so a mistake fails the server's start rather than a
    request. An attribute, an index, a conversion or a format spec is refused: `str.format`
    would otherwise read attributes of the value it fills in.
    """
    placeholders = ", ".join(f"{{{field}}}" for field in sorted(fields))
    named: set[str] = set()
    for _, field, spec, conversion in Formatter().parse(template):
        if field is None:
            continue
        if field not in fields or spec or conversion:
            raise ValueError(
                f"The prompt may only name {placeholders} in braces, as they are, "
                "and doubles a literal brace."
            )
        named.add(field)
    if fields - named:
        raise ValueError(f"The prompt has to name each of {placeholders}.")
    return template
