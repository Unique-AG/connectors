"""Record why a job failed.

Revision ID: e7a5b3d90c24
Revises: c4d8e2f6a913
Create Date: 2026-12-29 12:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "e7a5b3d90c24"
down_revision: str | Sequence[str] | None = "c4d8e2f6a913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "failures",
        sa.Column("chat_id", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("forget_after", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("chat_id"),
    )
    op.create_index("ix_failures_forget_after", "failures", ["forget_after"])


def downgrade() -> None:
    op.drop_table("failures")
