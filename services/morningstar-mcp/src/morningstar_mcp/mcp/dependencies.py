# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context

from morningstar_mcp.persistence import Persistence
from morningstar_mcp.upstream import Upstream


def get_persistence(ctx: Context = CurrentContext()) -> Persistence:
    return cast(Persistence, ctx.lifespan_context["persistence"])


def get_upstream(ctx: Context = CurrentContext()) -> Upstream:
    return cast(Upstream, ctx.lifespan_context["upstream"])
