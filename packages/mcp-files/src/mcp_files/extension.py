import logging
from typing import override

from fastmcp import Context
from fastmcp.server.extensions import ServerExtension
from fastmcp.server.extensions import ToolCallContinuation
from fastmcp.server.extensions import ToolCallOutcome
from fastmcp.tools import ToolResult
from mcp.types import CallToolRequestParams
from pydantic import HttpUrl

from mcp_files.checks import Source
from mcp_files.checks import check_link
from mcp_files.checks import check_metadata
from mcp_files.checks import read_links
from mcp_files.errors import FileTransferError
from mcp_files.models import ToolParameters

IDENTIFIER = "unique.app/files"
SOURCES_STATE = "mcp_files.sources"

_LOGGER = logging.getLogger(__name__)


class FilesExtension(ServerExtension):
    """Checks every file argument before the tool runs. The tool then calls `fetch_file`."""

    identifier: str = IDENTIFIER

    def __init__(self, stream_url: HttpUrl) -> None:
        self._stream_url: str = str(stream_url)

    @override
    async def intercept_tool_call(
        self, params: CallToolRequestParams, context: Context, call_next: ToolCallContinuation
    ) -> ToolCallOutcome:
        tool = await context.fastmcp.get_tool(params.name)
        parameters = ToolParameters.model_validate(tool.parameters if tool else {})
        rules = parameters.files()
        if not rules:
            return await call_next()
        try:
            sources: dict[str, Source] = {}
            # `params.meta` is None here: the request context holds the caller's `_meta`.
            request = context.request_context
            links = read_links((request.meta or {}).get(IDENTIFIER) if request else None)
            for name, rule in rules.items():
                value: object = (params.arguments or {}).get(name)
                if value is None and name not in parameters.required:
                    continue
                if value is None:
                    raise FileTransferError(
                        "no_file", "No file was given. Pass a file from this chat."
                    )
                file = check_metadata(value, rule)
                if file.id in sources:
                    raise FileTransferError("duplicate", "Two file arguments share one id.")
                sources[file.id] = check_link(links.get(file.id), self._stream_url)
        except FileTransferError as error:
            _LOGGER.warning(
                "file refused tool=%s code=%s detail=%s", params.name, error.code, error.detail
            )
            return ToolResult(content=str(error), is_error=True)
        await context.set_state(SOURCES_STATE, sources, serializable=False)
        return await call_next()
