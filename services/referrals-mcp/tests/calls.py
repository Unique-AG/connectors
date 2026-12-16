from fastmcp.client.client import CallToolResult
from mcp_types import TextContent

from referrals_mcp.contexts import JobStatus
from referrals_mcp.contexts.networks import NetworkResult
from tests.offline_server import McpClient


def status(result: CallToolResult) -> JobStatus:
    return JobStatus.model_validate(result.structured_content)


async def get_job(client: McpClient, job_id: str) -> JobStatus:
    return status(await client.call_tool("get_job", {"job_id": job_id}))


def error_text(result: CallToolResult) -> str:
    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


def network(result: JobStatus) -> NetworkResult:
    assert result.network is not None
    return result.network
