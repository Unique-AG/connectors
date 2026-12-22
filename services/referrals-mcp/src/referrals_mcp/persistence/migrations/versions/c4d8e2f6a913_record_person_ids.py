"""Record the pool user of each person id.

Revision ID: c4d8e2f6a913
Revises: 8b2e4c6a1d37
Create Date: 2026-12-22 13:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "c4d8e2f6a913"
down_revision: str | Sequence[str] | None = "8b2e4c6a1d37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "person_ids",
        sa.Column("client_key", sa.Text(), nullable=False),
        sa.Column("person_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("client_key", "person_id"),
    )


def downgrade() -> None:
    op.drop_table("person_ids")
