# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00

from typing import cast

from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context

from swiss_registry_mcp import contexts
from swiss_registry_mcp.persistence import Persistence
from swiss_registry_mcp.upstream import Upstream


def get_persistence(ctx: Context = CurrentContext()) -> Persistence:
    return cast(Persistence, ctx.lifespan_context["persistence"])


def get_upstream(ctx: Context = CurrentContext()) -> Upstream:
    return cast(Upstream, ctx.lifespan_context["upstream"])


def get_person_settings(ctx: Context = CurrentContext()) -> contexts.PersonSettings:
    return cast(contexts.PersonSettings, ctx.lifespan_context["persons"])
