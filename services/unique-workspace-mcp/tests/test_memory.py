from fastmcp import Client
from fastmcp.exceptions import ToolError
import httpx2
import pytest

from tests.conftest import CallTool
from tests.fake_unique import FakeUnique
from tests.offline_server import build_server
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import UpstreamSettings


def memory_calls(unique: FakeUnique) -> list[str]:
    return [request.method for request in unique.requests if request.url.path == "/context-memory"]


async def test_reads_the_profile_without_its_header(call_tool: CallTool) -> None:
    assert (await call_tool("read_memory"))["text"] == "## Identity\n- Ada"


async def test_saves_a_change_and_keeps_the_header(call_tool: CallTool, unique: FakeUnique) -> None:
    read = await call_tool("read_memory")

    saved = await call_tool(
        "write_memory", text="## Identity\n- Ada, engineer", expected_version=read["version"]
    )

    assert saved["text"] == "## Identity\n- Ada, engineer"
    assert saved["version"] == (await call_tool("read_memory"))["version"] != read["version"]
    assert "user_id: user-1\n" in unique.memory
    assert "turn_count: 7\n" in unique.memory


async def test_does_not_overwrite_a_profile_that_changed_since(
    call_tool: CallTool, unique: FakeUnique
) -> None:
    read = await call_tool("read_memory")
    unique.memory = "## Identity\n- Ada Lovelace"

    with pytest.raises(ToolError, match="changed since it was read"):
        await call_tool("write_memory", text="## Identity", expected_version=read["version"])

    assert unique.memory == "## Identity\n- Ada Lovelace"


async def test_refuses_a_text_without_sections(call_tool: CallTool, unique: FakeUnique) -> None:
    read = await call_tool("read_memory")

    with pytest.raises(ToolError, match="first `## ` heading"):
        await call_tool("write_memory", text="Ada", expected_version=read["version"])

    assert memory_calls(unique) == ["GET"]


@pytest.mark.parametrize("tool", ["read_memory", "write_memory"])
class TestSwitchedOff:
    """Reading would already create a profile in Unique, so nothing may reach the memory."""

    async def refused(self, call_tool: CallTool, tool: str, *, why: str) -> None:
        given = {"text": "## Identity", "expected_version": "x"} if tool == "write_memory" else {}
        with pytest.raises(ToolError, match=why):
            await call_tool(tool, **given)

    async def test_for_the_company(
        self, call_tool: CallTool, unique: FakeUnique, tool: str
    ) -> None:
        unique.memory_flag = False

        await self.refused(call_tool, tool, why="switched off for the user's company")

        assert memory_calls(unique) == []

    async def test_by_the_user(self, call_tool: CallTool, unique: FakeUnique, tool: str) -> None:
        unique.user_metadata = {"allowUserMemory": False}

        await self.refused(call_tool, tool, why="The user has switched memory off")

        assert memory_calls(unique) == []

    @pytest.mark.parametrize("path", ["/users-service", "/flags-service"])
    async def test_when_the_switch_cannot_be_read(
        self, *, call_tool: CallTool, unique: FakeUnique, tool: str, path: str
    ) -> None:
        unique.failing[f"POST {path}"] = 500

        await self.refused(call_tool, tool, why="500")

        assert memory_calls(unique) == []

    async def test_when_the_server_is_not_connected_to_the_switch(
        self,
        *,
        upstream_settings: UpstreamSettings,
        persistence: Persistence,
        unique: FakeUnique,
        tool: str,
    ) -> None:
        settings = upstream_settings.model_copy(update={"feature_flags_url": None})
        server = build_server(settings, persistence, httpx2.MockTransport(unique))
        given = {"text": "## Identity", "expected_version": "x"} if tool == "write_memory" else {}

        async with Client(server) as client:
            with pytest.raises(ToolError, match="cannot tell whether memory"):
                _ = await client.call_tool(tool, given)

        assert memory_calls(unique) == []
