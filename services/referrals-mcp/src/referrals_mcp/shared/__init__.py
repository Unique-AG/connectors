# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

"""What more than one layer uses, below every layer but `telemetry`.

- `contracts/`: the types two layers agree on without importing each other, as `upstream` and
  `persistence` cannot. Interfaces and value models only, such as a store's protocol or the
  credentials a signed-in user's calls carry; what implements them lives in the layer above.
  import-linter keeps storage, HTTP and crypto libraries out of it.
- `utils/`: helpers, such as a formatter or a date rule.

Each is empty until two layers need it: what one layer uses stays in that layer. Nothing here
imports fastmcp, MCP or a layer above. Expose each name here, never the module it lives in.
"""

from referrals_mcp.shared.utils import has_duplicates

__all__ = ["has_duplicates"]
