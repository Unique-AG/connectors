from fastmcp.exceptions import ToolError


class FileTransferError(ToolError):
    """A file problem whose message is safe to show the model. `code` and `detail` are for logs."""

    def __init__(self, code: str, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.code: str = code
        self.detail: str | None = detail


def internal(detail: str) -> FileTransferError:
    return FileTransferError(
        "internal",
        "The file could not be transferred because of an internal error. Nothing was sent. "
        "Not retryable.",
        detail=detail,
    )


def megabytes(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB" if size >= 1_000_000 else f"{size / 1_000:.1f} KB"
