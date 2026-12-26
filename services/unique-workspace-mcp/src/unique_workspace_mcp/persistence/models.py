# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Every table's model subclasses it, so `alembic revision --autogenerate` sees it."""
