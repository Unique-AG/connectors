"""The answers a test client gives when a tool asks."""

from collections.abc import Awaitable, Callable

from mcp_types import ElicitRequestFormParams
from mcp_types import ElicitResult

type Handler = Callable[[str, object, ElicitRequestFormParams, object], Awaitable[ElicitResult]]

ERAS = ["legacy", "auto"]
"""`legacy` speaks 2025-11-25, where the tool waits. `auto` speaks 2026-07-28: it is re-run."""

AGREE = ElicitResult(action="accept", content={"answer": "confirm"})
KEEP = ElicitResult(action="accept", content={"answer": "cancel"})


def answering(answer: ElicitResult) -> tuple[Handler, list[ElicitRequestFormParams]]:
    """A client that gives this answer, and the forms it was shown."""
    shown: list[ElicitRequestFormParams] = []

    async def handler(
        _message: str, _response_type: object, params: ElicitRequestFormParams, _context: object
    ) -> ElicitResult:
        shown.append(params)
        return answer

    return handler, shown


async def approve(
    _message: str, _response_type: object, _params: ElicitRequestFormParams, _context: object
) -> ElicitResult:
    return AGREE
