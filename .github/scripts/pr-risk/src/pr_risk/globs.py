import re
from functools import cache


@cache
def _compile(pattern: str) -> re.Pattern[str]:
    parts: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            parts.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            parts.append(".*")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(parts))


def matches(path: str, pattern: str) -> bool:
    return _compile(pattern).fullmatch(path) is not None


def matching_pattern(path: str, patterns: list[str]) -> str | None:
    return next((pattern for pattern in patterns if matches(path, pattern)), None)
