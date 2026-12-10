from pathlib import Path

import pytest
from fastmcp import FastMCP

from mcp_architecture.tool_coverage import CALLED_TOOLS, untested_tools

pytest_plugins = ["pytester"]

SERVER = FastMCP(name="Kiosk")


@SERVER.tool
def get_product() -> str:
    """Read one product."""
    return "product"


@SERVER.tool
def list_orders() -> str:
    """List the orders."""
    return "orders"


def write_service(root: Path, *, called: list[str] | None, untested: list[str]) -> None:
    listed = ", ".join(f'"{name}"' for name in untested)
    (root / "pyproject.toml").write_text(f"[tool.mcp-architecture]\nuntested-tools = [{listed}]\n")
    if called is not None:
        (root / CALLED_TOOLS).parent.mkdir(parents=True, exist_ok=True)
        names = ", ".join(f'"{name}"' for name in called)
        (root / CALLED_TOOLS).write_text(f"[{names}]")


class TestUntestedTools:
    async def test_passes_when_every_tool_is_called(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=["get_product", "list_orders"], untested=[])

        assert await untested_tools(SERVER, tmp_path) == []

    async def test_names_a_tool_no_test_calls(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=["get_product"], untested=[])

        [finding] = await untested_tools(SERVER, tmp_path)

        assert "['list_orders']" in finding

    async def test_accepts_a_listed_untested_tool(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=["get_product"], untested=["list_orders"])

        assert await untested_tools(SERVER, tmp_path) == []

    async def test_asks_to_drop_a_listed_tool_that_is_called_now(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=["get_product", "list_orders"], untested=["list_orders"])

        [finding] = await untested_tools(SERVER, tmp_path)

        assert "remove them" in finding and "['list_orders']" in finding

    async def test_asks_to_drop_a_listed_tool_the_server_lacks(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=["get_product", "list_orders"], untested=["gone_tool"])

        [finding] = await untested_tools(SERVER, tmp_path)

        assert "['gone_tool']" in finding

    async def test_asks_for_a_pytest_run_when_no_record_exists(self, tmp_path: Path) -> None:
        write_service(tmp_path, called=None, untested=[])

        [finding] = await untested_tools(SERVER, tmp_path)

        assert "uv run pytest" in finding


class TestRecording:
    def test_records_each_tool_called_through_a_client(self, pytester: pytest.Pytester) -> None:
        (pytester.path / "tests").mkdir()
        (pytester.path / "tests" / "offline_server.py").write_text("")
        pytester.makepyfile(
            test_calls="""
            from fastmcp import Client, FastMCP

            async def test_calls() -> None:
                mcp = FastMCP()

                @mcp.tool
                def ping() -> str:
                    return "pong"

                async with Client(mcp) as client:
                    await client.call_tool("ping")
            """
        )

        pytester.runpytest_subprocess("-o", "asyncio_mode=auto").assert_outcomes(passed=1)

        assert (pytester.path / CALLED_TOOLS).read_text() == '["ping"]'
