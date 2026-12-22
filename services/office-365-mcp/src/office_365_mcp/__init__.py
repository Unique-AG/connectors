"""Office 365 MCP: FastMCP server over Microsoft 365 via Microsoft Graph."""

import os

# Off unless set: FastMCP would otherwise ask PyPI for a newer version on every start.
os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")

import fastmcp  # noqa: E402 - after the default above, which fastmcp reads when it loads

# For when something imported fastmcp before this package, and its settings missed the default.
if os.environ["FASTMCP_CHECK_FOR_UPDATES"] == "off":
    fastmcp.settings.check_for_updates = "off"
