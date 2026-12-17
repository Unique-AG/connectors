import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import cast

import pytest

from mcp_architecture.check import check_service, main
from mcp_architecture.surface import SERVER_SNAPSHOT, TOOLS_SNAPSHOT

KEPT = {
    "mask": "True",
    "tool": (
        "    @mcp.tool\n"
        "    def get_product(product_id: Annotated[str, Field(description='An id.')]) -> str:\n"
        '        """Read one product."""\n'
        "        return product_id\n"
    ),
}
OFFLINE_SERVER = (
    "from collections.abc import AsyncGenerator\n"
    "from contextlib import asynccontextmanager\n"
    "from typing import Annotated\n\n"
    "from fastmcp import FastMCP\n"
    "from pydantic import Field\n\n\n"
    "@asynccontextmanager\n"
    "async def offline_server() -> AsyncGenerator[FastMCP]:\n"
    "    mcp = FastMCP(name='Kiosk', mask_error_details={mask})\n\n"
    "{tool}\n"
    "    yield mcp\n"
)
HIDDEN_SETTINGS = (
    "from pydantic_settings import BaseSettings, SettingsConfigDict\n\n\n"
    "class KioskSettings(BaseSettings):\n"
    "    model_config = SettingsConfigDict(hide_input_in_errors=True)\n"
)


def write_service(
    root: Path,
    *,
    package: str = "kiosk",
    settings: str = HIDDEN_SETTINGS,
    server: dict[str, str] | None = None,
    surface_version: str | None = "1.0.0",
) -> Path:
    """An MCP named after `package`, whose `tests/offline_server.py` builds `server`."""
    pyproject = f'[project]\nname = "{package.replace("_", "-")}"\n'
    if surface_version:
        pyproject += f'\n[tool.mcp-architecture]\nsurface-version = "{surface_version}"\n'
    (root / "pyproject.toml").write_text(pyproject)
    source = root / "src" / package
    source.mkdir(parents=True)
    (source / "__init__.py").write_text("")
    (source / "settings.py").write_text(settings)
    (source / "main.py").write_text(f"from {package}.settings import KioskSettings\n")
    (root / "tests").mkdir()
    (root / "tests" / "offline_server.py").write_text(OFFLINE_SERVER.format(**(server or KEPT)))
    return root


@pytest.fixture(autouse=True)
def importable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "path", [str(tmp_path / "src"), *sys.path])
    importlib.invalidate_caches()


async def test_an_mcp_that_keeps_every_rule_passes(tmp_path: Path) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)

    assert await check_service(service) == []


async def test_update_records_what_a_client_sees(tmp_path: Path) -> None:
    service = write_service(tmp_path)

    assert await check_service(service, update=True) == []
    assert '"name": "get_product"' in (service / TOOLS_SNAPSHOT).read_text()


async def test_the_tools_snapshot_stays_a_list_of_tools(tmp_path: Path) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)

    text = (service / TOOLS_SNAPSHOT).read_text()
    tools = cast(list[dict[str, object]], json.loads(text))

    assert [tool["name"] for tool in tools] == ["get_product"]
    assert text == json.dumps(tools, indent=2, sort_keys=True) + "\n"


async def test_a_missing_snapshot_is_a_finding(tmp_path: Path) -> None:
    assert await check_service(write_service(tmp_path)) == [
        f"{TOOLS_SNAPSHOT}, {SERVER_SNAPSHOT} missing. Run `uv run poe surface`."
    ]


def bump(service: Path, version: str) -> None:
    pyproject = service / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace('"1.0.0"', f'"{version}"'))


def edit_description(service: Path, text: str) -> None:
    offline = service / "tests" / "offline_server.py"
    offline.write_text(offline.read_text().replace("Read one product.", text))


async def test_a_changed_description_is_a_finding_that_names_the_version_to_set(
    tmp_path: Path,
) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)
    edit_description(service, "Fetch one product.")

    (finding,) = await check_service(service)

    assert finding.startswith(
        f"What a client sees no longer matches {TOOLS_SNAPSHOT} and {SERVER_SNAPSHOT}."
    )
    assert 'Set `surface-version = "1.1.0"` or higher' in finding
    assert "- minor: tool `get_product`: description changed" in finding
    assert '-    "description": "Read one product.",' in finding
    assert '+    "description": "Fetch one product.",' in finding


async def test_surface_refuses_to_record_a_change_until_the_version_is_raised(
    tmp_path: Path,
) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)
    edit_description(service, "Fetch one product.")

    (finding,) = await check_service(service, update=True)

    assert finding.startswith("Not recorded. The change needs a MINOR surface-version raise")
    assert "Read one product." in (service / TOOLS_SNAPSHOT).read_text()


async def test_surface_records_a_change_once_the_version_is_raised_enough(
    tmp_path: Path,
) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)
    edit_description(service, "Fetch one product.")
    bump(service, "1.1.0")

    assert await check_service(service, update=True) == []
    assert await check_service(service) == []
    assert '"surface-version": "1.1.0"' in (service / SERVER_SNAPSHOT).read_text()


async def test_a_removed_tool_needs_a_major_raise(tmp_path: Path) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)
    offline = service / "tests" / "offline_server.py"
    offline.write_text(OFFLINE_SERVER.format(mask="True", tool="    pass\n"))
    bump(service, "1.9.0")

    (finding,) = await check_service(service, update=True)

    assert 'Set `surface-version = "2.0.0"` or higher' in finding
    assert "- major: tool `get_product` removed or renamed" in finding


async def test_a_lowered_version_is_refused(tmp_path: Path) -> None:
    service = write_service(tmp_path, surface_version="1.2.0")
    await check_service(service, update=True)
    pyproject = service / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("1.2.0", "1.1.0"))

    (finding,) = await check_service(service, update=True)

    assert "never lowered" in finding


async def test_a_missing_or_invalid_surface_version_is_a_finding(tmp_path: Path) -> None:
    (tmp_path / "missing").mkdir()
    (tmp_path / "invalid").mkdir()
    missing = write_service(tmp_path / "missing", surface_version=None)
    invalid = write_service(tmp_path / "invalid", surface_version="v1")

    (absent,) = await check_service(missing, update=True)
    (malformed,) = await check_service(invalid, update=True)

    assert absent.startswith("Declare `surface-version")
    assert "to a semver MAJOR.MINOR.PATCH" in malformed
    assert not (missing / SERVER_SNAPSHOT).exists()


async def test_the_surface_holds_the_instructions_resources_and_prompts(tmp_path: Path) -> None:
    service = write_service(tmp_path)
    offline = service / "tests" / "offline_server.py"
    offline.write_text(
        offline.read_text()
        .replace("name='Kiosk',", "name='Kiosk', instructions='Sell kiosks.',")
        .replace(
            "    yield mcp\n",
            "    @mcp.resource('skill://sell/SKILL.md', mime_type='text/markdown',"
            " description='How to sell.')\n"
            "    def skill() -> str:\n"
            "        return 'Sell it.'\n\n"
            "    @mcp.prompt\n"
            "    def pitch(product: str) -> str:\n"
            "        'Pitch a product.'\n"
            "        return product\n\n"
            "    yield mcp\n",
        )
    )

    await check_service(service, update=True)
    recorded = cast(dict[str, object], json.loads((service / SERVER_SNAPSHOT).read_text()))

    assert recorded["instructions"] == "Sell kiosks."
    assert recorded["resources"] == [
        {
            "name": "skill",
            "uri": "skill://sell/SKILL.md",
            "description": "How to sell.",
            "mimeType": "text/markdown",
            "sha256": hashlib.sha256(b"Sell it.").hexdigest(),
        }
    ]
    assert recorded["prompts"] == [
        {
            "name": "pitch",
            "description": "Pitch a product.",
            "arguments": [{"name": "product", "required": True}],
        }
    ]


async def test_a_snapshot_in_another_format_is_a_finding_and_is_replaced_by_surface(
    tmp_path: Path,
) -> None:
    service = write_service(tmp_path)
    await check_service(service, update=True)
    (service / SERVER_SNAPSHOT).write_text("[]\n")

    (finding,) = await check_service(service)

    assert finding.startswith(f"{TOOLS_SNAPSHOT} and {SERVER_SNAPSHOT} are not a surface snapshot.")
    assert await check_service(service, update=True) == []
    assert await check_service(service) == []


@pytest.mark.parametrize(
    ("server", "expected"),
    [
        (
            {
                **KEPT,
                "tool": "    @mcp.tool\n    def get_product(product_id: str) -> str:\n"
                "        return product_id\n",
            },
            "Give these a docstring or a Field(description=...): "
            "['get_product', 'get_product(product_id)']",
        ),
        ({**KEPT, "mask": "False"}, "Create the server with mask_error_details=True."),
    ],
    ids=["an undescribed tool", "unmasked error details"],
)
async def test_a_server_that_breaks_a_rule_is_a_finding(
    tmp_path: Path, server: dict[str, str], expected: str
) -> None:
    service = write_service(tmp_path, server=server)

    assert expected in await check_service(service, update=True)


async def test_a_tool_whose_input_combines_schemas_at_its_root_is_a_finding(
    tmp_path: Path,
) -> None:
    either_key = (
        "    from fastmcp.tools import Tool\n\n"
        "    def find_product(sku: str) -> str:\n"
        '        """Find a product."""\n'
        "        return sku\n\n"
        "    schema = {'type': 'object', 'anyOf': [{'required': ['sku']}],\n"
        "              'properties': {'sku': {'type': 'string', 'description': 'A SKU.'}}}\n"
        "    tool = Tool.from_function(find_product)\n"
        "    mcp.add_tool(tool.model_copy(update={'parameters': schema}))\n"
    )
    service = write_service(tmp_path, server={**KEPT, "tool": either_key})

    assert await check_service(service, update=True) == [
        "Some clients reject these tools, make their input a plain object: ['find_product: anyOf']"
    ]


async def test_settings_that_would_print_their_input_are_a_finding(tmp_path: Path) -> None:
    shown = (
        "from pydantic_settings import BaseSettings\n\n\nclass KioskSettings(BaseSettings): ...\n"
    )
    service = write_service(tmp_path, package="leaky_kiosk", settings=shown)

    assert await check_service(service, update=True) == [
        "Build the model_config of these with mcp_configs.shared_config: "
        "['leaky_kiosk.settings.KioskSettings']"
    ]


async def test_an_mcp_without_an_offline_server_is_a_finding(tmp_path: Path) -> None:
    service = write_service(tmp_path)
    (service / "tests" / "offline_server.py").unlink()

    assert await check_service(service, update=True) == [
        "tests/offline_server.py has no `offline_server()`: the checks list the tools of the "
        "server it builds."
    ]


@pytest.mark.parametrize(("snapshot", "status"), [(True, 0), (False, 1)])
def test_main_exits_with_1_on_a_finding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    snapshot: bool,
    status: int,
) -> None:
    write_service(tmp_path)
    monkeypatch.chdir(tmp_path)
    if snapshot:
        with pytest.raises(SystemExit):
            main(update=True)

    with pytest.raises(SystemExit) as exit_:
        main()

    assert exit_.value.code == status
    assert ("Every architecture check passed." in capsys.readouterr().out) is snapshot
