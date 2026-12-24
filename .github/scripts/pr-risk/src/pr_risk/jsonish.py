import json
import tomllib
from typing import cast


def parse_toml(text: str) -> dict[str, object]:
    return cast("dict[str, object]", tomllib.loads(text))


def parse_json(text: str) -> object:
    return cast("object", json.loads(text))


def as_dict(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def as_list(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def as_str_list(value: object) -> list[str]:
    return [item for item in as_list(value) if isinstance(item, str)]
