import asyncio
from collections.abc import Callable
import logging
import time
from typing import ClassVar
import uuid
from weakref import WeakValueDictionary

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.credits.accounts import AccountKeys
from referrals_mcp.contexts.credits.accounts import NewClient
from referrals_mcp.contexts.credits.settings import CreditPack
from referrals_mcp.contexts.credits.settings import CreditSettings
from referrals_mcp.persistence import CreditAccount
from referrals_mcp.persistence import CreditStore
from referrals_mcp.persistence import Recharge
from referrals_mcp.persistence import TopUp
from referrals_mcp.upstream import CheckoutSession
from referrals_mcp.upstream import PaymentIntent
from referrals_mcp.upstream import Stripe
from referrals_mcp.upstream import StripeError
from referrals_mcp.upstream import StripeEvent
from referrals_mcp.upstream import StripeRefusedError

_LOGGER = logging.getLogger(__name__)
_SETTLE_INTERVAL_SECONDS = 60


class Credits:
    """Each OAuth client's prepaid credits: a call spends them, a payment through Stripe adds
    more, and a saved card adds them by itself once they run low.

    PROVISIONAL: an account is a client id and its secret, with no user behind it, to see how
    credits feel. Later a person may register, with a login and billing details, and own several
    clients. `AccountKeys` and the credits page's sign-in are then what to replace: accounts are
    only ever named by an opaque key, so the rest stays.

    Nothing here is logged but that something failed: never a client id, an account key, one of
    Stripe's ids, an amount or a balance.
    """

    def __init__(
        self,
        *,
        store: CreditStore,
        stripe: Stripe,
        keys: AccountKeys,
        settings: CreditSettings,
        page_url: str,
        longest_call_seconds: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store: CreditStore = store
        self._stripe: Stripe = stripe
        self._keys: AccountKeys = keys
        self._settings: CreditSettings = settings
        self._page_url: str = page_url
        self._clock: Callable[[], float] = clock
        self._longest_call_seconds: float = longest_call_seconds
        # The charges to close and whether to give each back, until the database has done it.
        self._ended: dict[str, bool] = {}
        # A background task's charge and end are told by different calls, in either order.
        self._task_charges: dict[str, str] = {}
        self._task_ends: dict[str, bool] = {}
        self._recharges: set[asyncio.Task[None]] = set()
        # Stripe refuses a charge while the same one is under way, so an account's take turns,
        # and removing its card waits for one under way.
        self._charging: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def cost(self, tool: str) -> int:
        return self._settings.tool_costs.get(tool, 0)

    async def spend(self, client_id: str, cost: int) -> str:
        """Takes the `cost` of a call before it runs, and returns the id of the charge, to `end`
        when the call does. Tops up from the saved card first when too few credits are left, and
        in the background when the call leaves few.
        """
        key = self._keys.account_key(client_id)
        await self._open(key)
        charge = uuid.uuid4().hex
        account = await self._store.spend(key, cost, charge_id=charge, now=self._clock())
        if account is None:
            await self._recharge(key, needed=cost)
            account = await self._store.spend(key, cost, charge_id=charge, now=self._clock())
        if account is None:
            raise NotEnoughCreditsError(
                cost=cost, left=(await self._account(key)).balance, page_url=self._page_url
            )
        if account.recharge_below is not None and account.balance < account.recharge_below:
            task = asyncio.create_task(self._recharge(key, needed=0))
            self._recharges.add(task)
            task.add_done_callback(self._recharges.discard)
        return charge

    async def end(self, charge: str, *, give_back: bool) -> None:
        """Closes the charge of a call that ended, giving its cost back when it failed. When the
        database cannot do it now, `settle` does later, so this never fails the call.
        """
        self.end_later(charge, give_back=give_back)
        await self._close(charge)

    def end_later(self, charge: str, *, give_back: bool) -> None:
        """Leaves it to `settle`, for a call that cannot wait as it is being cancelled."""
        self._ended[charge] = give_back

    async def start_task(self, task_id: str, charge: str) -> None:
        """Leaves the charge of a call that became a background task to the task's end."""
        if task_id in self._task_ends:
            await self.end(charge, give_back=self._task_ends.pop(task_id))
        else:
            self._task_charges[task_id] = charge

    async def end_task(self, task_id: str, *, give_back: bool) -> None:
        if task_id in self._task_charges:
            await self.end(self._task_charges.pop(task_id), give_back=give_back)
        else:
            self._task_ends[task_id] = give_back

    async def settle(self) -> None:
        """Closes the charges the database could not close before, and gives back those of calls
        whose end no server recorded, as when it stopped: older than any call takes. A background
        task that started over can take longer, so its charge stays open while it runs here.
        """
        for charge in list(self._ended):
            await self._close(charge)
        for charge in await self._store.charges_opened_before(
            self._clock() - self._longest_call_seconds
        ):
            if charge not in self._ended and charge not in self._task_charges.values():
                await self.end(charge, give_back=True)

    async def settle_periodically(self) -> None:
        while True:
            await asyncio.sleep(_SETTLE_INTERVAL_SECONDS)
            try:
                await self.settle()
            except Exception:
                _LOGGER.warning("Could not settle the open charges", exc_info=True)

    async def _close(self, charge: str) -> None:
        give_back = self._ended.get(charge)
        if give_back is None:
            return
        try:
            await self._store.close_charge(charge, give_back=give_back)
        except Exception:
            _LOGGER.warning("Could not close a charge, trying again later", exc_info=True)
        else:
            _ = self._ended.pop(charge, None)

    async def left(self, client_id: str) -> CreditsLeft:
        key = self._keys.account_key(client_id)
        await self._open(key)
        account = await self._account(key)
        return CreditsLeft(
            left=account.balance,
            low=account.balance < (account.recharge_below or self._settings.recharge_below),
            top_up_url=self._page_url,
        )

    async def finish(self) -> None:
        """Waits for the automatic top-ups under way, before Stripe's client closes, and closes
        the charges still to close.
        """
        _ = await asyncio.gather(*self._recharges, return_exceptions=True)
        for charge in list(self._ended):
            await self._close(charge)

    # The credits page

    async def sign_up(self) -> NewClient:
        client = self._keys.new_client()
        await self._store.open_account(
            self._keys.account_key(client.client_id),
            balance=self._settings.sign_up_credits,
            self_registered=True,
        )
        return client

    async def self_registered_secret(self, client_id: str) -> str | None:
        """The secret of a client that signed itself up, or None for any other id."""
        account = await self._store.account(self._keys.account_key(client_id))
        if account is None or not account.self_registered:
            return None
        return self._keys.client_secret(client_id)

    async def open(self, client_id: str) -> str:
        """The key of the account of a client that proved its secret."""
        key = self._keys.account_key(client_id)
        await self._open(key)
        return key

    async def status(self, account_key: str) -> CreditStatus | None:
        account = await self._store.account(account_key)
        if account is None:
            return None
        recharge = None
        if (
            account.stripe_payment_method is not None
            and account.recharge_credits is not None
            and account.recharge_amount is not None
            and account.recharge_below is not None
        ):
            recharge = AutomaticTopUp(
                pack=CreditPack(credits=account.recharge_credits, amount=account.recharge_amount),
                below=account.recharge_below,
                refused=account.recharge_refused,
            )
        return CreditStatus(balance=account.balance, recharge=recharge)

    async def start_top_up(
        self, account_key: str, pack: CreditPack, *, recharge_below: int | None
    ) -> str:
        """Begins the purchase of `pack` and returns the page of Stripe's to pay on. With
        `recharge_below` Stripe keeps the card, and the same pack is bought again whenever the
        balance falls under it.
        """
        top_up = await self._store.begin_top_up(
            account_key,
            bought=pack.credits,
            amount=pack.amount,
            currency=self._settings.currency,
            recharge_below=recharge_below,
            now=self._clock(),
        )
        try:
            session = await self._stripe.open_checkout(
                top_up_id=top_up.id,
                product=f"{pack.credits:,} credits",
                amount=pack.amount,
                currency=top_up.currency,
                save_card=recharge_below is not None,
                return_url=f"{self._page_url}/return?top_up={top_up.id}",
                cancel_url=self._page_url,
            )
        except StripeError as error:
            await self._store.fail_top_up(top_up.id)
            raise _unavailable(error) from None
        if session.url is None:
            raise TopUpUnavailableError
        await self._store.set_checkout_session(top_up.id, session.id)
        return session.url

    async def confirm(self, account_key: str, top_up_id: str) -> bool:
        """Whether the account's purchase is paid, asking Stripe when its webhook has not said
        so yet.
        """
        top_up = await self._store.top_up(top_up_id)
        if top_up is None or top_up.account_key != account_key:
            return False
        if top_up.status == "paid":
            return True
        if top_up.checkout_session is None:
            return False
        try:
            session = await self._stripe.checkout(top_up.checkout_session)
        except StripeError as error:
            raise _unavailable(error) from None
        return isinstance(session.payment_intent, PaymentIntent) and await self._settle(
            top_up, session.payment_intent
        )

    async def forget_card(self, account_key: str) -> None:
        """Turns automatic top-ups off and has Stripe delete the customer with the card. They
        are off even when Stripe cannot be reached; its ids then stay, to try again.
        """
        async with self._turn(account_key):
            customer = (await self._account(account_key)).stripe_customer
            if customer is None:
                return
            await self._store.stop_recharges(account_key, customer)
            try:
                await self._stripe.delete_customer(customer)
            except StripeError as error:
                raise _unavailable(error) from None
            await self._store.forget_card(account_key, customer)

    async def take_event(self, event: StripeEvent) -> None:
        """Acts on what Stripe reports: a payment that went through, whatever began it, a
        refused automatic one, and a payment page nobody used. A refused card on the payment
        page is not the end of its purchase: the client may try another there.
        """
        try:
            if event.type in {"payment_intent.succeeded", "payment_intent.payment_failed"}:
                intent = PaymentIntent.model_validate(event.data.object)
                top_up_id = intent.top_up_id
                top_up = None if top_up_id is None else await self._store.top_up(top_up_id)
                if top_up is None:
                    return
                if event.type == "payment_intent.succeeded":
                    _ = await self._settle(top_up, intent)
                elif top_up.automatic:
                    await self._store.fail_top_up(top_up.id)
            elif event.type == "checkout.session.expired":
                session = CheckoutSession.model_validate(event.data.object)
                if session.top_up_id is not None:
                    await self._store.fail_top_up(session.top_up_id)
        except ValidationError:
            # `from None`: pydantic's message quotes the event.
            raise StripeEventError from None

    async def _settle(self, top_up: TopUp, intent: PaymentIntent) -> bool:
        """Adds the credits of `top_up` once `intent` paid it in full, and returns whether it is
        paid.
        """
        if intent.status != "succeeded":
            return False
        if (
            intent.top_up_id != top_up.id
            or intent.amount != top_up.amount
            or intent.currency != top_up.currency
            or not self._stripe.is_of_this_mode(livemode=intent.livemode)
        ):
            _LOGGER.error("A payment does not match its top-up")
            return False
        completed = await self._store.complete_top_up(
            top_up.id, customer=intent.customer, payment_method=intent.payment_method
        )
        if completed is not None and completed.replaced_customer is not None:
            # Nothing here points to the card the new one replaced, so Stripe must not keep it.
            try:
                await self._stripe.delete_customer(completed.replaced_customer)
            except StripeError as error:
                _LOGGER.warning(
                    "Stripe did not delete a replaced card", extra={"status": error.status_code}
                )
        return True

    async def _recharge(self, key: str, *, needed: int) -> None:
        """Charges the saved card when an automatic top-up is due. A card that is refused stops
        them; when Stripe cannot be reached, a later call asks about the same top-up again.
        """
        try:
            async with self._turn(key):
                recharge = await self._store.begin_recharge(
                    key,
                    needed=needed,
                    currency=self._settings.currency,
                    max_per_day=self._settings.max_recharges_per_day,
                    now=self._clock(),
                )
                if recharge is not None:
                    await self._charge(recharge)
        except Exception:
            # The call that set it off goes on with the credits it has.
            _LOGGER.exception("An automatic top-up failed unexpectedly")

    def _turn(self, key: str) -> asyncio.Lock:
        return self._charging.setdefault(key, asyncio.Lock())

    async def _charge(self, recharge: Recharge) -> None:
        top_up = recharge.top_up
        try:
            intent = await self._stripe.charge_saved_card(
                top_up_id=top_up.id,
                amount=top_up.amount,
                currency=top_up.currency,
                customer=recharge.customer,
                payment_method=recharge.payment_method,
            )
        except StripeRefusedError:
            _LOGGER.info("An automatic top-up was refused")
            await self._store.fail_top_up(top_up.id)
        except StripeError as error:
            _LOGGER.warning(
                "Stripe did not answer an automatic top-up", extra={"status": error.status_code}
            )
        else:
            # One still processing is settled by the webhook.
            if not await self._settle(top_up, intent) and intent.status != "processing":
                await self._store.fail_top_up(top_up.id)

    async def _open(self, key: str) -> None:
        """A client registered by hand gets its account the first time it is seen."""
        if await self._store.account(key) is None:
            await self._store.open_account(
                key, balance=self._settings.starting_credits, self_registered=False
            )

    async def _account(self, key: str) -> CreditAccount:
        account = await self._store.account(key)
        assert account is not None, "the account was opened before"
        return account


def _unavailable(error: StripeError) -> TopUpUnavailableError:
    _LOGGER.warning("Stripe did not take a request", extra={"status": error.status_code})
    return TopUpUnavailableError()


class CreditsLeft(BaseModel):
    """What the research cost and what is left. Tell the user both when you give the result."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    used: int | None = Field(
        default=None, description="Credits the research used; null when this is about no research."
    )
    left: int = Field(description="Credits left now.")
    low: bool = Field(description="True when few are left: suggest topping up at top_up_url.")
    top_up_url: str = Field(
        description="Where the user buys credits, signing in with the client ID and secret."
    )


class AutomaticTopUp(BaseModel):
    pack: CreditPack
    below: int
    refused: bool


class CreditStatus(BaseModel):
    """What the credits page shows of an account."""

    balance: int
    recharge: AutomaticTopUp | None


class NotEnoughCreditsError(Exception):
    def __init__(self, *, cost: int, left: int, page_url: str) -> None:
        super().__init__(
            f"Not enough credits: this call costs {cost:,} and {left:,} are left, so it did not "
            f"run.\n\nFix: top up at {page_url}, signing in there with the client ID and client "
            "secret of this connection, then call the tool again.\n\nTell the user the fix, then "
            f"end your answer with this line:\nOut of credits: {left:,} left. Top up: {page_url}"
        )


class TopUpUnavailableError(Exception):
    """Stripe could not be asked to do it now."""


class StripeEventError(Exception):
    """An event Stripe signed is not in the shape its type has."""
