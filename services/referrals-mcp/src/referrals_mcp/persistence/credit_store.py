from datetime import datetime
from datetime import timedelta
from datetime import UTC
from typing import ClassVar, Literal
import uuid

from pydantic import BaseModel
from pydantic import ConfigDict
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects import sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from referrals_mcp.persistence.database import Database
from referrals_mcp.persistence.models import CreditAccountRow
from referrals_mcp.persistence.models import TopUpRow

type TopUpStatus = Literal["pending", "paid", "failed"]
_DAY = timedelta(days=1)


class CreditAccount(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    key: str
    self_registered: bool
    balance: int
    stripe_customer: str | None
    stripe_payment_method: str | None
    recharge_credits: int | None
    recharge_amount: int | None
    recharge_below: int | None
    recharge_refused: bool


class TopUp(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, from_attributes=True)

    id: str
    account_key: str
    credits: int
    amount: int
    currency: str
    automatic: bool
    recharge_below: int | None
    status: TopUpStatus
    checkout_session: str | None


class CreditStore:
    """Every change of a balance is one statement or one transaction, so calls and payments that
    meet, on one server or several, neither lose credits nor spend them twice.
    """

    def __init__(self, database: Database) -> None:
        self._database: Database = database

    async def open_account(self, key: str, *, balance: int, self_registered: bool) -> None:
        """Opens the account `key` with `balance`, unless it is open already."""
        async with self._database.begin() as session:
            dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
            _ = await session.execute(
                dialect.insert(CreditAccountRow)
                .values(
                    key=key,
                    self_registered=self_registered,
                    balance=balance,
                    recharge_refused=False,
                )
                .on_conflict_do_nothing(index_elements=[CreditAccountRow.key])
            )

    async def account(self, key: str) -> CreditAccount | None:
        async with self._database() as session:
            row = await session.get(CreditAccountRow, key)
            return None if row is None else CreditAccount.model_validate(row)

    async def spend(self, key: str, cost: int) -> CreditAccount | None:
        """Takes `cost` off the balance, or returns None and takes nothing when fewer are
        left.
        """
        async with self._database.begin() as session:
            row = (
                await session.execute(
                    update(CreditAccountRow)
                    .where(CreditAccountRow.key == key, CreditAccountRow.balance >= cost)
                    .values(balance=CreditAccountRow.balance - cost)
                    .returning(CreditAccountRow)
                )
            ).scalar_one_or_none()
            return None if row is None else CreditAccount.model_validate(row)

    async def give_back(self, key: str, cost: int) -> None:
        async with self._database.begin() as session:
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == key)
                .values(balance=CreditAccountRow.balance + cost)
            )

    async def begin_top_up(
        self,
        key: str,
        *,
        bought: int,
        amount: int,
        currency: str,
        recharge_below: int | None,
        now: float,
    ) -> TopUp:
        """Records a purchase the client is about to pay in Stripe Checkout."""
        async with self._database.begin() as session:
            row = TopUpRow(
                id=uuid.uuid4().hex,
                account_key=key,
                credits=bought,
                amount=amount,
                currency=currency,
                automatic=False,
                recharge_below=recharge_below,
                status="pending",
                checkout_session=None,
                created_at=datetime.fromtimestamp(now, UTC),
            )
            session.add(row)
            return TopUp.model_validate(row)

    async def begin_recharge(
        self, key: str, *, needed: int, currency: str, max_per_day: int, now: float
    ) -> TopUp | None:
        """The automatic top-up to charge the saved card for now, or None when none is due: no
        card is saved, the last one was refused, enough credits are left for a call that costs
        `needed`, or the account had `max_per_day` in the last 24 hours.

        One that has no outcome yet is returned again rather than a second one begun, so Stripe,
        which knows it by its id, never charges twice for it. The account's row is locked
        meanwhile. Past a day Stripe may have forgotten the id, so it is given up and no card is
        charged again until the client saves one.
        """
        at = datetime.fromtimestamp(now, UTC)
        async with self._database.begin() as session:
            account = await session.get(CreditAccountRow, key, with_for_update=True)
            if (
                account is None
                or account.recharge_refused
                or account.stripe_payment_method is None
                or account.recharge_credits is None
                or account.recharge_amount is None
                or account.recharge_below is None
                or account.balance >= max(account.recharge_below, needed)
            ):
                return None
            automatic = (TopUpRow.account_key == key, TopUpRow.automatic)
            pending = (
                await session.execute(
                    select(TopUpRow, TopUpRow.created_at > at - _DAY).where(
                        *automatic, TopUpRow.status == "pending"
                    )
                )
            ).first()
            if pending is not None:
                row, fresh = pending
                if fresh:
                    return TopUp.model_validate(row)
                row.status = "failed"
                account.recharge_refused = True
                return None
            count = await session.scalar(
                select(func.count()).where(*automatic, TopUpRow.created_at > at - _DAY)
            )
            if count is not None and count >= max_per_day:
                return None
            begun = TopUpRow(
                id=uuid.uuid4().hex,
                account_key=key,
                credits=account.recharge_credits,
                amount=account.recharge_amount,
                currency=currency,
                automatic=True,
                recharge_below=None,
                status="pending",
                checkout_session=None,
                created_at=at,
            )
            session.add(begun)
            return TopUp.model_validate(begun)

    async def set_checkout_session(self, top_up_id: str, session_id: str) -> None:
        async with self._database.begin() as session:
            _ = await session.execute(
                update(TopUpRow).where(TopUpRow.id == top_up_id).values(checkout_session=session_id)
            )

    async def top_up(self, top_up_id: str) -> TopUp | None:
        async with self._database() as session:
            row = await session.get(TopUpRow, top_up_id)
            return None if row is None else TopUp.model_validate(row)

    async def complete_top_up(
        self, top_up_id: str, *, customer: str | None, payment_method: str | None
    ) -> bool:
        """Adds a paid top-up's credits, and keeps the card of one that asked for it. Returns
        whether this call did: only the first report of a payment does. A payment that arrives
        after its top-up was given up still counts.
        """
        async with self._database.begin() as session:
            row = (
                await session.execute(
                    update(TopUpRow)
                    .where(TopUpRow.id == top_up_id, TopUpRow.status != "paid")
                    .values(status="paid")
                    .returning(TopUpRow)
                )
            ).scalar_one_or_none()
            if row is None:
                return False
            values: dict[str, object] = {"balance": CreditAccountRow.balance + row.credits}
            if row.recharge_below is not None and customer and payment_method:
                values |= {
                    "stripe_customer": customer,
                    "stripe_payment_method": payment_method,
                    "recharge_credits": row.credits,
                    "recharge_amount": row.amount,
                    "recharge_below": row.recharge_below,
                    "recharge_refused": False,
                }
                # One begun with the card before is not to be tried with this one.
                await _give_up_pending_recharges(session, row.account_key)
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == row.account_key)
                .values(**values)
            )
            return True

    async def fail_top_up(self, top_up_id: str) -> None:
        """Gives a pending top-up up; when it was automatic, no other is tried until the client
        saves a card again.
        """
        async with self._database.begin() as session:
            row = (
                await session.execute(
                    update(TopUpRow)
                    .where(TopUpRow.id == top_up_id, TopUpRow.status == "pending")
                    .values(status="failed")
                    .returning(TopUpRow)
                )
            ).scalar_one_or_none()
            if row is not None and row.automatic:
                _ = await session.execute(
                    update(CreditAccountRow)
                    .where(CreditAccountRow.key == row.account_key)
                    .values(recharge_refused=True)
                )

    async def stop_recharges(self, key: str) -> None:
        """Makes no automatic top-up due from here on, while the card is still being deleted."""
        async with self._database.begin() as session:
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == key)
                .values(recharge_refused=True)
            )

    async def forget_card(self, key: str) -> None:
        """Stops automatic top-ups and forgets Stripe's ids of the card and the customer."""
        async with self._database.begin() as session:
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == key)
                .values(
                    stripe_customer=None,
                    stripe_payment_method=None,
                    recharge_credits=None,
                    recharge_amount=None,
                    recharge_below=None,
                    recharge_refused=False,
                )
            )
            await _give_up_pending_recharges(session, key)


async def _give_up_pending_recharges(session: AsyncSession, key: str) -> None:
    _ = await session.execute(
        update(TopUpRow)
        .where(TopUpRow.account_key == key, TopUpRow.automatic, TopUpRow.status == "pending")
        .values(status="failed")
    )
