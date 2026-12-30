from collections.abc import Generator
from contextlib import contextmanager

from fastmcp.exceptions import ToolError

from unique_workspace_mcp import contexts


@contextmanager
def told_to_the_client() -> Generator[None]:
    """Passes on why a context refused. Any other error reaches the client as the tool's name."""
    try:
        yield
    except (
        contexts.FileSystemError,
        contexts.ScheduleError,
        contexts.SpaceAnswerError,
        contexts.UserMemoryError,
    ) as error:
        raise ToolError(str(error)) from error
