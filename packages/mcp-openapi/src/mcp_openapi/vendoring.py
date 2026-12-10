"""A vendored spec: fetched again from where it came from, and the code generated from it."""

import difflib
import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import httpx2
import yaml

from mcp_openapi.openapi import load_spec

HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})


def refresh_spec(*, spec: Path, source: str | Path) -> list[str]:
    """Write the spec at `source`, a URL or a file, over `spec`, and list the operationIds added
    (`+`) and removed (`-`).

    A JSON spec is written as YAML, as `mcp-scaffold` vendors it with `as_yaml`, so a refresh
    only shows what the vendor changed.
    """
    if isinstance(source, Path):
        fetched = source.read_text()
    else:
        response = httpx2.get(source, follow_redirects=True)
        response.raise_for_status()
        fetched = response.text
    try:
        text = as_yaml(fetched)
    except ValueError as exc:
        raise ValueError(f"{source}: {exc}") from exc
    vendored = spec.read_text() if spec.is_file() else ""
    # An empty vendored file is one a refresh repairs.
    before = _operation_ids(vendored, spec) if vendored.strip() else set[str]()
    after = _operation_ids(text, source)
    spec.write_text(text)
    return [f"+ {operation}" for operation in sorted(after - before)] + [
        f"- {operation}" for operation in sorted(before - after)
    ]


def as_yaml(spec: str) -> str:
    """`spec` as the YAML a vendored spec is kept in. A YAML spec is kept as the vendor wrote it.

    ValueError when a JSON spec is not valid JSON or has an object that gives a key twice.
    """
    if not spec.lstrip().startswith("{"):
        return spec
    try:
        parsed = cast(object, json.loads(spec, object_pairs_hook=_unique_keys))
    except json.JSONDecodeError as exc:
        raise ValueError(f"the spec is not valid JSON: {exc}") from exc
    return yaml.safe_dump(parsed, sort_keys=False, allow_unicode=True)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    # json.loads keeps the last value of a repeated key, as PyYAML would without load_spec.
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError(f"the key {key!r} repeats")
        seen.add(key)
    return dict(pairs)


def stale_outputs(outputs: list[Path], generate: Callable[[], None]) -> list[str]:
    """Run `generate`, then put every output back as it was. Each one it changed, with a diff."""
    with _restored(outputs) as recorded:
        generate()
        current = {path: path.read_text() if path.is_file() else None for path in outputs}
    return [
        f"{path} is stale:\n"
        + "\n".join(
            difflib.unified_diff(
                (recorded[path] or "").splitlines(),
                (current[path] or "").splitlines(),
                "committed",
                "generated",
                lineterm="",
                n=1,
            )
        )
        for path in outputs
        if recorded[path] != current[path]
    ]


@contextmanager
def _restored(paths: list[Path]) -> Generator[dict[Path, str | None]]:
    recorded = {path: path.read_text() if path.is_file() else None for path in paths}
    try:
        yield recorded
    finally:
        for path, text in recorded.items():
            if text is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(text)


def _operation_ids(text: str, origin: str | Path) -> set[str]:
    try:
        spec = load_spec(text)
    except ValueError as exc:
        raise ValueError(f"{origin}: {exc}") from exc
    paths = cast(dict[str, dict[str, object]], spec.get("paths") or {})
    return {
        str(operation_id)
        for item in paths.values()
        for method, operation in item.items()
        if method in HTTP_METHODS and isinstance(operation, dict)
        for operation_id in [cast(dict[str, object], operation).get("operationId")]
        if operation_id is not None
    }
