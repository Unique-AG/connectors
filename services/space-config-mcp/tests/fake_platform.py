"""The platform, as `revert_space` and `import_space_config` see it, recording what they write."""

from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from types import SimpleNamespace
from typing import cast, final
from unittest.mock import AsyncMock
from unittest.mock import patch

import unique_sdk

from space_config_mcp.persistence import Persistence

SPACE = "assistant_testspace"


@final
class Platform:
    """The calls the fake platform received."""

    def __init__(
        self,
        *,
        update_space: AsyncMock,
        snapshot: AsyncMock,
        catalogue: AsyncMock,
        modify_module: AsyncMock,
        list_modules: AsyncMock,
    ) -> None:
        self.update_space: AsyncMock = update_space
        self.snapshot: AsyncMock = snapshot
        self.catalogue: AsyncMock = catalogue
        self.modify_module: AsyncMock = modify_module
        self.list_modules: AsyncMock = list_modules

    @property
    def written(self) -> dict[str, object]:
        """The fields of the space update."""
        call = self.update_space.await_args
        assert call is not None
        return cast(dict[str, object], call.kwargs)

    @property
    def modules_written(self) -> dict[str, dict[str, object]]:
        """The configuration written to each module, by module id."""
        return {
            str(cast(object, call.kwargs["id"])): cast(
                dict[str, object], call.kwargs["configuration"]
            )
            for call in self.modify_module.await_args_list
        }

    def assert_nothing_written(self) -> None:
        self.snapshot.assert_not_awaited()
        self.update_space.assert_not_awaited()
        self.modify_module.assert_not_awaited()


@contextmanager
def fake_platform(
    *,
    snapshot: Mapping[str, object] | None = None,
    catalogue: Sequence[dict[str, object]] = (),
    modules: Sequence[tuple[str, str]] = (),
    modify_module: AsyncMock | None = None,
    persisted: bool = True,
) -> Generator[Platform]:
    """`modules` are the space's live modules as `(id, name)`."""
    update_space = AsyncMock(return_value=unique_sdk.Space(user_id="u", company_id="c", id=SPACE))
    taken = AsyncMock(
        return_value={"snapshot_id": "cver_pre", "label": "pre", "persisted": persisted}
    )
    servers = AsyncMock(return_value={"mcpServers": list(catalogue)})
    modify = modify_module or AsyncMock(return_value=None)
    listed = AsyncMock(
        return_value=[SimpleNamespace(id=module_id, name=name) for module_id, name in modules]
    )
    with (
        patch.object(Persistence, "get_snapshot", new=AsyncMock(return_value=snapshot)),
        patch("space_config_mcp.contexts.snapshots.manage.snapshot_space", new=taken),
        patch("unique_sdk.Space.update_space_async", new=update_space),
        patch("unique_sdk.MCP.list_servers_async", new=servers),
        patch("unique_sdk.Module.list_async", new=listed),
        patch("unique_sdk.Module.modify_async", new=modify),
    ):
        yield Platform(
            update_space=update_space,
            snapshot=taken,
            catalogue=servers,
            modify_module=modify,
            list_modules=listed,
        )
