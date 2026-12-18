from typing import ClassVar

from mcp_openapi.upstream import Operation
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import TypeAdapter

from world_check_mcp.upstream.queries import ResultWire


class ScreenedCaseWire(BaseModel):
    """The save-and-screen response the tools read. Hand-written because its results carry the
    passport mrzLine fields that the generated ScreeningResultCollection drops.
    Pinned by tests/test_spec_overrides.py.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore", populate_by_name=True)

    case_id: str | None = Field(default=None, alias="caseId")
    case_system_id: str | None = Field(default=None, alias="caseSystemId")
    name: str | None = None
    entity_type: str | None = Field(default=None, alias="entityType")
    group_id: str | None = Field(default=None, alias="groupId")
    results: list[ResultWire] = []


# saveAndScreenCase and partialUpdateCase build their bodies dynamically and return results that
# carry the passport mrzLine fields the spec omits, so they stay hand-written and call_untyped.
SAVE_AND_SCREEN = Operation[ScreenedCaseWire]("saveAndScreenCase", TypeAdapter(ScreenedCaseWire))
PARTIAL_UPDATE_CASE = Operation[ScreenedCaseWire](
    "partialUpdateCase", TypeAdapter(ScreenedCaseWire)
)
