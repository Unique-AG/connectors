"""The JSON schemas of the `remy-referral-network-research` skill, which the network space runs.

Copied from Unique-AG/monorepo `agents/remy/referrals/skills/remy-referral-network-research/
references/` at 3f0f905b53d8. Copy them again when the skill changes them.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import cast

from jsonschema import Draft202012Validator
from jsonschema import ValidationError
from pydantic import TypeAdapter

JSON_OBJECT = TypeAdapter(dict[str, object])

_HERE = Path(__file__).parent


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(
        JSON_OBJECT.validate_json((_HERE / f"{name}.schema.json").read_bytes())
    )


NETWORK_REQUEST = _validator("network-request")
NETWORK_ANSWER = _validator("network-answer")


def schema_errors(validator: Draft202012Validator, instance: dict[str, object]) -> list[str]:
    # jsonschema types an instance as JSON its own alias spells out, and its errors as Any.
    errors = cast(
        Iterator[ValidationError],
        validator.iter_errors(instance),  # pyright: ignore[reportArgumentType, reportUnknownMemberType]
    )
    return [f"{list(error.absolute_path)}: {error.message}" for error in errors]
