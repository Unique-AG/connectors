"""Credits end to end: a client signs up, pays, calls the tools and is topped up, over HTTP
against the fake Stripe of `scripts/fake_stripe.py`.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
import io
import re
import time
from typing import cast
from unittest.mock import AsyncMock

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports import StreamableHttpTransport
import httpx2
from mcp_configs import ServerSettings
from mcp_types import TextContent
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from pydantic import ValidationError
import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from referrals_mcp.contexts import AccountKeys
from referrals_mcp.contexts import Credits
from referrals_mcp.contexts import CreditSettings
from referrals_mcp.contexts import CreditsLeft
from referrals_mcp.mcp import CreditServing
from referrals_mcp.mcp import http_app
from referrals_mcp.persistence import CreditStore
from referrals_mcp.persistence import Persistence
from referrals_mcp.upstream import open_stripe
from referrals_mcp.upstream import StripeEvent
from referrals_mcp.upstream import StripeMode
from referrals_mcp.upstream import StripeSettings
from referrals_mcp.upstream import UpstreamSettings
from scripts.fake_stripe import FakeStripe
from tests.calls import error_text
from tests.calls import status
from tests.network_data import NAMED
from tests.offline_server import BASE_URL
from tests.offline_server import build_server
from tests.offline_server import fake_persistence
from tests.offline_server import FakeSpace
from tests.offline_server import without_env_file
from tests.test_auth import authorize
from tests.test_auth import client_auth_settings
from tests.test_auth import CLIENT_ID
from tests.test_auth import CLIENT_SECRET
from tests.test_auth import code_from
from tests.test_auth import code_grant
from tests.test_auth import OTHER_ID
from tests.test_auth import OTHER_SECRET
from tests.test_auth import token
from tests.test_sign_in_isolation import calling_as

STRIPE_URL = "http://127.0.0.1:12111"
GOOD = "4242 4242 4242 4242"
DECLINED = "4000 0000 0000 0002"
DECLINED_LATER = "4000 0000 0000 0341"
ASKS_LATER = "4000 0025 0000 3155"

type HttpClient = Client[StreamableHttpTransport]


def credit_settings(**values: object) -> CreditSettings:
    return without_env_file(
        CreditSettings,
        **{
            "enabled": True,
            "account_key": SecretStr("a" * 40),
            "starting_credits": 250,
            "sign_up_credits": 0,
            **values,
        },
    )


def stripe_settings(**values: object) -> StripeSettings:
    return without_env_file(
        StripeSettings,
        **{
            "secret_key": SecretStr("sk_test_fake"),
            "webhook_secret": SecretStr("whsec_fake"),
            "api_url": STRIPE_URL,
            **values,
        },
    )


class Shop:
    """The running MCP with its fake Stripe, and a browser on the credits page."""

    def __init__(self, http: TestClient, stripe: FakeStripe, persistence: Persistence) -> None:
        self.http: TestClient = http
        self.stripe: FakeStripe = stripe
        self.persistence: Persistence = persistence
        self._checkout: TestClient = TestClient(
            stripe.app(), base_url=STRIPE_URL, follow_redirects=False
        )

    def post(self, path: str, **form: str) -> httpx2.Response:
        return self.http.post(f"/credits/{path}", data=form, headers={"Origin": BASE_URL})

    def sign_in(self, client_id: str = CLIENT_ID, secret: str = CLIENT_SECRET) -> httpx2.Response:
        return self.post("sign-in", client_id=client_id, client_secret=secret)

    def sign_up(self) -> tuple[str, str]:
        page = self.post("sign-up").text
        shown = re.findall(r'id="client-(?:id|secret)">([^<]+)<', page)
        return shown[0], shown[1]

    @property
    def balance(self) -> int:
        shown = re.search(r'id="balance">([\d,]+)<', self.http.get("/credits").text)
        assert shown is not None
        return int(shown[1].replace(",", ""))

    @property
    def recharge(self) -> str | None:
        """What the page says of automatic top-ups: On or Stopped."""
        shown = re.search(r'id="recharge">(\w+)\.', self.http.get("/credits").text)
        return None if shown is None else shown[1]

    def pay(self, checkout: httpx2.Response, card: str = GOOD) -> httpx2.Response:
        """Pays on Stripe's page and follows the browser back to the credits page."""
        assert checkout.status_code == 303
        paid = self._checkout.post(checkout.headers["location"], data={"card": card})
        return self.http.get(paid.headers["location"]) if paid.status_code == 303 else paid

    def buy(self, pack: int = 1000, card: str = GOOD, **recharge: str) -> httpx2.Response:
        return self.pay(self.post("top-up", pack=str(pack), **recharge), card)

    def tell(self, body: bytes, signature: str | None = None) -> int:
        """Calls the webhook, signed as Stripe signs unless given a signature."""
        signature = self.stripe.sign(body) if signature is None else signature
        return self.http.post(
            "/stripe/webhook", content=body, headers={"Stripe-Signature": signature}
        ).status_code

    def tokens(self, client_id: str = CLIENT_ID, secret: str = CLIENT_SECRET) -> str:
        grant = {
            **code_grant(self.http),
            "code": code_from(authorize(self.http, client_id=client_id)),
        }
        return str(token(self.http, grant, client_id=client_id, secret=secret)["access_token"])


@pytest.fixture
def settings() -> CreditSettings:
    return credit_settings()


@pytest.fixture
def persistence() -> Persistence:
    return fake_persistence()


@pytest.fixture
def shop(
    upstream_settings: UpstreamSettings,
    *,
    space: FakeSpace,
    server_settings: ServerSettings,
    settings: CreditSettings,
    persistence: Persistence,
) -> Iterator[Shop]:
    served: list[TestClient] = []

    async def to_mcp(request: httpx2.Request) -> httpx2.Response:
        transport = httpx2.ASGITransport(app=served[0].app)
        response = await transport.handle_async_request(request)
        return httpx2.Response(response.status_code, content=await response.aread())

    stripe = FakeStripe(
        base_url=STRIPE_URL,
        secret_key="sk_test_fake",
        webhook_secret="whsec_fake",
        webhook_url=f"{BASE_URL}/stripe/webhook",
        webhook_transport=httpx2.MockTransport(to_mcp),
    )
    server: FastMCP = build_server(
        upstream_settings,
        space.transport(),
        auth=client_auth_settings(),
        persistence=persistence,
        charging=CreditServing(
            settings=settings,
            stripe=stripe_settings(),
            base_url=BASE_URL,
            stripe_transport=httpx2.ASGITransport(app=stripe.app()),
        ),
    )
    with TestClient(
        http_app(server, server_settings), base_url=BASE_URL, follow_redirects=False
    ) as http:
        served.append(http)
        yield Shop(http, stripe, persistence)


@pytest.fixture
async def client(shop: Shop) -> AsyncIterator[HttpClient]:
    """The first hand-registered client, which polls with job ids, signed in to the page too."""
    _ = shop.sign_in()
    async with calling_as(shop.http, shop.tokens(), polling=True) as connected:
        yield connected


async def research(client: HttpClient) -> CallToolResult:
    return await client.call_tool("research_network", NAMED, raise_on_error=False)


def last_line(result: CallToolResult) -> str:
    content = result.content[-1]
    assert isinstance(content, TextContent)
    return content.text


async def until(happened: Callable[[], bool]) -> None:
    """Waits for an automatic top-up, which runs beside the call that set it off."""
    for _ in range(200):
        if happened():
            return
        await asyncio.sleep(0.01)
    pytest.fail("it did not happen")


class TestSpending:
    async def test_a_call_costs_its_tool_s_credits_and_says_how_many_are_left(
        self, client: HttpClient, shop: Shop
    ) -> None:
        result = await research(client)

        assert status(result).credits == CreditsLeft(
            used=100, left=150, low=True, top_up_url=f"{BASE_URL}/credits"
        )
        assert last_line(result) == (
            f"This call used 100 credits. 150 credits left. Top up at {BASE_URL}/credits"
        )
        assert shop.balance == 150

    async def test_a_tool_without_a_cost_is_free_and_says_what_is_left_in_its_result(
        self, client: HttpClient, shop: Shop
    ) -> None:
        job = status(await research(client))

        again = await client.call_tool("get_job", {"job_id": job.job_id})
        asked = await client.call_tool("get_credits", {})
        shown = await client.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": NAMED, "job_id": job.job_id},
        )

        assert job.network is not None
        shown_map = await client.call_tool("show_network", {"network_id": job.network.network_id})
        assert shop.balance == 150
        left = job.credits
        assert left is not None
        assert status(again).credits == left
        # What is about no research says only what is left.
        only_left = left.model_copy(update={"used": None})
        assert CreditsLeft.model_validate(asked.structured_content) == only_left
        for result, credits_shown in ((shown, left), (shown_map, only_left)):
            assert result.structured_content is not None
            assert result.structured_content["credits"] == credits_shown.model_dump()

    async def test_refuses_a_call_the_credits_do_not_cover_before_it_runs(
        self, client: HttpClient, *, shop: Shop, space: FakeSpace
    ) -> None:
        paid = [await research(client) for _ in range(2)]
        asked = len(space.requests)

        refused = await research(client)

        assert [result.is_error for result in paid] == [False, False]
        assert error_text(refused) == (
            "Not enough credits: this call costs 100 and 50 are left, so it did not run.\n\n"
            f"Fix: top up at {BASE_URL}/credits, signing in there with the client ID and client "
            "secret of this connection, then call the tool again.\n\nTell the user the fix, then "
            "end your answer with this line:\n"
            f"Out of credits: 50 left. Top up: {BASE_URL}/credits"
        )
        assert len(space.requests) == asked
        assert shop.balance == 50
        # What was paid for is still there to collect.
        kept = await client.call_tool("get_job", {"job_id": status(paid[0]).job_id})
        assert status(kept).status == "done"

    async def test_calls_at_once_never_spend_more_than_there_is(
        self, client: HttpClient, shop: Shop
    ) -> None:
        results = await asyncio.gather(*(research(client) for _ in range(6)))

        assert sum(not result.is_error for result in results) == 2
        assert shop.balance == 50

    async def test_gives_back_what_a_failed_call_cost(
        self, client: HttpClient, *, shop: Shop, space: FakeSpace
    ) -> None:
        space.message_errors = [400]

        failed = await research(client)
        invalid = await client.call_tool("research_network", {}, raise_on_error=False)

        assert failed.is_error
        assert invalid.is_error
        assert shop.balance == 250

    @pytest.mark.parametrize(("fails", "left"), [(False, 150), (True, 250)])
    async def test_charges_a_background_task_once_and_gives_it_back_when_it_fails(
        self, shop: Shop, *, space: FakeSpace, fails: bool, left: int
    ) -> None:
        space.message_errors = [400] if fails else []
        _ = shop.sign_in()

        async with calling_as(shop.http, shop.tokens()) as client:
            result = await research(client)

        assert result.is_error is fails
        assert shop.balance == left
        if not fails:
            credits_left = status(result).credits
            assert credits_left is not None
            assert credits_left.left == left

    async def test_a_result_outlives_a_balance_that_cannot_be_read(
        self, client: HttpClient, *, shop: Shop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with monkeypatch.context() as broken:
            broken.setattr(Credits, "left", AsyncMock(side_effect=OSError))
            result = await research(client)
            again = await client.call_tool("get_job", {"job_id": status(result).job_id})

        assert status(result).status == status(again).status == "done"
        assert status(result).credits is None
        assert shop.balance == 150

    async def test_the_progress_says_what_its_own_research_used(self, client: HttpClient) -> None:
        network = status(await research(client)).network
        assert network is not None
        lead = await client.call_tool(
            "research_lead", {"network_id": network.network_id, "lead": network.leads[0].id}
        )

        shown = await client.call_tool(
            "show_progress",
            {"tool": "research_network", "arguments": NAMED, "job_id": status(lead).job_id},
        )

        assert shown.structured_content is not None
        assert shown.structured_content["credits"]["used"] == 25

    async def test_each_client_has_credits_of_its_own(self, client: HttpClient, shop: Shop) -> None:
        _ = await research(client)

        _ = shop.sign_in(OTHER_ID, OTHER_SECRET)

        assert shop.balance == 250

    @pytest.mark.parametrize(
        "settings", [credit_settings(tool_costs={"get_lead_details": 3, "search_web": 0})]
    )
    async def test_every_tool_can_be_given_a_cost(self, client: HttpClient, shop: Shop) -> None:
        job = status(await research(client))
        assert job.network is not None

        details = await client.call_tool(
            "get_lead_details",
            {
                "network_id": job.network.network_id,
                "lead_id": job.network.leads[0].id,
            },
        )

        assert last_line(details).startswith("This call used 3 credits. 247 credits left.")
        assert shop.balance == 247

    @pytest.mark.parametrize(("search_status", "left"), [(200, 245), (422, 250)])
    async def test_a_web_search_costs_credits_unless_it_fails(
        self, client: HttpClient, *, shop: Shop, space: FakeSpace, search_status: int, left: int
    ) -> None:
        space.search = {
            "object": "web-search.search",
            "engine": "google",
            "query": "",
            "results": [],
        }
        space.search_status = search_status

        _ = await client.call_tool("search_web", {"query": "Example"}, raise_on_error=False)

        assert shop.balance == left

    async def test_a_web_search_says_what_it_used(
        self, client: HttpClient, space: FakeSpace
    ) -> None:
        space.search = {
            "object": "web-search.search",
            "engine": "google",
            "query": "",
            "results": [],
        }

        result = await client.call_tool("search_web", {"query": "Example"})

        assert last_line(result).startswith("This call used 5 credits. 245 credits left.")

    async def test_a_web_search_says_what_it_used_even_when_the_balance_cannot_be_read(
        self, client: HttpClient, *, space: FakeSpace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        space.search = {
            "object": "web-search.search",
            "engine": "google",
            "query": "",
            "results": [],
        }

        with monkeypatch.context() as broken:
            broken.setattr(Credits, "left", AsyncMock(side_effect=OSError))
            result = await client.call_tool("search_web", {"query": "Example"})

        assert last_line(result) == "This call used 5 credits."

    @pytest.mark.parametrize("settings", [credit_settings(tool_costs={"search_web": 1000})])
    async def test_refuses_a_web_search_the_credits_do_not_cover_before_it_runs(
        self, client: HttpClient, *, shop: Shop, space: FakeSpace
    ) -> None:
        refused = await client.call_tool("search_web", {"query": "Example"}, raise_on_error=False)

        assert "this call costs 1000 and 250 are left" in error_text(refused).replace(",", "")
        assert space.requests == []
        assert shop.balance == 250

    @pytest.mark.parametrize(("offered", "cost"), [(True, 5), (True, 0), (False, 5)])
    def test_the_instructions_mention_a_web_search_s_credits_only_when_it_uses_some(
        self, upstream_settings: UpstreamSettings, *, offered: bool, cost: int
    ) -> None:
        server = build_server(
            upstream_settings,
            FakeSpace().transport(),
            auth=client_auth_settings(),
            charging=CreditServing(
                settings=credit_settings(tool_costs={"search_web": cost}),
                stripe=stripe_settings(),
                base_url=BASE_URL,
            ),
            web_search=offered,
        )

        assert "Each research uses prepaid credits" in (server.instructions or "")
        mentioned = "Each web search uses credits too" in (server.instructions or "")
        assert mentioned is (offered and cost > 0)

    @pytest.mark.parametrize("offered", [True, False])
    def test_the_page_prices_a_web_search_only_when_it_is_offered(
        self, upstream_settings: UpstreamSettings, server_settings: ServerSettings, *, offered: bool
    ) -> None:
        server = build_server(
            upstream_settings,
            FakeSpace().transport(),
            auth=client_auth_settings(),
            charging=CreditServing(
                settings=credit_settings(), stripe=stripe_settings(), base_url=BASE_URL
            ),
            web_search=offered,
        )

        with TestClient(http_app(server, server_settings), base_url=BASE_URL) as http:
            _ = http.post(
                "/credits/sign-in",
                data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
                headers={"Origin": BASE_URL},
            )
            page = http.get("/credits").text

        assert "Research network" in page
        assert ("Search web" in page) is offered


class TestWhenAChargeCannotBeClosed:
    @pytest.fixture
    async def account(self, persistence: Persistence) -> AsyncIterator[Credits]:
        """The credits as another server sees them, two hours on."""
        async with open_stripe(stripe_settings()) as stripe:
            yield Credits(
                store=persistence.credit_store,
                stripe=stripe,
                keys=AccountKeys("a" * 40),
                settings=credit_settings(),
                page_url=f"{BASE_URL}/credits",
                longest_call_seconds=3605,
                clock=lambda: time.time() + 7200,
            )

    @pytest.fixture
    def closing_fails(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
        with monkeypatch.context() as broken:
            broken.setattr(CreditStore, "close_charge", AsyncMock(side_effect=OSError))
            yield

    @pytest.mark.usefixtures("closing_fails")
    async def test_a_failed_call_still_gives_its_own_error(
        self, client: HttpClient, *, shop: Shop, space: FakeSpace
    ) -> None:
        space.message_errors = [400]

        failed = await research(client)

        assert "OSError" not in error_text(failed)
        assert failed.is_error
        assert shop.balance == 150

    @pytest.mark.usefixtures("closing_fails")
    async def test_a_result_is_given_all_the_same(self, client: HttpClient) -> None:
        assert status(await research(client)).status == "done"

    @pytest.mark.parametrize(("give_back", "left"), [(True, 250), (False, 240)])
    async def test_closes_it_as_the_call_ended_once_the_database_is_back(
        self, account: Credits, *, monkeypatch: pytest.MonkeyPatch, give_back: bool, left: int
    ) -> None:
        charge = await account.spend(CLIENT_ID, 10)
        with monkeypatch.context() as broken:
            broken.setattr(CreditStore, "close_charge", AsyncMock(side_effect=OSError))
            await account.end(charge, give_back=give_back)
            await account.settle()
        assert (await account.left(CLIENT_ID)).left == 240

        await account.settle()
        await account.settle()

        assert (await account.left(CLIENT_ID)).left == left

    async def test_another_server_gives_back_what_a_stopped_one_left_open(
        self,
        client: HttpClient,
        *,
        shop: Shop,
        space: FakeSpace,
        account: Credits,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        space.message_errors = [400]
        with monkeypatch.context() as broken:
            broken.setattr(CreditStore, "close_charge", AsyncMock(side_effect=OSError))
            _ = await research(client)
        assert shop.balance == 150

        await account.settle()
        await account.settle()

        assert shop.balance == 250

    async def test_a_charge_closed_or_still_running_is_left_alone(
        self, client: HttpClient, *, shop: Shop, account: Credits
    ) -> None:
        _ = await research(client)
        _ = await account.spend(CLIENT_ID, 10)

        await account.settle()

        assert shop.balance == 140

    @pytest.mark.parametrize("ends_first", [True, False])
    @pytest.mark.parametrize(("failed", "left"), [(True, 250), (False, 240)])
    async def test_a_task_closes_its_charge_whichever_is_told_first(
        self, account: Credits, *, ends_first: bool, failed: bool, left: int
    ) -> None:
        charge = await account.spend(CLIENT_ID, 10)
        if ends_first:
            await account.end_task("task", give_back=failed)
            await account.start_task("task", charge)
        else:
            await account.start_task("task", charge)
            await account.end_task("task", give_back=failed)

        assert (await account.left(CLIENT_ID)).left == left

    @pytest.mark.parametrize(("failed", "left"), [(True, 250), (False, 240)])
    async def test_a_task_keeps_its_charge_however_long_it_runs(
        self, account: Credits, *, monkeypatch: pytest.MonkeyPatch, failed: bool, left: int
    ) -> None:
        await account.start_task("task", await account.spend(CLIENT_ID, 10))
        monkeypatch.setattr(account, "_clock", lambda: time.time() + 86_400)

        await account.settle()
        assert (await account.left(CLIENT_ID)).left == 240

        await account.end_task("task", give_back=failed)
        assert (await account.left(CLIENT_ID)).left == left

    @pytest.mark.parametrize("fails", [True, False])
    async def test_no_background_task_leaves_a_charge_open(
        self, shop: Shop, *, space: FakeSpace, fails: bool
    ) -> None:
        space.message_errors = [400] if fails else []

        async with calling_as(shop.http, shop.tokens()) as client:
            _ = await research(client)

        assert await shop.persistence.credit_store.charges_opened_before(time.time() + 1) == []


class TestSigningUp:
    @pytest.mark.parametrize(
        "settings",
        [without_env_file(CreditSettings, enabled=True, account_key=SecretStr("a" * 40))],
    )
    async def test_by_default_a_new_client_researches_without_paying(self, shop: Shop) -> None:
        assert "start with 1,000,000 credits" in shop.http.get("/credits").text
        client_id, secret = shop.sign_up()
        assert shop.balance == 1_000_000

        async with calling_as(shop.http, shop.tokens(client_id, secret), polling=True) as client:
            result = await research(client)

        assert not result.is_error
        assert shop.balance == 999_900
        assert not shop.stripe.requests

    def test_says_to_buy_credits_when_a_new_client_starts_with_none(self, shop: Shop) -> None:
        assert "then buy credits" in shop.http.get("/credits").text

    async def test_a_new_client_connects_with_the_id_and_secret_it_was_shown(
        self, shop: Shop
    ) -> None:
        client_id, secret = shop.sign_up()
        assert shop.balance == 0
        _ = shop.buy()

        async with calling_as(shop.http, shop.tokens(client_id, secret), polling=True) as client:
            result = await research(client)

        assert not result.is_error
        assert shop.balance == 900

    def test_signs_in_again_with_the_same_id_and_secret(self, shop: Shop) -> None:
        client_id, secret = shop.sign_up()
        _ = shop.buy()
        _ = shop.post("sign-out")
        assert "Client secret" in shop.http.get("/credits").text

        _ = shop.sign_in(client_id, secret)

        assert shop.balance == 1000

    def test_refuses_a_wrong_secret_and_an_unknown_id_alike(self, shop: Shop) -> None:
        client_id, _ = shop.sign_up()
        _ = shop.post("sign-out")

        refusals = [
            shop.sign_in(client_id, "wrong"),
            shop.sign_in("ref-unknown", "wrong"),
            shop.sign_in(CLIENT_ID, ""),
            shop.sign_in("", ""),
            shop.sign_in(CLIENT_ID, OTHER_SECRET),
        ]

        assert {refused.status_code for refused in refusals} == {401}
        assert len({refused.text for refused in refusals}) == 1
        grant = {
            **code_grant(shop.http),
            "code": code_from(authorize(shop.http, client_id=client_id)),
        }
        assert token(shop.http, grant, client_id=client_id, secret="wrong")["status"] == 401

    @pytest.mark.parametrize("settings", [credit_settings(self_registration=False)])
    def test_signs_nobody_up_when_that_is_turned_off(self, shop: Shop) -> None:
        assert shop.post("sign-up").status_code == 403
        assert "New here?" not in shop.http.get("/credits").text


class TestToppingUp:
    @pytest.mark.parametrize("webhooks", [True, False])
    def test_a_payment_adds_its_credits_once_whoever_reports_it(
        self, shop: Shop, *, webhooks: bool
    ) -> None:
        shop.stripe.webhooks = webhooks
        _ = shop.sign_in()

        page = shop.buy(5000)

        assert "Payment received" in page.text
        assert shop.balance == 5250
        (top_up_id,) = shop.stripe.charges
        event = shop.stripe.event("payment_intent.succeeded", shop.stripe.intent_of(top_up_id))
        assert [shop.tell(event), shop.tell(event)] == [204, 204]
        _ = shop.http.get(f"/credits/return?top_up={top_up_id}")
        assert shop.balance == 5250

    def test_a_declined_card_adds_nothing_and_another_may_still_pay(self, shop: Shop) -> None:
        _ = shop.sign_in()
        checkout = shop.post("top-up", pack="1000")

        declined = shop.pay(checkout, DECLINED)
        before = shop.balance
        _ = shop.pay(checkout)

        assert "Your card was declined." in declined.text
        assert (before, shop.balance) == (250, 1250)

    def test_an_unpaid_purchase_adds_nothing(self, shop: Shop) -> None:
        _ = shop.sign_in()
        _ = shop.post("top-up", pack="1000")
        form = shop.stripe.requests[-1][1]

        page = shop.http.get(httpx2.URL(form["success_url"]).raw_path.decode())

        assert "not confirmed yet" in page.text
        assert shop.balance == 250

    def test_another_client_cannot_claim_a_payment(self, shop: Shop) -> None:
        shop.stripe.webhooks = False
        _ = shop.sign_in()
        checkout = shop.post("top-up", pack="1000")
        form = shop.stripe.requests[-1][1]
        paid = TestClient(shop.stripe.app(), base_url=STRIPE_URL, follow_redirects=False).post(
            checkout.headers["location"], data={"card": GOOD}
        )
        assert paid.status_code == 303

        _ = shop.sign_in(OTHER_ID, OTHER_SECRET)
        _ = shop.http.get(httpx2.URL(form["success_url"]).raw_path.decode())

        assert shop.balance == 250

    @pytest.mark.parametrize(
        "form",
        [
            {},
            {"pack": "7"},
            {"pack": "1000", "recharge": "on"},
            {"pack": "1000", "recharge": "on", "below": "1001"},
            {"pack": "1000", "recharge": "on", "below": "-1"},
        ],
    )
    def test_refuses_a_form_the_page_does_not_send(self, shop: Shop, form: dict[str, str]) -> None:
        _ = shop.sign_in()

        assert shop.post("top-up", **form).status_code == 400
        assert shop.stripe.requests == []

    def test_a_threshold_out_of_range_never_blocks_a_payment_that_does_not_use_it(
        self, shop: Shop
    ) -> None:
        _ = shop.sign_in()

        assert ' min="' not in shop.http.get("/credits").text
        assert shop.post("top-up", pack="1000", below="0").status_code == 303

    def test_says_so_when_stripe_is_down(self, shop: Shop) -> None:
        _ = shop.sign_in()
        shop.stripe.outage = True

        page = shop.post("top-up", pack="1000")

        assert page.status_code == 502
        assert "Nothing was charged" in page.text

    @pytest.mark.parametrize("path", ["top-up", "forget-card"])
    def test_needs_a_sign_in(self, shop: Shop, path: str) -> None:
        response = shop.post(path, pack="1000")

        assert (response.status_code, response.headers["location"]) == (303, "/credits")
        assert shop.stripe.requests == []

    def test_another_site_cannot_post_the_form(self, shop: Shop) -> None:
        cookie = shop.sign_in().headers["set-cookie"]

        response = shop.http.post(
            "/credits/top-up", data={"pack": "1000"}, headers={"Origin": "https://evil.example"}
        )

        assert response.status_code == 403
        assert "HttpOnly" in cookie
        assert "SameSite=lax" in cookie


class TestToppingUpAutomatically:
    async def test_charges_the_saved_card_once_few_credits_are_left(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1000")
        assert (shop.balance, shop.recharge) == (1250, "On")
        for _ in range(2):
            _ = await research(client)
        assert len(shop.stripe.charges) == 1

        _ = await research(client)
        await until(lambda: shop.balance == 1950)

        assert len(shop.stripe.charges) == 2

    @pytest.mark.parametrize("settings", [credit_settings(starting_credits=0)])
    async def test_a_call_past_the_last_credit_tops_up_first_and_runs(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1")
        results = [await research(client) for _ in range(11)]

        assert not any(result.is_error for result in results)
        assert shop.balance == 900
        assert len(shop.stripe.charges) == 2

    @pytest.mark.parametrize("settings", [credit_settings(starting_credits=0)])
    async def test_calls_at_once_charge_the_card_once(self, client: HttpClient, shop: Shop) -> None:
        _ = shop.buy(1000, recharge="on", below="1")
        for _ in range(10):
            _ = await research(client)

        results = await asyncio.gather(*(research(client) for _ in range(5)))

        assert not any(result.is_error for result in results)
        assert len(shop.stripe.charges) == 2
        assert shop.balance == 500

    @pytest.mark.parametrize("card", [DECLINED_LATER, ASKS_LATER])
    async def test_a_refused_card_is_not_tried_again(
        self, client: HttpClient, *, shop: Shop, card: str
    ) -> None:
        _ = shop.buy(1000, card, recharge="on", below="1000")
        for _ in range(3):
            _ = await research(client)
        await until(lambda: shop.recharge == "Stopped")

        for _ in range(3):
            _ = await research(client)

        tried = [path for path, _ in shop.stripe.requests if path == "POST /v1/payment_intents"]
        assert len(tried) == 1
        assert shop.balance == 650
        _ = shop.buy(1000, recharge="on", below="100")
        assert shop.recharge == "On"

    async def test_an_outage_neither_stops_the_calls_nor_charges_twice(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1000")
        shop.stripe.outage = True
        for _ in range(4):
            assert not (await research(client)).is_error
        assert shop.balance == 850

        shop.stripe.outage = False
        _ = await research(client)
        await until(lambda: shop.balance == 1750)

        assert len(shop.stripe.charges) == 2
        assert shop.recharge == "On"
        keys = {
            form["metadata[top_up_id]"]
            for path, form in shop.stripe.requests
            if path == "POST /v1/payment_intents"
        }
        assert len(keys) == 1

    @pytest.mark.parametrize(
        "settings",
        [
            credit_settings(
                max_recharges_per_day=2, tool_costs={"research_network": 1000, "search_web": 0}
            )
        ],
    )
    async def test_stops_at_the_most_a_day_allows(self, client: HttpClient, shop: Shop) -> None:
        _ = shop.buy(1000, recharge="on", below="1")

        results = [await research(client) for _ in range(4)]

        assert [result.is_error for result in results] == [False, False, False, True]
        assert len(shop.stripe.charges) == 3

    async def test_removing_the_card_deletes_it_at_stripe_and_ends_the_charges(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1000")

        _ = shop.post("forget-card")
        for _ in range(3):
            _ = await research(client)

        assert shop.stripe.customers == {}
        assert shop.recharge is None
        assert len(shop.stripe.charges) == 1

    async def test_removing_the_card_waits_for_a_charge_under_way(
        self, persistence: Persistence
    ) -> None:
        done: list[str] = []
        charging = asyncio.Event()

        async def answer(request: httpx2.Request) -> httpx2.Response:
            if request.method == "DELETE":
                done.append("deleted")
                return httpx2.Response(200, json={})
            charging.set()
            await asyncio.sleep(0.05)
            done.append("charged")
            form = httpx2.QueryParams(request.content.decode())
            intent = {
                "id": "pi_1",
                "status": "succeeded",
                "amount": int(form["amount"]),
                "currency": form["currency"],
                "livemode": False,
                "metadata": {"top_up_id": form["metadata[top_up_id]"]},
            }
            return httpx2.Response(200, json=intent)

        store = persistence.credit_store
        async with open_stripe(stripe_settings(), httpx2.MockTransport(answer)) as stripe:
            account = Credits(
                store=store,
                stripe=stripe,
                keys=AccountKeys("a" * 40),
                settings=credit_settings(),
                page_url=f"{BASE_URL}/credits",
                longest_call_seconds=3600,
            )
            key = await account.open(CLIENT_ID)
            bought = await store.begin_top_up(
                key, bought=5, amount=5, currency="chf", recharge_below=900, now=time.time()
            )
            _ = await store.complete_top_up(bought.id, customer="cus_1", payment_method="pm_1")
            await account.spend(CLIENT_ID, 1)
            _ = await charging.wait()

            await account.forget_card(key)
            await account.spend(CLIENT_ID, 1)
            await account.finish()

        assert done == ["charged", "deleted"]
        kept = await store.account(key)
        assert kept is not None
        assert (kept.balance, kept.stripe_customer) == (258, None)

    async def test_removing_a_card_keeps_one_a_payment_saved_meanwhile(
        self, persistence: Persistence
    ) -> None:
        store = persistence.credit_store
        await store.open_account("account", balance=0, self_registered=False)
        top_up = await store.begin_top_up(
            "account", bought=5, amount=5, currency="chf", recharge_below=9, now=time.time()
        )
        _ = await store.complete_top_up(top_up.id, customer="cus_new", payment_method="pm_new")

        await store.stop_recharges("account", "cus_old")
        await store.forget_card("account", "cus_old")

        recharge = await store.begin_recharge(
            "account", needed=0, currency="chf", max_per_day=5, now=time.time()
        )
        assert recharge is not None
        assert (recharge.customer, recharge.payment_method) == ("cus_new", "pm_new")

    async def test_removing_the_card_ends_the_charges_while_stripe_is_down(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1000")
        shop.stripe.outage = True
        assert shop.post("forget-card").status_code == 502
        shop.stripe.outage = False

        for _ in range(3):
            _ = await research(client)

        assert len(shop.stripe.charges) == 1
        _ = shop.post("forget-card")
        assert shop.stripe.customers == {}

    async def test_a_new_card_takes_the_old_one_s_place_at_stripe(
        self, client: HttpClient, shop: Shop
    ) -> None:
        _ = shop.buy(1000, recharge="on", below="1000")
        (old,) = shop.stripe.customers
        shop.stripe.outage = True
        for _ in range(3):
            _ = await research(client)
        shop.stripe.outage = False

        _ = shop.buy(1000, recharge="on", below="1000")

        assert len(shop.stripe.customers) == 1
        assert old not in shop.stripe.customers
        for _ in range(10):
            _ = await research(client)
        await until(lambda: len(shop.stripe.charges) == 3)
        await until(lambda: shop.balance == 1950)
        assert shop.recharge == "On"

    def test_a_card_is_saved_only_when_asked(self, shop: Shop) -> None:
        _ = shop.sign_in()

        _ = shop.buy()

        assert shop.stripe.customers == {}
        assert shop.recharge is None


class TestTheWebhook:
    @pytest.fixture
    def paid(self, shop: Shop) -> bytes:
        """The report of a payment the server has not heard of yet."""
        shop.stripe.webhooks = False
        _ = shop.sign_in()
        checkout = shop.post("top-up", pack="1000")
        _ = TestClient(shop.stripe.app(), base_url=STRIPE_URL, follow_redirects=False).post(
            checkout.headers["location"], data={"card": GOOD}
        )
        (top_up_id,) = shop.stripe.charges
        return shop.stripe.event("payment_intent.succeeded", shop.stripe.intent_of(top_up_id))

    def test_refuses_what_stripe_did_not_sign_just_now(self, shop: Shop, paid: bytes) -> None:
        old = shop.stripe.sign(paid, at=int(time.time()) - 600)
        now = int(time.time())

        refused = [shop.tell(paid, signature) for signature in ("", "t=1", f"t={now},v1=00", old)]

        assert refused == [400] * 4
        assert shop.tell(paid + b" ", shop.stripe.sign(paid)) == 400
        assert shop.balance == 250

    @pytest.mark.parametrize("changed", [{"amount": 1}, {"currency": "jpy"}, {"livemode": True}])
    def test_a_payment_of_another_price_or_mode_adds_nothing(
        self, shop: Shop, *, paid: bytes, changed: dict[str, object]
    ) -> None:
        event = StripeEvent.model_validate_json(paid)
        intent = {**event.data.object, **changed}

        _ = shop.tell(shop.stripe.event("payment_intent.succeeded", intent))

        assert shop.balance == 250

    def test_refuses_an_event_of_the_other_mode(self, shop: Shop, paid: bytes) -> None:
        live = paid.replace(b'"livemode": false', b'"livemode": true')

        assert shop.tell(live) == 400

    def test_takes_an_event_that_is_none_of_ours(self, shop: Shop) -> None:
        events = [
            shop.stripe.event("customer.created", {"id": "cus_1"}),
            shop.stripe.event(
                "payment_intent.succeeded",
                {
                    "id": "pi_1",
                    "status": "succeeded",
                    "amount": 1,
                    "currency": "chf",
                    "livemode": False,
                    "metadata": {},
                },
            ),
        ]

        assert [shop.tell(event) for event in events] == [204, 204]


class TestPrivacy:
    async def test_neither_logs_nor_spans_nor_stripe_nor_the_database_name_a_client(
        self, server_log: io.StringIO, *, exporter: InMemorySpanExporter, shop: Shop
    ) -> None:
        client_id, secret = shop.sign_up()
        _ = shop.buy(1000, DECLINED_LATER, recharge="on", below="1000")
        async with calling_as(shop.http, shop.tokens(client_id, secret), polling=True) as client:
            _ = await research(client)
            await until(lambda: shop.recharge == "Stopped")
            shop.stripe.outage = True
            _ = shop.post("top-up", pack="1000")
            shop.stripe.outage = False
            for _ in range(10):
                _ = await research(client)
        async with shop.persistence.database() as session:
            accounts = str((await session.execute(text("SELECT * FROM credit_accounts"))).all())
            top_ups = str((await session.execute(text("SELECT * FROM credit_top_ups"))).all())
            keys = (await session.scalars(text("SELECT key FROM credit_accounts"))).all()

        (account_key,) = (str(key) for key in cast(Sequence[str], keys))
        observed = server_log.getvalue() + "".join(
            span.to_json() for span in exporter.get_finished_spans()
        )
        assert "An automatic top-up was refused" in observed
        for private in (
            client_id,
            secret,
            account_key,
            *shop.stripe.charges,
            *shop.stripe.customers,
            *shop.stripe.customers.values(),
        ):
            assert private not in observed
        for kept in (accounts, top_ups, str(shop.stripe.requests)):
            assert client_id not in kept
            assert secret not in kept
        # Nor does Stripe get the key that names the account in the database.
        assert account_key not in str(shop.stripe.requests)

    def test_the_page_is_never_cached_or_framed(self, shop: Shop) -> None:
        headers = shop.http.get("/credits").headers

        assert headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]


class TestSettings:
    def test_the_key_has_to_be_of_the_mode(self) -> None:
        live = {
            "mode": StripeMode.LIVE,
            "secret_key": SecretStr("sk_live_x"),
            "api_url": "https://api.stripe.com",
        }

        assert stripe_settings(**live).mode is StripeMode.LIVE
        for wrong in (
            {"secret_key": SecretStr("sk_live_x")},
            {**live, "secret_key": SecretStr("sk_test_x")},
            {**live, "api_url": STRIPE_URL},
            {"api_url": "https://stripe.example"},
        ):
            with pytest.raises(ValidationError):
                _ = stripe_settings(**wrong)

    def test_credits_need_an_account_key(self) -> None:
        with pytest.raises(ValidationError):
            _ = credit_settings(account_key=None)

    @pytest.mark.parametrize("offered", [True, False])
    def test_a_web_search_on_offer_needs_a_price(
        self, upstream_settings: UpstreamSettings, *, offered: bool
    ) -> None:
        def build() -> FastMCP:
            return build_server(
                upstream_settings,
                FakeSpace().transport(),
                auth=client_auth_settings(),
                charging=CreditServing(
                    settings=credit_settings(tool_costs={"research_network": 1}),
                    stripe=stripe_settings(),
                    base_url=BASE_URL,
                ),
                web_search=offered,
            )

        if offered:
            with pytest.raises(RuntimeError, match="must price search_web"):
                _ = build()
        else:
            assert build().name == "Referrals MCP"

    def test_refuses_to_start_with_a_cost_for_a_tool_there_is_not(
        self, upstream_settings: UpstreamSettings, server_settings: ServerSettings
    ) -> None:
        server = build_server(
            upstream_settings,
            FakeSpace().transport(),
            auth=client_auth_settings(),
            charging=CreditServing(
                settings=credit_settings(tool_costs={"reserch_network": 1, "search_web": 0}),
                stripe=stripe_settings(),
                base_url=BASE_URL,
            ),
        )

        with (
            pytest.raises(RuntimeError, match="reserch_network"),
            TestClient(http_app(server, server_settings)),
        ):
            pass

    def test_a_server_that_does_not_charge_has_no_credits_page(
        self, upstream_settings: UpstreamSettings, server_settings: ServerSettings
    ) -> None:
        server = build_server(
            upstream_settings, FakeSpace().transport(), auth=client_auth_settings()
        )

        with TestClient(http_app(server, server_settings), base_url=BASE_URL) as http:
            assert http.get("/credits").status_code == 404
            assert http.post("/stripe/webhook").status_code == 404
