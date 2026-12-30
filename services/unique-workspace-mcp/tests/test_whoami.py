from typing import cast

import pytest

from tests.conftest import CallTool
from tests.conftest import Json
from tests.fake_unique import FakeUnique
from tests.offline_server import SIGNED_IN


async def test_shows_the_user_their_home_the_top_folders_and_the_spaces(
    call_tool: CallTool, unique: FakeUnique
) -> None:
    unique.homes[f"/home-{SIGNED_IN.user_id}"] = unique.add_folder("/home/ada")
    _ = unique.add_folder("/Legal")
    for name in ("One", "Two", "Three", "Four"):
        _ = unique.add_space(name)

    shown = await call_tool("whoami")

    assert (shown["name"], shown["email"]) == ("Ada Example", "ada@example.com")
    assert shown["home_folder"] == "/home/ada"
    assert shown["top_folders"] == ["/home", "/Legal"]
    assert len(cast(list[Json], shown["spaces"])) == 3
    assert shown["more_spaces"] == 1
    assert shown["memory"] == "on"


async def test_works_without_a_home_and_without_user_details(
    call_tool: CallTool, unique: FakeUnique
) -> None:
    unique.failing[f"GET /users/{SIGNED_IN.user_id}"] = 403

    shown = await call_tool("whoami")

    assert (shown["name"], shown["home_folder"]) == (None, None)


@pytest.mark.parametrize("path", ["/users-service", "/flags-service"])
async def test_shows_memory_as_unavailable_when_its_switch_cannot_be_read(
    call_tool: CallTool, unique: FakeUnique, path: str
) -> None:
    unique.failing[f"POST {path}"] = 500

    assert (await call_tool("whoami"))["memory"] == "unavailable"
