"""Create company_facts and company_facts_load.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30 17:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "company_facts",
        sa.Column("cik", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("entity_name", sa.Text(), nullable=False),
        sa.Column("zip_entry_date", sa.DateTime(timezone=False), nullable=False),
        sa.Column("json_bytes", sa.Integer(), nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("cik"),
    )
    # The body is gzipped already: Postgres compressing it again would only cost CPU.
    op.execute("ALTER TABLE company_facts ALTER COLUMN body SET STORAGE EXTERNAL")
    op.create_table(
        "company_facts_load",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column("attempt_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_error", sa.Text(), nullable=True),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("loaded_file_modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("companies_in_file", sa.Integer(), nullable=True),
        sa.Column("companies_changed", sa.Integer(), nullable=True),
        sa.CheckConstraint("id = 1", name="one_row"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("INSERT INTO company_facts_load (id) VALUES (1)")


def downgrade() -> None:
    op.drop_table("company_facts_load")
    op.drop_table("company_facts")
