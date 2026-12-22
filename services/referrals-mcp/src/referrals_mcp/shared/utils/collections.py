from collections.abc import Hashable, Iterable


def has_duplicates(values: Iterable[Hashable]) -> bool:
    seen = list(values)
    return len(set(seen)) != len(seen)
