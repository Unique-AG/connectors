#!/usr/bin/env python3
"""Report tool collisions across the MCP services' committed tool surfaces.

Reads `services/*/tests/{surface,tool_surface}.generated.json`, with no network and no model.
Exit 1 when two services expose the same tool name, 2 when a snapshot cannot be read, else 0.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

SNAPSHOT_NAMES = ("surface.generated.json", "tool_surface.generated.json")
DEFAULT_DESCRIPTION_THRESHOLD = 0.25
PARAMETER_MEANING_THRESHOLD = 0.15
MIN_PARAMETER_MEANING_TOKENS = 3

LOOKUP_VERBS = frozenset(
    {
        "get",
        "fetch",
        "read",
        "retrieve",
        "show",
        "view",
        "lookup",
        "list",
        "search",
        "find",
        "query",
        "browse",
    }
)
NAME_STOPWORDS = frozenset({"a", "an", "all", "by", "for", "in", "of", "the", "to"})
TEXT_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "each",
        "for",
        "from",
        "has",
        "have",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "one",
        "or",
        "that",
        "the",
        "their",
        "this",
        "to",
        "use",
        "used",
        "when",
        "which",
        "with",
        "without",
        "you",
        "your",
        "not",
        "no",
        "only",
        "if",
        "than",
        "then",
        "else",
    }
)
GENERIC_PARAMETER_NAMES = frozenset(
    {
        "limit",
        "page",
        "page_size",
        "offset",
        "cursor",
        "per_page",
        "count",
        "top",
        "skip",
        "size",
        "sort",
        "order",
    }
)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Tool:
    service: str
    name: str
    description: str
    parameters: Mapping[str, Mapping[str, Any]]

    @property
    def ref(self) -> str:
        return f"{self.service}/{self.name}"


@dataclass(frozen=True)
class Collection:
    tools: tuple[Tool, ...]
    covered: tuple[str, ...]
    not_covered: tuple[Mapping[str, str], ...]


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def normalise_name(name: str) -> str:
    words = _WORD.findall(_CAMEL_BOUNDARY.sub("_", name).lower())
    mapped = [
        "get" if word in LOOKUP_VERBS else _singular(word)
        for word in words
        if word not in NAME_STOPWORDS
    ]
    return "_".join(mapped)


def tokenise(text: str) -> list[str]:
    words = _WORD.findall(text.lower())
    return [
        _singular(word)
        for word in words
        if word not in TEXT_STOPWORDS and len(word) > 1
    ]


def _inverse_document_frequency(documents: Sequence[Sequence[str]]) -> dict[str, float]:
    document_count = len(documents)
    frequency = Counter(token for document in documents for token in set(document))
    return {
        token: math.log((1 + document_count) / (1 + seen)) + 1
        for token, seen in frequency.items()
    }


def _cosine(left: Mapping[str, float], right: Mapping[str, float]) -> float:
    dot = sum(weight * right[token] for token, weight in left.items() if token in right)
    norm = math.sqrt(sum(w * w for w in left.values())) * math.sqrt(
        sum(w * w for w in right.values())
    )
    return dot / norm if norm else 0.0


def _vector(tokens: Sequence[str], idf: Mapping[str, float]) -> dict[str, float]:
    return {
        token: count * idf.get(token, 1.0) for token, count in Counter(tokens).items()
    }


def _resolve(
    schema: Mapping[str, Any], definitions: Mapping[str, Any]
) -> Mapping[str, Any]:
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.rsplit("/", 1)[-1] in definitions:
        resolved = definitions[reference.rsplit("/", 1)[-1]]
        return resolved if isinstance(resolved, dict) else schema
    return schema


def _types_of(schema: Mapping[str, Any], definitions: Mapping[str, Any]) -> set[str]:
    schema = _resolve(schema, definitions)
    declared = schema.get("type")
    found: set[str] = set()
    if isinstance(declared, str):
        found.add(declared)
    elif isinstance(declared, list):
        found.update(item for item in declared if isinstance(item, str))
    for key in ("anyOf", "oneOf"):
        for option in schema.get(key, []) or []:
            if isinstance(option, dict):
                found |= _types_of(option, definitions)
    if "enum" in schema and not found:
        found.add("string")
    found.discard("null")
    return found


def _describe_parameters(input_schema: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    definitions = {
        **(input_schema.get("$defs") or {}),
        **(input_schema.get("definitions") or {}),
    }
    properties = input_schema.get("properties") or {}
    parameters: dict[str, dict[str, Any]] = {}
    for name, schema in properties.items():
        if not isinstance(schema, dict):
            continue
        resolved = _resolve(schema, definitions)
        description = schema.get("description") or resolved.get("description") or ""
        parameters[name] = {
            "types": sorted(_types_of(schema, definitions)),
            "description": description,
        }
    return parameters


def _tool_entries(document: Any) -> list[Any]:
    if isinstance(document, dict):
        document = document.get("tools", [])
    return document if isinstance(document, list) else []


def _snapshot_path(service_dir: Path) -> Path | None:
    for name in SNAPSHOT_NAMES:
        candidate = service_dir / "tests" / name
        if candidate.is_file():
            return candidate
    return None


def collect(root: Path) -> Collection:
    tools: list[Tool] = []
    covered: list[str] = []
    not_covered: list[dict[str, str]] = []
    for service_dir in sorted(
        path for path in (root / "services").iterdir() if path.is_dir()
    ):
        service = service_dir.name
        snapshot = _snapshot_path(service_dir)
        language = "python" if (service_dir / "pyproject.toml").is_file() else "other"
        if snapshot is None:
            not_covered.append(
                {
                    "service": service,
                    "language": language,
                    "reason": "no tool surface snapshot",
                }
            )
            continue
        try:
            entries = _tool_entries(json.loads(snapshot.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as error:
            raise SnapshotError(f"{snapshot}: {error}") from error
        if not entries:
            not_covered.append(
                {
                    "service": service,
                    "language": language,
                    "reason": "snapshot lists no tools",
                }
            )
            continue
        covered.append(service)
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                tools.append(
                    Tool(
                        service=service,
                        name=entry["name"],
                        description=entry.get("description") or "",
                        parameters=_describe_parameters(entry.get("inputSchema") or {}),
                    )
                )
    return Collection(tuple(tools), tuple(covered), tuple(not_covered))


class SnapshotError(Exception):
    pass


def _cross_service_pairs(tools: Sequence[Tool]) -> Iterable[tuple[Tool, Tool]]:
    for left, right in combinations(tools, 2):
        if left.service != right.service:
            yield left, right


def find_identical_names(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    by_name: dict[str, list[Tool]] = {}
    for tool in tools:
        by_name.setdefault(tool.name, []).append(tool)
    return [
        {"name": name, "services": sorted(tool.service for tool in group)}
        for name, group in sorted(by_name.items())
        if len({tool.service for tool in group}) > 1
    ]


def find_near_identical_names(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    by_key: dict[str, list[Tool]] = {}
    for tool in tools:
        by_key.setdefault(normalise_name(tool.name), []).append(tool)
    groups = []
    for key, group in sorted(by_key.items()):
        distinct_names = {tool.name for tool in group}
        if len(distinct_names) > 1 and len({tool.service for tool in group}) > 1:
            groups.append(
                {"normalised": key, "tools": sorted(tool.ref for tool in group)}
            )
    return groups


def find_similar_descriptions(
    tools: Sequence[Tool], threshold: float
) -> list[dict[str, Any]]:
    tokens = {tool.ref: tokenise(tool.description) for tool in tools}
    idf = _inverse_document_frequency(list(tokens.values()))
    vectors = {ref: _vector(words, idf) for ref, words in tokens.items()}
    findings = []
    for left, right in _cross_service_pairs(tools):
        if normalise_name(left.name) == normalise_name(right.name):
            continue
        score = _cosine(vectors[left.ref], vectors[right.ref])
        if score >= threshold:
            findings.append(
                {"tools": sorted((left.ref, right.ref)), "similarity": round(score, 3)}
            )
    return sorted(findings, key=lambda item: (-item["similarity"], item["tools"]))


def _services_by_parameter(
    tools: Sequence[Tool],
) -> dict[str, dict[str, list[tuple[Tool, Mapping[str, Any]]]]]:
    grouped: dict[str, dict[str, list[tuple[Tool, Mapping[str, Any]]]]] = {}
    for tool in tools:
        for name, details in tool.parameters.items():
            grouped.setdefault(name, {}).setdefault(tool.service, []).append(
                (tool, details)
            )
    return grouped


def find_parameter_conflicts(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    all_descriptions = [
        tokenise(details["description"])
        for tool in tools
        for details in tool.parameters.values()
    ]
    idf = _inverse_document_frequency(all_descriptions)
    findings: list[dict[str, Any]] = []
    for name, per_service in sorted(_services_by_parameter(tools).items()):
        for service_a, service_b in combinations(sorted(per_service), 2):
            entries_a, entries_b = per_service[service_a], per_service[service_b]
            types_a = {t for _, details in entries_a for t in details["types"]}
            types_b = {t for _, details in entries_b for t in details["types"]}
            if types_a and types_b and not types_a & types_b:
                findings.append(
                    {
                        "parameter": name,
                        "kind": "type",
                        "services": {
                            service_a: sorted(types_a),
                            service_b: sorted(types_b),
                        },
                        "examples": [
                            f"{entries_a[0][0].ref}",
                            f"{entries_b[0][0].ref}",
                        ],
                    }
                )
                continue
            if name in GENERIC_PARAMETER_NAMES:
                continue
            best = _best_description_match(entries_a, entries_b, idf)
            if best is not None and best[0] < PARAMETER_MEANING_THRESHOLD:
                findings.append(
                    {
                        "parameter": name,
                        "kind": "meaning",
                        "similarity": round(best[0], 3),
                        "services": {
                            service_a: entries_a[0][1]["description"],
                            service_b: entries_b[0][1]["description"],
                        },
                        "examples": [
                            f"{entries_a[0][0].ref}",
                            f"{entries_b[0][0].ref}",
                        ],
                    }
                )
    return findings


def _best_description_match(
    entries_a: Sequence[tuple[Tool, Mapping[str, Any]]],
    entries_b: Sequence[tuple[Tool, Mapping[str, Any]]],
    idf: Mapping[str, float],
) -> tuple[float, str, str] | None:
    scored = []
    for _, details_a in entries_a:
        tokens_a = tokenise(details_a["description"])
        for _, details_b in entries_b:
            tokens_b = tokenise(details_b["description"])
            if (
                len(tokens_a) < MIN_PARAMETER_MEANING_TOKENS
                or len(tokens_b) < MIN_PARAMETER_MEANING_TOKENS
            ):
                continue
            scored.append(
                (
                    _cosine(_vector(tokens_a, idf), _vector(tokens_b, idf)),
                    details_a["description"],
                    details_b["description"],
                )
            )
    return max(scored, key=lambda item: item[0]) if scored else None


def build_report(
    collection: Collection, description_threshold: float
) -> dict[str, Any]:
    tools = collection.tools
    report: dict[str, Any] = {
        "services_covered": list(collection.covered),
        "services_not_covered": [dict(item) for item in collection.not_covered],
        "tool_count": len(tools),
        "identical_names": find_identical_names(tools),
        "near_identical_names": find_near_identical_names(tools),
        "similar_descriptions": find_similar_descriptions(tools, description_threshold),
        "parameter_conflicts": find_parameter_conflicts(tools),
    }
    report["description_threshold"] = description_threshold
    return report


def render_text(report: Mapping[str, Any]) -> str:
    lines = [
        f"Tool collisions across {len(report['services_covered'])} services, {report['tool_count']} tools",
        f"Covered: {', '.join(report['services_covered']) or 'none'}",
    ]
    if report["services_not_covered"]:
        lines.append("Not covered:")
        lines.extend(
            f"  {item['service']} ({item['language']}): {item['reason']}"
            for item in report["services_not_covered"]
        )
    lines.append("")
    lines.append(f"Identical names ({len(report['identical_names'])}):")
    lines.extend(
        f"  {item['name']}: {', '.join(item['services'])}"
        for item in report["identical_names"]
    )
    lines.append(f"Near-identical names ({len(report['near_identical_names'])}):")
    lines.extend(
        f"  {item['normalised']}: {', '.join(item['tools'])}"
        for item in report["near_identical_names"]
    )
    lines.append(
        f"Similar descriptions, cosine >= {report['description_threshold']} ({len(report['similar_descriptions'])}):"
    )
    lines.extend(
        f"  {item['similarity']:.3f} {' <-> '.join(item['tools'])}"
        for item in report["similar_descriptions"]
    )
    lines.append(f"Parameter conflicts ({len(report['parameter_conflicts'])}):")
    for item in report["parameter_conflicts"]:
        if item["kind"] == "type":
            detail = "; ".join(
                f"{service}: {'|'.join(types)}"
                for service, types in item["services"].items()
            )
        else:
            detail = f"similarity {item['similarity']:.3f}; " + "; ".join(
                f"{service}: {text.strip()[:80]!r}"
                for service, text in item["services"].items()
            )
        lines.append(f"  {item['parameter']} [{item['kind']}] {detail}")
    return "\n".join(lines)


def _default_root() -> Path:
    return Path(__file__).resolve().parents[4]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=_default_root(), help="repository root"
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument(
        "--description-threshold", type=float, default=DEFAULT_DESCRIPTION_THRESHOLD
    )
    args = parser.parse_args(argv)
    try:
        report = build_report(collect(args.root), args.description_threshold)
    except SnapshotError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(
        json.dumps(report, indent=2, sort_keys=True)
        if args.format == "json"
        else render_text(report)
    )
    return 1 if report["identical_names"] else 0


if __name__ == "__main__":
    sys.exit(main())
