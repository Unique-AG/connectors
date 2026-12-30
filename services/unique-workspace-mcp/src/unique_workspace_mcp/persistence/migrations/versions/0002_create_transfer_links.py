"""Create transfer_links, where unused upload and download links wait.

Revision ID: 0002_create_transfer_links
Revises: 0001_create_kv_store
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_create_transfer_links"
down_revision = "0001_create_kv_store"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transfer_links",
        sa.Column("key_hash", sa.Text(), nullable=False),
        sa.Column("sealed", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key_hash"),
    )
    op.create_index("ix_transfer_links_expires_at", "transfer_links", ["expires_at"])


def downgrade() -> None:
    op.drop_table("transfer_links")
