from typing import cast

import unique_sdk

SIDE_PANEL_KEY = "sidePanel"


def space_settings(space: unique_sdk.Space) -> dict[str, object]:
    """The space's whole settings object, which the platform replaces on every write."""
    return dict(cast(dict[str, object], space.settings or {}))


def side_panel_block(space: unique_sdk.Space) -> dict[str, object]:
    """The `sidePanel` block of the space's settings, or an empty one when it has none."""
    block = space_settings(space).get(SIDE_PANEL_KEY)
    return dict(cast(dict[str, object], block)) if isinstance(block, dict) else {}
