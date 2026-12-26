class FileSystemError(Exception):
    """What was asked for is not possible, in words the caller can act on."""


class MissingPathError(FileSystemError):
    """Nothing the user may see is at the path."""
