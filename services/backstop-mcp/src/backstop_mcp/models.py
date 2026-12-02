"""Shared pydantic bases and field types used by tool-facing models."""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, ClassVar, cast

from pydantic import (
    BaseModel,
    BeforeValidator,
    SerializerFunctionWrapHandler,
    StringConstraints,
    TypeAdapter,
    model_serializer,
)

if TYPE_CHECKING:
    from typing_extensions import TypeForm

StrippedStr = Annotated[str, StringConstraints(strip_whitespace=True)]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _coerce_id(value: object) -> object:
    """MCP clients echo numeric Backstop ids as JSON numbers, not strings."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    return value


# BeforeValidator is outermost so a JSON number is stringified before strip/`min_length`.
# `min_length=1` is checked after stripping, so `"   "` fails the same way `""` does.
CoercedId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
    BeforeValidator(_coerce_id),
]


def coerce_ids(values: Sequence[str | int]) -> tuple[str, ...]:
    """Normalize tool id lists so a JSON number matches a catalog string id.

    Blank and whitespace-only entries are dropped: they are not ids.
    """
    return tuple(stripped for value in values if (stripped := str(value).strip()))


class OmitNoneModel(BaseModel):
    """Drop `None`-valued keys when this model is serialized.

    Absent versus null is a property of *this* model's fields: a key that is not present means
    there is no value, not that the value is the JSON null. Nested models that do not inherit
    this keep their nulls — it is not a substitute for `exclude_none=True` over a whole tree.

    A wrap serializer that returns a dict erases pydantic's serialization JSON schema, so a
    tool whose return type uses this base must pass `output_schema=published_output_schema(...)`
    (the validation schema still lists every field, including ones omitted when null).

    `null_kept_fields` are written as `null` rather than dropped. A citation reader takes a
    present-but-null `url` as "this record has no link", and an absent one as licence to cite
    the first other http value on the record, such as a firm's website.
    """

    null_kept_fields: ClassVar[frozenset[str]] = frozenset()

    @model_serializer(mode="wrap")
    def _omit_none(self, serializer: SerializerFunctionWrapHandler) -> dict[str, object]:
        dumped: object = serializer(self)  # pyright: ignore[reportAny]
        assert isinstance(dumped, dict)
        items = {str(key): value for key, value in cast("dict[object, object]", dumped).items()}
        return {
            key: value
            for key, value in items.items()
            if value is not None or key in self.null_kept_fields
        }


def published_output_schema(annotation: object) -> dict[str, object]:
    """JSON Schema FastMCP can publish for a tool return type.

    Uses validation mode so `OmitNoneModel` fields survive: its wrap serializer returns a dict
    and pydantic then has no serialization schema to publish. MCP also requires a root object,
    so a union of models (`anyOf` / `oneOf` at the root) is labelled as one.
    """
    raw: object = TypeAdapter(cast("TypeForm[object]", annotation)).json_schema(mode="validation")
    assert isinstance(raw, dict)
    schema = {str(key): value for key, value in cast("dict[object, object]", raw).items()}
    if schema.get("type") == "object" or "properties" in schema:
        return schema
    return {"type": "object", **schema}
