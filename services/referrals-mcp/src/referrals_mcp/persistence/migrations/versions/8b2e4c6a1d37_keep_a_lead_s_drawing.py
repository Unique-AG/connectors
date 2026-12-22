"""Keep a lead's drawing.

Revision ID: 8b2e4c6a1d37
Revises: 3f1c2a7d9e10
Create Date: 2026-12-22 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "8b2e4c6a1d37"
down_revision: str | Sequence[str] | None = "3f1c2a7d9e10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("drawing", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "drawing")
