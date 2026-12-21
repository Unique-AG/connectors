"""Create job_leases.

Revision ID: 3f1c2a7d9e10
Revises: none, the first revision
Create Date: 2026-12-19 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "3f1c2a7d9e10"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_leases",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("client_key", sa.Text(), nullable=False),
        sa.Column("chat_id", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("chat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delete_after", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chat_id"),
    )
    op.create_index(op.f("ix_job_leases_client_key"), "job_leases", ["client_key"], unique=False)
    op.create_index(
        op.f("ix_job_leases_delete_after"), "job_leases", ["delete_after"], unique=False
    )
    op.create_index(op.f("ix_job_leases_started_at"), "job_leases", ["started_at"], unique=False)
    op.create_index(op.f("ix_job_leases_user_id"), "job_leases", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_job_leases_user_id"), table_name="job_leases")
    op.drop_index(op.f("ix_job_leases_started_at"), table_name="job_leases")
    op.drop_index(op.f("ix_job_leases_client_key"), table_name="job_leases")
    op.drop_index(op.f("ix_job_leases_delete_after"), table_name="job_leases")
    op.drop_table("job_leases")
