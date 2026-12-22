# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

"""What more than one layer uses. `packages/mcp-architecture/guides/shared.md` has the rules."""

from swiss_registry_mcp.shared.utils import may_retry
from swiss_registry_mcp.shared.utils import RETRY_GATE

__all__ = ["RETRY_GATE", "may_retry"]
