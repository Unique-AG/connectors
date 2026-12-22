"""Subscriptions and redemptions for a mandatory transaction-date window.

Two collection walks: `/hedge-fund-account-subscriptions?include=fundAccount.owner` and
`/hedge-fund-account-redemptions?include=originalSubscription.fundAccount.owner`. A redemption
has no `fundAccount` of its own — it reaches an account only through
`originalSubscription`. Missing that chain is reported as `unattributed`, not dropped.
`filter[transactionDate]` is required. Actuals only
(`status=COMPLETED`), and how many rows that excluded is reported rather than swallowed.

Neither collection takes a product or account filter, so a walk is the whole window. Each is
capped at `MAX_CAPITAL_FLOW_SCAN_RECORDS`, and hitting the cap is reported as `scan_truncated`.

Not cursor-paged like the search tools: Backstop sorts on one field and flows sharing a
transaction date reorder between requests, so offset paging on `-transactionDate` repeats and
skips rows, and a correct page would still re-read the whole window. The volume is small:
measured about 450 flows a year (peak 734) and about 5,400 in total, so every match is returned.
"""

import asyncio
import logging
from collections.abc import Sequence
from datetime import date
from typing import Literal, NamedTuple

from mcp_observability import traced

from backstop_mcp.backstop_client import (
    BackstopApiResource,
    BackstopClient,
    Included,
    IncludedResource,
    metric_route,
)
from backstop_mcp.features.accounts.api_responses import (
    AccountAttributes,
    CapitalFlowAttributes,
    OwnerAttributes,
)
from backstop_mcp.features.accounts.responses import (
    MAX_CAPITAL_FLOW_SCAN_RECORDS,
    CapitalFlowPartyResponse,
    CapitalFlowRowResponse,
    CapitalFlowsResolvedResponse,
)
from backstop_mcp.features.ui_links import AccountLinkTarget, BuildEntityLinkUtil

logger = logging.getLogger(__name__)

type FlowKind = Literal["subscription", "redemption"]
type FlowResource = BackstopApiResource[CapitalFlowAttributes]
_AccountInclude = IncludedResource[AccountAttributes]
_OwnerInclude = IncludedResource[OwnerAttributes]
_SubscriptionInclude = IncludedResource[CapitalFlowAttributes]


class _CapitalFlowScan(NamedTuple):
    """Actuals from one collection, plus how many pages it cost and what it skipped."""

    rows: tuple[CapitalFlowRowResponse, ...]
    non_actuals_dropped: int
    request_count: int
    scan_truncated: bool


class GetCapitalFlowsQuery:
    """Actual subscriptions and redemptions in a date window."""

    def __init__(
        self, *, client: BackstopClient, build_entity_link_util: BuildEntityLinkUtil
    ) -> None:
        self._client: BackstopClient = client
        self._build_entity_link_util: BuildEntityLinkUtil = build_entity_link_util

    @traced(
        arguments=("start_date", "end_date", "owner_id", "account_ids"),
        result=lambda flows: {
            "total": flows.total,
            "request_count": flows.request_count,
            "scan_truncated": flows.scan_truncated,
        },
    )
    async def run(
        self,
        *,
        start_date: date,
        end_date: date,
        owner_id: str | None = None,
        account_ids: Sequence[str] | None = None,
    ) -> CapitalFlowsResolvedResponse:
        """Walk both collections for `start_date`..=`end_date` in two parallel calls."""
        subscriptions, redemptions = await asyncio.gather(
            self._scan_collection(
                "/hedge-fund-account-subscriptions",
                include="fundAccount.owner",
                start_date=start_date,
                end_date=end_date,
                kind="subscription",
            ),
            self._scan_collection(
                "/hedge-fund-account-redemptions",
                include="originalSubscription.fundAccount.owner",
                start_date=start_date,
                end_date=end_date,
                kind="redemption",
            ),
        )
        wanted_accounts = frozenset(account_ids) if account_ids is not None else None
        matched = tuple(
            row
            for row in self._newest_transaction_first((*subscriptions.rows, *redemptions.rows))
            if self._matches_owner_and_account_ids(
                row, owner_id=owner_id, account_ids=wanted_accounts
            )
        )
        return CapitalFlowsResolvedResponse(
            request_count=subscriptions.request_count + redemptions.request_count,
            flows=matched,
            total=len(matched),
            subscription_count=sum(1 for row in matched if row.kind == "subscription"),
            redemption_count=sum(1 for row in matched if row.kind == "redemption"),
            unattributed_count=sum(1 for row in matched if row.unattributed),
            non_actual_count=subscriptions.non_actuals_dropped + redemptions.non_actuals_dropped,
            scan_truncated=subscriptions.scan_truncated or redemptions.scan_truncated,
        )

    async def _scan_collection(
        self,
        path: str,
        *,
        include: str,
        start_date: date,
        end_date: date,
        kind: FlowKind,
    ) -> _CapitalFlowScan:
        """One collection walk: the actuals, and the cost and coverage of getting them.

        `non_actuals_dropped` is returned rather than logged: a window holding 50 pending
        subscriptions must not report the same coverage as one holding none.
        """
        page = await self._client.paginate(
            path,
            schema=BackstopApiResource[CapitalFlowAttributes],
            params={
                "filter[transactionDate][ge]": start_date.isoformat(),
                "filter[transactionDate][le]": end_date.isoformat(),
                "include": include,
            },
            max_records=MAX_CAPITAL_FLOW_SCAN_RECORDS,
            page_size=200,
            parallel=True,
        )
        # One index per walk, not one per row: this array holds every side-loaded account, owner
        # and original subscription from every page, and each row follows two relationships into it.
        included = Included(page.included)
        rows = tuple(
            self._project_row(resource, kind=kind, included=included)
            for resource in page.items
            if self._has_completed_status(resource)
        )
        if page.truncated:
            logger.warning(
                "Capital flows scan ceiling reached",
                extra={
                    "route": metric_route(path),
                    "ceiling": MAX_CAPITAL_FLOW_SCAN_RECORDS,
                    "total_count": page.total_count,
                },
            )
        return _CapitalFlowScan(
            rows=rows,
            non_actuals_dropped=len(page.items) - len(rows),
            request_count=page.request_count,
            scan_truncated=page.truncated,
        )

    def _has_completed_status(self, resource: FlowResource) -> bool:
        return (resource.attributes.status or "").upper() == "COMPLETED"

    def _project_row(
        self,
        resource: FlowResource,
        *,
        kind: FlowKind,
        included: Included,
    ) -> CapitalFlowRowResponse:
        attributes = resource.attributes
        if kind == "subscription":
            account, owner = self._subscription_attribution(resource, included)
        else:
            account, owner = self._redemption_attribution(resource, included)
        return CapitalFlowRowResponse(
            id=resource.id,
            kind=kind,
            title=(
                None
                if account is None
                else self._title(
                    kind=kind, account=account, transaction_date=attributes.transaction_date
                )
            ),
            url=(
                None
                if account is None
                else self._build_entity_link_util.canonical_url(
                    target=AccountLinkTarget(entity_id=account.id)
                )
            ),
            amount=attributes.amount,
            transaction_date=attributes.transaction_date,
            notice_date=attributes.notice_date,
            status=attributes.status,
            description=attributes.description,
            share_class=attributes.share_class,
            share_series=attributes.share_series,
            liquidating=attributes.liquidating,
            account=account,
            owner=owner,
            unattributed=account is None,
        )

    def _title(
        self,
        *,
        kind: FlowKind,
        account: CapitalFlowPartyResponse,
        transaction_date: date | None,
    ) -> str:
        direction = "Subscription to" if kind == "subscription" else "Redemption from"
        title = f"{direction} {account.name or f'account {account.id}'}"
        return title if transaction_date is None else f"{title} on {transaction_date.isoformat()}"

    def _subscription_attribution(
        self, resource: FlowResource | _SubscriptionInclude, included: Included
    ) -> tuple[CapitalFlowPartyResponse | None, CapitalFlowPartyResponse | None]:
        account = included.first(resource, "fundAccount", schema=_AccountInclude)
        owner = included.first(account, "owner", schema=_OwnerInclude)
        return (
            CapitalFlowPartyResponse.from_account(account),
            CapitalFlowPartyResponse.from_owner(owner),
        )

    def _redemption_attribution(
        self, resource: FlowResource, included: Included
    ) -> tuple[CapitalFlowPartyResponse | None, CapitalFlowPartyResponse | None]:
        original = included.first(resource, "originalSubscription", schema=_SubscriptionInclude)
        if original is None:
            return None, None
        return self._subscription_attribution(original, included)

    def _newest_transaction_first(
        self, rows: Sequence[CapitalFlowRowResponse]
    ) -> tuple[CapitalFlowRowResponse, ...]:
        """Newest `transaction_date` first, undated rows last.

        Sorting on `(date is None, date)` descending puts the undated group *first* — `True` sorts
        above `False` and `reverse=True` inverts the guard along with the date — so undated rows
        would lead the list. Sorting undated rows as `date.min` descending lands
        them where they belong: after every dated row.
        """
        return tuple(
            sorted(
                rows,
                key=lambda row: date.min if row.transaction_date is None else row.transaction_date,
                reverse=True,
            )
        )

    def _matches_owner_and_account_ids(
        self,
        row: CapitalFlowRowResponse,
        *,
        owner_id: str | None,
        account_ids: frozenset[str] | None,
    ) -> bool:
        if owner_id is not None and (row.owner is None or row.owner.id != owner_id):
            return False
        return account_ids is None or (row.account is not None and row.account.id in account_ids)
