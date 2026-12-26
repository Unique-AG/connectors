"""Add credits.

Revision ID: dbe1f41c679e
Revises: c4d8e2f6a913
Create Date: 2026-12-22 14:56:41.269397
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "dbe1f41c679e"
down_revision: str | Sequence[str] | None = "c4d8e2f6a913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "credit_accounts",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("self_registered", sa.Boolean(), nullable=False),
        sa.Column("balance", sa.BigInteger(), nullable=False),
        sa.Column("stripe_customer", sa.Text(), nullable=True),
        sa.Column("stripe_payment_method", sa.Text(), nullable=True),
        sa.Column("recharge_credits", sa.BigInteger(), nullable=True),
        sa.Column("recharge_amount", sa.BigInteger(), nullable=True),
        sa.Column("recharge_below", sa.BigInteger(), nullable=True),
        sa.Column("recharge_refused", sa.Boolean(), nullable=False),
        sa.CheckConstraint("balance >= 0", name="credit_accounts_balance_not_negative"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "credit_top_ups",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("account_key", sa.Text(), nullable=False),
        sa.Column("credits", sa.BigInteger(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("automatic", sa.Boolean(), nullable=False),
        sa.Column("recharge_below", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("checkout_session", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_key"], ["credit_accounts.key"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_credit_top_ups_account_key"), "credit_top_ups", ["account_key"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_credit_top_ups_account_key"), table_name="credit_top_ups")
    op.drop_table("credit_top_ups")
    op.drop_table("credit_accounts")
