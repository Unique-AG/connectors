from mcp_openapi.upstream import Operation
from pydantic import TypeAdapter


def content_file[T](adapter: TypeAdapter[T]) -> Operation[T]:
    """`GET /content/{id}/file`, its body parsed as JSON with `adapter`.

    Written by hand: the spec's 200 is a binary stream with no JSON schema, which the codegen
    refuses. Call it as `upstream.call_untyped(content_file(adapter), id=content_id)`.
    """
    return Operation(operation_id="ContentController_fileContent", adapter=adapter)
