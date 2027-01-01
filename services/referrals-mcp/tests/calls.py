from fastmcp.client.client import CallToolResult
from mcp_types import TextContent
import pytest

from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts import NetworkResult
from referrals_mcp.contexts import NewsResult
from tests.offline_server import McpClient


def status(result: CallToolResult) -> JobStatus:
    return JobStatus.model_validate(result.structured_content)


async def get_job(client: McpClient, job_id: str) -> JobStatus:
    return status(await client.call_tool("get_job", {"job_id": job_id}))


_NO_RESULT = "This research has no result, and calling get_job again will not change that."
CHAT_GONE = f"{_NO_RESULT} Only a new research can give one, which takes 30 minutes to 2 hours."
MAY_WORK = f"{_NO_RESULT} A new research may work, and takes 30 minutes to 2 hours."
WILL_FAIL = f"{_NO_RESULT} A new research will most likely fail too."


def no_result_reasons(caplog: pytest.LogCaptureFixture) -> list[tuple[object, object]]:
    """The chat and the reason of each research logged as ended without a result."""
    return [
        (record.__dict__["chat_id"], record.__dict__["reason"])
        for record in caplog.records
        if record.getMessage() == "A research ended without a result"
    ]


def error_text(result: CallToolResult) -> str:
    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


def network(result: JobStatus) -> NetworkResult:
    assert result.network is not None
    return result.network


def news(result: JobStatus) -> NewsResult:
    assert result.news is not None
    return result.news
