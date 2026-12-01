# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context

from edgar_mcp.contexts import RecentFilers
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream


def get_persistence(ctx: Context = CurrentContext()) -> Persistence:
    return cast(Persistence, ctx.lifespan_context["persistence"])


def get_upstream(ctx: Context = CurrentContext()) -> Upstream:
    return cast(Upstream, ctx.lifespan_context["upstream"])


def get_recent_filers(ctx: Context = CurrentContext()) -> RecentFilers:
    return cast(RecentFilers, ctx.lifespan_context["recent_filers"])
