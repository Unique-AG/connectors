from datetime import datetime
from datetime import timedelta
from datetime import UTC
from typing import ClassVar, Literal
import uuid

from pydantic import BaseModel
from pydantic import ConfigDict
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects import sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from referrals_mcp.persistence.database import Database
from referrals_mcp.persistence.models import ChargeRow
from referrals_mcp.persistence.models import CreditAccountRow
from referrals_mcp.persistence.models import TopUpRow

type TopUpStatus = Literal["pending", "paid", "failed"]
_DAY = timedelta(days=1)
# Stripe keeps an idempotency key for a day at least; the hour less leaves a charge the time to
# reach it, tries included.
_STRIPE_REMEMBERS = timedelta(hours=23)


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


class Recharge(BaseModel):
    """An automatic top-up and the card it is for, read as one, so a pack agreed to with one card
    is never charged to the next.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    top_up: TopUp
    customer: str
    payment_method: str


class CompletedTopUp(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    # The Stripe customer whose card the top-up's own replaced, which nothing here points to now.
    replaced_customer: str | None


class CreditStore:
    """Every change of a balance is one statement or one transaction, so calls and payments that
    meet, on one server or several, neither lose credits nor spend them twice. One that changes
    an account and its top-ups locks the account first, so two never wait for each other.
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

    async def spend(
        self, key: str, cost: int, *, charge_id: str, now: float
    ) -> CreditAccount | None:
        """Takes `cost` off the balance and records it as the open charge `charge_id`, or returns
        None and takes nothing when fewer are left.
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
            if row is None:
                return None
            session.add(
                ChargeRow(
                    id=charge_id,
                    account_key=key,
                    cost=cost,
                    created_at=datetime.fromtimestamp(now, UTC),
                )
            )
            return CreditAccount.model_validate(row)

    async def close_charge(self, charge_id: str, *, give_back: bool) -> None:
        """Closes an open charge, giving its cost back or not. One closed before stays as it was,
        so this can be tried again when its outcome is unknown.
        """
        async with self._database.begin() as session:
            closed = (
                await session.execute(
                    delete(ChargeRow)
                    .where(ChargeRow.id == charge_id)
                    .returning(ChargeRow.account_key, ChargeRow.cost)
                )
            ).one_or_none()
            if closed is not None and give_back:
                key, cost = closed
                _ = await session.execute(
                    update(CreditAccountRow)
                    .where(CreditAccountRow.key == key)
                    .values(balance=CreditAccountRow.balance + cost)
                )

    async def charges_opened_before(self, cutoff: float) -> list[str]:
        async with self._database() as session:
            before = datetime.fromtimestamp(cutoff, UTC)
            return list(
                await session.scalars(select(ChargeRow.id).where(ChargeRow.created_at < before))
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
    ) -> Recharge | None:
        """The automatic top-up to charge the saved card for now, or None when none is due: no
        card is saved, the last one was refused, enough credits are left for a call that costs
        `needed`, or the account had `max_per_day` in the last 24 hours.

        One that has no outcome yet is returned again rather than a second one begun, so Stripe,
        which knows it by its id, never charges twice for it. The account's row is locked
        meanwhile. Before Stripe may have forgotten the id it is given up, and no card is
        charged again until the client saves one.
        """
        at = datetime.fromtimestamp(now, UTC)
        async with self._database.begin() as session:
            account = await session.get(CreditAccountRow, key, with_for_update=True)
            if (
                account is None
                or account.recharge_refused
                or account.stripe_customer is None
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
                    select(TopUpRow, TopUpRow.created_at > at - _STRIPE_REMEMBERS).where(
                        *automatic, TopUpRow.status == "pending"
                    )
                )
            ).first()
            if pending is not None:
                row, fresh = pending
                if fresh:
                    return Recharge(
                        top_up=TopUp.model_validate(row),
                        customer=account.stripe_customer,
                        payment_method=account.stripe_payment_method,
                    )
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
            return Recharge(
                top_up=TopUp.model_validate(begun),
                customer=account.stripe_customer,
                payment_method=account.stripe_payment_method,
            )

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
    ) -> CompletedTopUp | None:
        """Adds a paid top-up's credits, and keeps the card of one that asked for it. Returns
        None when an earlier report of the payment did. A payment that arrives after its top-up
        was given up still counts.
        """
        async with self._database.begin() as session:
            account = await _lock_account_of(session, top_up_id)
            if account is None:
                return None
            before = account.stripe_customer
            replaced = None
            row = (
                await session.execute(
                    update(TopUpRow)
                    .where(TopUpRow.id == top_up_id, TopUpRow.status != "paid")
                    .values(status="paid")
                    .returning(TopUpRow)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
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
                replaced = before if before != customer else None
                # One begun with the card before is not to be tried with this one.
                await _give_up_pending_recharges(session, row.account_key)
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == row.account_key)
                .values(**values)
            )
            return CompletedTopUp(replaced_customer=replaced)

    async def fail_top_up(self, top_up_id: str) -> None:
        """Gives a pending top-up up; when it was automatic, no other is tried until the client
        saves a card again.
        """
        async with self._database.begin() as session:
            if await _lock_account_of(session, top_up_id) is None:
                return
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

    async def stop_recharges(self, key: str, customer: str) -> None:
        """Makes no automatic top-up due from here on, while the card of `customer` is still being
        deleted, unless a payment saved another card meanwhile.
        """
        async with self._database.begin() as session:
            _ = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == key, CreditAccountRow.stripe_customer == customer)
                .values(recharge_refused=True)
            )

    async def forget_card(self, key: str, customer: str) -> None:
        """Stops automatic top-ups and forgets Stripe's ids of `customer` and its card, unless a
        payment saved another card meanwhile, which stays.
        """
        async with self._database.begin() as session:
            forgotten = await session.execute(
                update(CreditAccountRow)
                .where(CreditAccountRow.key == key, CreditAccountRow.stripe_customer == customer)
                .values(
                    stripe_customer=None,
                    stripe_payment_method=None,
                    recharge_credits=None,
                    recharge_amount=None,
                    recharge_below=None,
                    recharge_refused=False,
                )
                .returning(CreditAccountRow.key)
            )
            if forgotten.scalar_one_or_none() is not None:
                await _give_up_pending_recharges(session, key)


async def _lock_account_of(session: AsyncSession, top_up_id: str) -> CreditAccountRow | None:
    return (
        await session.execute(
            select(CreditAccountRow)
            .where(
                CreditAccountRow.key
                == select(TopUpRow.account_key).where(TopUpRow.id == top_up_id).scalar_subquery()
            )
            .with_for_update()
        )
    ).scalar_one_or_none()


async def _give_up_pending_recharges(session: AsyncSession, key: str) -> None:
    _ = await session.execute(
        update(TopUpRow)
        .where(TopUpRow.account_key == key, TopUpRow.automatic, TopUpRow.status == "pending")
        .values(status="failed")
    )
