from typing import ClassVar
from typing import Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import JsonValue
from pydantic import field_validator
from pydantic.alias_generators import to_camel
from pydantic.json_schema import SkipJsonSchema

FILE_MARKER = "x-mcp-file"


def _drop_default(schema: dict[str, JsonValue]) -> None:
    schema.pop("default", None)


class _Wire(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )


class Digest(_Wire):
    algorithm: Literal["sha-256"]
    value: str = Field(description="The hash, base64url without padding.")


class FileInput(_Wire):
    """A file argument, as the MCP file-uploads draft defines it."""

    id: str = Field(min_length=1, max_length=128, description="Names the file within this call.")
    name: str | SkipJsonSchema[None] = Field(default=None, json_schema_extra=_drop_default)
    mime_type: str
    size: int = Field(ge=0, strict=True, description="Size in bytes.")
    digest: Digest | SkipJsonSchema[None] = Field(default=None, json_schema_extra=_drop_default)

    @field_validator("name", "digest", mode="before")
    @classmethod
    def _refuse_null(cls, value: object) -> object:
        """Optional but not nullable: this runs only for a value the caller sent."""
        if value is None:
            raise ValueError("omit the field instead of sending null")
        return value

    @property
    def label(self) -> str:
        return self.name or "The file"


class UploadLink(_Wire):
    """Where to read one file from. Comes from the caller, so nothing in it is trusted."""

    file_id: str
    url: str
    headers: dict[str, str] = {}


class FileRules(_Wire):
    accept: tuple[str, ...] = ()
    max_size: int | None = None


class ToolParameters(BaseModel):
    properties: dict[str, dict[str, object]] = {}
    required: list[str] = []

    def files(self) -> dict[str, FileRules]:
        return {
            name: FileRules.model_validate(schema[FILE_MARKER])
            for name, schema in self.properties.items()
            if FILE_MARKER in schema
        }


def file_schema(*, max_size: int, accept: tuple[str, ...] = ()) -> dict[str, JsonValue]:
    """Marks a tool argument as a file: `Field(json_schema_extra=file_schema(max_size=...))`.
    `accept` takes extensions such as `.pdf` and media types such as `image/*`.
    """
    return {FILE_MARKER: {"accept": list(accept), "maxSize": max_size}}
