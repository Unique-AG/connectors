"""Background tasks (SEP-2663) for `ask_space`, without a task store or a worker.

Unique runs the space and keeps its chat, progress and answer. So a task id only says which
message to look at, and any replica can answer for a task, also after a restart.
"""

import base64
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import UTC
from typing import cast, override

from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.extensions import MethodBinding
from fastmcp.server.extensions import read_client_extension_settings
from fastmcp.server.extensions import ServerExtension
from fastmcp.server.extensions import ToolCallContinuation
from fastmcp.server.extensions import ToolCallOutcome
from fastmcp.tools import ToolResult
from fastmcp.utilities.tasks import TASKS_EXTENSION_ID
from fastmcp_tasks import wire_production
from fastmcp_tasks.models import CancelTaskParams
from fastmcp_tasks.models import CancelTaskResult
from fastmcp_tasks.models import CreateTaskResult
from fastmcp_tasks.models import GetTaskParams
from fastmcp_tasks.models import GetTaskResult
from fastmcp_tasks.models import missing_capability_error_data
from fastmcp_tasks.models import MISSING_REQUIRED_CLIENT_CAPABILITY
from fastmcp_tasks.models import TaskStatus
from fastmcp_tasks.models import UpdateTaskParams
from fastmcp_tasks.models import UpdateTaskResult
from mcp.server.context import ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp.shared.inbound import decode_header_value
from mcp.shared.inbound import MCP_NAME_HEADER
import mcp_types as mt
from mcp_types.jsonrpc import HEADER_MISMATCH
from mcp_types.version import MODERN_PROTOCOL_VERSIONS
from pydantic import AwareDatetime
from pydantic import BaseModel

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.dependencies import get_user
from unique_workspace_mcp.mcp.inputs.spaces import ChatId
from unique_workspace_mcp.mcp.inputs.spaces import MessageId
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError
from unique_workspace_mcp.upstream import Upstreams

ASK_SPACE = "ask_space"
_POLL_INTERVAL_MS = 3000
# How long a client may count on the finished task.
_KEPT_AFTER_SECONDS = 3600
_VERSIONS = frozenset(MODERN_PROTOCOL_VERSIONS)

type UpstreamsOf = Callable[[], Upstreams]
type _RequestContext = ServerRequestContext[dict[str, object], object]


def runs_as_task(ctx: Context) -> bool:
    """Whether the client asked for this call to run as a task, which only newer protocols know."""
    request = ctx.request_context
    return (
        request is not None
        and request.protocol_version in _VERSIONS
        and ctx.client_extension_settings(TASKS_EXTENSION_ID) is not None
    )


class SpaceTasks(ServerExtension):
    identifier: str = TASKS_EXTENSION_ID

    def __init__(self, settings: contexts.SpaceSettings, *, upstreams: UpstreamsOf) -> None:
        self._settings: contexts.SpaceSettings = settings
        self._upstreams: UpstreamsOf = upstreams

    @override
    def methods(self) -> Sequence[MethodBinding]:
        return [
            MethodBinding("tasks/get", GetTaskParams, self._get, _VERSIONS),
            MethodBinding("tasks/update", UpdateTaskParams, self._update, _VERSIONS),
            MethodBinding("tasks/cancel", CancelTaskParams, self._cancel, _VERSIONS),
        ]

    @override
    @asynccontextmanager
    async def lifespan(self) -> AsyncGenerator[None]:
        # The SDK otherwise strips a task from the result of a tool call.
        wire_production.install()
        try:
            yield
        finally:
            wire_production.uninstall()

    @override
    async def intercept_tool_call(
        self,
        params: mt.CallToolRequestParams,
        context: Context,
        call_next: ToolCallContinuation,
    ) -> ToolCallOutcome:
        """`ask_space` returns as soon as the space has the message, and that becomes the task."""
        outcome = await call_next()
        if (
            params.name != ASK_SPACE
            or not runs_as_task(context)
            or not isinstance(outcome, ToolResult)
            or outcome.is_error
        ):
            return outcome
        reply = contexts.SpaceReply.model_validate(outcome.structured_content)
        assert reply.message_id is not None, "a message that was sent has an id"
        task = _Task(
            chat_id=reply.chat_id, message_id=reply.message_id, created_at=datetime.now(UTC)
        )
        return CreateTaskResult(
            task_id=task.id,
            status="working",
            created_at=task.created_at.isoformat(),
            last_updated_at=task.created_at.isoformat(),
            ttl_ms=self._ttl_ms,
            poll_interval_ms=_POLL_INTERVAL_MS,
        )

    async def _get(self, ctx: _RequestContext, params: GetTaskParams) -> GetTaskResult:
        task = _requested_task(ctx, params.task_id)
        waited = (datetime.now(UTC) - task.created_at).total_seconds()
        try:
            reply, note = await contexts.look_at(self._upstream(), task.question, waited=waited)
        except contexts.SpaceStoppedError as error:
            return self._standing(task, "cancelled", note=str(error))
        except contexts.SpaceAnswerError as error:
            return self._standing(task, "completed", result=_tool_error(str(error)))
        except UpstreamError as error:
            if error.is_lasting:
                return self._standing(task, "completed", result=_tool_error(str(error)))
            return self._standing(task, "working", note="Unique did not answer. Trying again.")
        # After the longest run, the reply says how to go on waiting without a task.
        if reply.status == "running" and waited < self._settings.max_run_seconds:
            return self._standing(task, "working", note=note)
        return self._standing(task, "completed", result=_tool_result(reply))

    async def _update(self, ctx: _RequestContext, params: UpdateTaskParams) -> UpdateTaskResult:
        """A space asks its questions in Unique, so there is never an input to take."""
        _ = _requested_task(ctx, params.task_id)
        return UpdateTaskResult()

    async def _cancel(self, ctx: _RequestContext, params: CancelTaskParams) -> CancelTaskResult:
        task = _requested_task(ctx, params.task_id)
        await contexts.stop(self._upstream(), task.question)
        return CancelTaskResult()

    def _upstream(self) -> Upstream:
        try:
            return self._upstreams().of(get_user())
        except ToolError as error:
            raise MCPError(code=mt.INVALID_REQUEST, message=str(error)) from error

    def _standing(
        self,
        task: _Task,
        status: TaskStatus,
        *,
        note: str | None = None,
        result: dict[str, object] | None = None,
    ) -> GetTaskResult:
        return GetTaskResult(
            task_id=task.id,
            status=status,
            status_message=note,
            created_at=task.created_at.isoformat(),
            last_updated_at=datetime.now(UTC).isoformat(),
            ttl_ms=self._ttl_ms,
            poll_interval_ms=_POLL_INTERVAL_MS,
            result=result,
        )

    @property
    def _ttl_ms(self) -> int:
        return int((self._settings.max_run_seconds + _KEPT_AFTER_SECONDS) * 1000)


class _Task(BaseModel):
    """The whole state of a task. It is not a secret and grants nothing: Unique checks on every
    read that the signed-in user may see the chat.
    """

    # They go into the paths of requests, so only what an id can look like.
    chat_id: ChatId
    message_id: MessageId
    created_at: AwareDatetime

    @property
    def id(self) -> str:
        return base64.urlsafe_b64encode(self.model_dump_json().encode()).decode().rstrip("=")

    @property
    def question(self) -> contexts.Question:
        return contexts.Question(chat_id=self.chat_id, message_id=self.message_id)


def _requested_task(ctx: _RequestContext, task_id: str) -> _Task:
    if read_client_extension_settings(ctx, TASKS_EXTENSION_ID) is None:
        raise MCPError(
            code=MISSING_REQUIRED_CLIENT_CAPABILITY,
            message=f"The client did not declare the {TASKS_EXTENSION_ID} extension.",
            data=missing_capability_error_data(),
        )
    _check_route(task_id)
    try:
        padded = task_id + "=" * (-len(task_id) % 4)
        return _Task.model_validate_json(base64.urlsafe_b64decode(padded))
    except ValueError as error:
        raise MCPError(code=mt.INVALID_PARAMS, message=f"Task {task_id} not found") from error


def _check_route(task_id: str) -> None:
    """SEP-2243: a proxy routes by the header, so it has to name the task of the body."""
    try:
        header = get_http_request().headers.get(MCP_NAME_HEADER)
    except RuntimeError:
        return
    if header is not None and decode_header_value(header) != task_id:
        raise MCPError(
            code=HEADER_MISMATCH, message=f"{MCP_NAME_HEADER} does not match the taskId."
        )


def _tool_result(reply: contexts.SpaceReply) -> dict[str, object]:
    return _dumped(
        mt.CallToolResult(
            content=[mt.TextContent(type="text", text=reply.model_dump_json())],
            structured_content=reply.model_dump(mode="json"),
        )
    )


def _tool_error(message: str) -> dict[str, object]:
    return _dumped(
        mt.CallToolResult(content=[mt.TextContent(type="text", text=message)], is_error=True)
    )


def _dumped(result: mt.CallToolResult) -> dict[str, object]:
    return cast(dict[str, object], result.model_dump(by_alias=True, mode="json", exclude_none=True))
