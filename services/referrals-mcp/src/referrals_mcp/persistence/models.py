from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy import Boolean
from sqlalchemy import CheckConstraint
from sqlalchemy import DateTime
from sqlalchemy import ForeignKey
from sqlalchemy import Text
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column


class Base(DeclarativeBase):
    """Every table's model subclasses it, so `alembic revision --autogenerate` sees it."""


class JobRow(Base):
    """The server's record of a job: its lease, the pool user its Unique calls go as, reserved
    at `started_at` for the opaque key of the OAuth client that started it and ended at
    `ended_at`, and its chat record, the chat it opened and when, and when that chat is deleted.
    A job whose lease has ended counts toward no cap. A lead's job keeps the `generated_at` of the
    drawing its network was first sealed to, or "" when that first seal found none, so every
    later read seals the same one.
    """

    __tablename__: str = "jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, index=True)
    client_key: Mapped[str] = mapped_column(Text, index=True)
    chat_id: Mapped[str | None] = mapped_column(Text, unique=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    chat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delete_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    drawing: Mapped[str | None] = mapped_column(Text)


class PersonRow(Base):
    """A person id a run's answer gave the OAuth client with the opaque key `client_key`: a
    `cw-…` client id or an `nc-…` candidate id, and the pool user whose files the space keeps it
    in, the only one a later job about that person may run as.
    """

    __tablename__: str = "person_ids"

    client_key: Mapped[str] = mapped_column(Text, primary_key=True)
    person_id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CreditAccountRow(Base):
    """The credits of one OAuth client, under an opaque key: an HMAC of the client id, which is
    stored nowhere. A row holds nothing that names the client, its card or what it asked for.
    """

    __tablename__: str = "credit_accounts"
    __table_args__: tuple[CheckConstraint] = (
        CheckConstraint("balance >= 0", name="credit_accounts_balance_not_negative"),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    # Whether the client signed itself up, so the row is all that makes it known.
    self_registered: Mapped[bool] = mapped_column(Boolean)
    balance: Mapped[int] = mapped_column(BigInteger)
    # Stripe's ids of the customer and the card kept for automatic top-ups; null without one.
    stripe_customer: Mapped[str | None] = mapped_column(Text)
    stripe_payment_method: Mapped[str | None] = mapped_column(Text)
    # The pack an automatic top-up buys, and the balance it is bought under.
    recharge_credits: Mapped[int | None] = mapped_column(BigInteger)
    recharge_amount: Mapped[int | None] = mapped_column(BigInteger)
    recharge_below: Mapped[int | None] = mapped_column(BigInteger)
    # An automatic top-up was refused, so none is tried until the client saves a card again.
    recharge_refused: Mapped[bool] = mapped_column(Boolean)


class ChargeRow(Base):
    """What one call took off a balance, kept until the call's end is recorded. One left behind
    was never recorded, as when the database or the server failed, and is given back.
    """

    __tablename__: str = "credit_charges"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    account_key: Mapped[str] = mapped_column(
        Text, ForeignKey("credit_accounts.key", ondelete="CASCADE")
    )
    cost: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TopUpRow(Base):
    """One purchase of credits. Stripe is given its id and nothing else of ours, and it is what
    makes a payment count once, however often Stripe reports it.
    """

    __tablename__: str = "credit_top_ups"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    account_key: Mapped[str] = mapped_column(
        Text, ForeignKey("credit_accounts.key", ondelete="CASCADE"), index=True
    )
    credits: Mapped[int] = mapped_column(BigInteger)
    # In the currency's smallest unit, as Stripe counts it.
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    # Charged to the saved card by the server, rather than paid by the client in Stripe Checkout.
    automatic: Mapped[bool] = mapped_column(Boolean)
    # For a purchase that saves its card: buy the same again under this balance.
    recharge_below: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text)
    checkout_session: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
