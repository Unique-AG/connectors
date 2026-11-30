from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from typing import Annotated

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from kiota_abstractions.base_request_configuration import RequestConfiguration
from msgraph.generated.models.exchange_id_format import ExchangeIdFormat
from msgraph.generated.models.message import Message
from msgraph.generated.models.message_collection_response import MessageCollectionResponse
from msgraph.generated.users.item.mail_folders.item.messages.messages_request_builder import (
    MessagesRequestBuilder as FolderMessagesRequestBuilder,
)
from msgraph.generated.users.item.messages.messages_request_builder import MessagesRequestBuilder
from msgraph.generated.users.item.translate_exchange_ids.translate_exchange_ids_post_request_body import (  # noqa: E501
    TranslateExchangeIdsPostRequestBody,
)
from msgraph.generated.users.item.user_item_request_builder import UserItemRequestBuilder
from msgraph.graph_service_client import GraphServiceClient
from opentelemetry import trace
from pydantic import BaseModel, Field

from office_365_mcp.graph_client import graph_errors, graph_step
from office_365_mcp.shared import kql
from office_365_mcp.shared.handles import mail_folder_handle
from office_365_mcp.shared.mail import (
    SUMMARY_FIELDS,
    MailImportance,
    MailSummary,
    WellKnownFolder,
    carries_category,
    has_flag_state,
    participants_term,
)
from office_365_mcp.shared.seam import (
    MAILBOX_FIELD,
    READ_ONLY,
    graph_client_for_caller,
    graph_mailbox,
    owner_refused,
)
from office_365_mcp.shared.window import DayOrMoment, closes_at, opens_at, runs_backwards

TOOL_NAME = "outlook_search_mail"

PRESETS: tuple[str, ...] = ("outlook-read", "outlook-write", "outlook-delete", "outlook-send")

STEP_SEARCH = "mail_search"
STEP_IDS = "mail_ids"

GRAPH_PERMISSIONS: tuple[str, ...] = (
    "Mail.Read",
    "User.Read",
    "Mail.Read.Shared",
    "User.ReadBasic.All",
)

GRAPH_CALL_EXAMPLE: Mapping[str, object] = {"query": "invoice"}

MAX_RESULTS = 1000

_KQL_IMPORTANCE: Mapping[MailImportance, str] = {"low": "low", "normal": "medium", "high": "high"}

_DESCRIPTION = """\
Searches the signed-in user's own mailbox or, with `mailbox`, a shared or delegated one, by \
keyword, sender, recipient, subject, or attachment file name. To list the newest mail of one \
folder, or only unread mail, use outlook_list_mail.

Notes:
- `folder` or `folder_ref` limits the search to one folder. Without them, the search covers \
the whole mailbox.
- Microsoft 365 searches another person's mailbox only with Full Access to it. With access to \
some folders only, use outlook_list_mail on each folder.
- `received_after`, `received_before`, `importance`, `has_attachments`, `flagged`, and \
`category` narrow a search with AND. They are not criteria, so they cannot start a search alone.
"""


class MailSearchResults(BaseModel):
    messages: list[MailSummary] = Field(
        description="The matches, in the index's own order, not necessarily newest first."
    )
    more_may_exist: bool = Field(
        description=(
            "True if Graph returned `limit` messages, so more matches can exist. The tool "
            "computes this before it applies `flagged`, `has_attachments`, and `category`."
        )
    )


@dataclass(frozen=True, slots=True)
class SearchCriteria:
    query: str | None = None
    sender: str | None = None
    recipient: str | None = None
    to: str | None = None
    subject: str | None = None
    attachment_name: str | None = None


CRITERIA: tuple[str, ...] = tuple(field.name for field in fields(SearchCriteria))

_NO_CRITERIA = (
    f"outlook_search_mail needs at least one of {', '.join(CRITERIA[:-1])} or {CRITERIA[-1]}. "
    + "Graph answers a search with no criteria with an arbitrary slice of the mailbox. This slice "
    + "is a sample of what the user can read, not an answer. Add the words or the person the "
    + "question is about. `received_after`, `received_before`, `importance`, `has_attachments`, "
    + "`flagged`, and `category` narrow a search and are not criteria. To list the newest mail of "
    + "one folder by date or by these filters, use outlook_list_mail. It orders by receipt and "
    + "reaches drafts that this index does not."
)

_BOTH_FOLDERS = (
    "outlook_search_mail searches one folder or the whole mailbox, so `folder` and `folder_ref` "
    + "are alternatives, not a pair. `folder` names a well-known folder, such as `inbox`. "
    + "`folder_ref` addresses any folder, by the handle outlook_browse_folders reported for it. "
    + "Pass one of them, or neither to search the whole mailbox."
)

_NOT_A_FOLDER_HANDLE = (
    "outlook_search_mail takes a folder handle in `folder_ref`, outlook:///folders/{id}, exactly "
    + "as outlook_browse_folders reported it in `uri`. A folder's name is not one, nor is a "
    + "message handle. For the Inbox and the other well-known folders use `folder` instead, which "
    + "takes names such as `inbox` and `sentitems`."
)

NEEDS_FULL_ACCESS = (
    "Microsoft 365 refused this search in the mailbox {mailbox!r}. Graph searches another "
    + "person's mailbox only for a delegate with Full Access to the whole mailbox, and it "
    + "refuses a search for a delegate with access to some folders only, even in one of those "
    + "folders. Call outlook_list_mail with the same `mailbox` and the folder, for example "
    + "`inbox`, and use its `from_address` and date filters. A search with the same arguments "
    + "fails the same way."
)

NEEDS_DIRECTORY_READ = (
    "Microsoft 365 found messages in the mailbox {mailbox!r}, but refused to give their stable "
    + "ids, because the connector may not use User.ReadBasic.All for this user. Microsoft 365 "
    + "needs this permission to identify a message in a mailbox that is not the user's own. Ask "
    + "a Microsoft 365 administrator to grant the delegated permission User.ReadBasic.All to this "
    + "connector's app registration, and to consent for the organization. A search with the same "
    + "arguments fails the same way. A search in the user's own mailbox is not affected."
)

_WINDOW_RUNS_BACKWARDS = (
    "outlook_search_mail searched nothing, because `received_before` falls before "
    + "`received_after` and no mailbox holds a window that runs backwards. A date covers the whole "
    + "of the day it names at either end, so one date in both bounds searches that single day. "
    + "Put the earlier point in `received_after` and the later one in `received_before`, then call "
    + "again. Retrying with the same two values will fail identically."
)


async def search_mail(
    client: GraphServiceClient,
    criteria: SearchCriteria,
    *,
    received_after: date | datetime | None = None,
    received_before: date | datetime | None = None,
    importance: MailImportance | None = None,
    flagged: bool | None = None,
    has_attachments: bool | None = None,
    category: str | None = None,
    limit: int,
    folder: WellKnownFolder | None = None,
    folder_ref: str | None = None,
    mailbox: str | None = None,
) -> MailSearchResults:
    assert 1 <= limit <= MAX_RESULTS, f"limit is bounded by the schema, got {limit}"
    asked = _query_string(criteria)
    if not asked:
        raise ToolError(_NO_CRITERIA)
    if runs_backwards(received_after, received_before):
        raise ToolError(_WINDOW_RUNS_BACKWARDS)
    address = _folder_address(folder, folder_ref)
    search = " AND ".join(
        [
            asked,
            *_window_terms(received_after, received_before),
            *_importance_terms(importance),
        ]
    )
    reached = graph_mailbox(client, mailbox)
    trace.get_current_span().set_attribute(
        "search_mail.arguments",
        [
            *(field.name for field in fields(criteria) if getattr(criteria, field.name)),
            *(
                name
                for name, value in (
                    ("received_after", received_after),
                    ("received_before", received_before),
                    ("importance", importance),
                    ("flagged", flagged),
                    ("has_attachments", has_attachments),
                    ("category", category),
                    ("folder", folder),
                    ("folder_ref", folder_ref),
                )
                if value is not None
            ),
        ],
    )

    delegated = mailbox is not None
    with graph_errors():
        with (
            owner_refused(delegated, NEEDS_FULL_ACCESS.format(mailbox=mailbox)),
            graph_step(STEP_SEARCH),
        ):
            page = await _search_page(reached, address, kql.as_search_value(search), limit)
        found = [message for message in (page.value if page is not None else None) or []]
        kept = _narrowed(found, flagged=flagged, has_attachments=has_attachments, category=category)
        with owner_refused(delegated, NEEDS_DIRECTORY_READ.format(mailbox=mailbox)):
            stable = await _stable_ids(reached, kept)

    return MailSearchResults(
        messages=[
            MailSummary.from_message(message, message_id=stable[message.id])
            for message in kept
            if message.id is not None and message.id in stable
        ],
        more_may_exist=len(found) >= limit,
    )


async def _search_page(
    reached: UserItemRequestBuilder, folder: str | None, search: str, limit: int
) -> MessageCollectionResponse | None:
    if folder is None:
        return await reached.messages.get(
            request_configuration=RequestConfiguration(
                query_parameters=MessagesRequestBuilder.MessagesRequestBuilderGetQueryParameters(
                    search=search, select=list(SUMMARY_FIELDS), top=limit
                )
            )
        )
    return await reached.mail_folders.by_mail_folder_id(folder).messages.get(
        request_configuration=RequestConfiguration(
            query_parameters=FolderMessagesRequestBuilder.MessagesRequestBuilderGetQueryParameters(
                search=search, select=list(SUMMARY_FIELDS), top=limit
            )
        )
    )


def _folder_address(folder: WellKnownFolder | None, folder_ref: str | None) -> str | None:
    if folder_ref is None:
        return folder
    if folder is not None:
        raise ToolError(_BOTH_FOLDERS)
    handle = mail_folder_handle(folder_ref)
    if handle is None:
        raise ToolError(_NOT_A_FOLDER_HANDLE)
    return handle.folder_id


async def _stable_ids(reached: UserItemRequestBuilder, found: list[Message]) -> dict[str, str]:
    raw = [message.id for message in found if message.id is not None]
    if not raw:
        return {}
    with graph_step(STEP_IDS):
        translated = await reached.translate_exchange_ids.post(
            TranslateExchangeIdsPostRequestBody(
                input_ids=raw,
                source_id_type=ExchangeIdFormat.RestId,
                target_id_type=ExchangeIdFormat.RestImmutableEntryId,
            )
        )
    results = (translated.value if translated is not None else None) or []
    return {
        result.source_id: result.target_id
        for result in results
        if result.source_id is not None
        and result.target_id is not None
        and result.error_details is None
    }


def _query_string(criteria: SearchCriteria) -> str:
    terms: list[str] = []
    if criteria.query:
        rendered = kql.free_text(criteria.query)
        if rendered:
            terms.append(rendered)
    if criteria.sender:
        terms.append(f"from:{kql.quoted(criteria.sender)}")
    if criteria.recipient:
        terms.append(participants_term(criteria.recipient))
    if criteria.to:
        terms.append(f"to:{kql.quoted(criteria.to)}")
    if criteria.subject:
        terms.append(f"subject:{kql.quoted(criteria.subject)}")
    if criteria.attachment_name:
        terms.append(f"attachment:{kql.quoted(criteria.attachment_name)}")
    return " ".join(terms)


def _window_terms(
    received_after: date | datetime | None, received_before: date | datetime | None
) -> list[str]:
    terms: list[str] = []
    if received_after is not None:
        terms.append(_opening_term(received_after))
    if received_before is not None:
        terms.append(_closing_term(received_before))
    return terms


def _importance_terms(importance: MailImportance | None) -> list[str]:
    if importance is None:
        return []
    return [f"importance:{_KQL_IMPORTANCE[importance]}"]


def _narrowed(
    found: list[Message],
    *,
    flagged: bool | None,
    has_attachments: bool | None,
    category: str | None,
) -> list[Message]:
    return [
        message
        for message in found
        if (flagged is None or has_flag_state(message, flagged))
        and (has_attachments is None or message.has_attachments is has_attachments)
        and (category is None or carries_category(message, category))
    ]


def _opening_term(received_after: date | datetime) -> str:
    return f"received>={_wire(opens_at(received_after))}"


def _closing_term(received_before: date | datetime) -> str:
    if isinstance(received_before, datetime):
        return f"received<={_wire(closes_at(received_before))}"
    return f"received<{_wire(opens_at(received_before + timedelta(days=1)))}"


def _wire(instant: datetime) -> str:
    if instant.microsecond:
        return f"{instant:%Y-%m-%dT%H:%M:%S.%f}Z"
    return f"{instant:%Y-%m-%dT%H:%M:%SZ}"


def register(mcp: FastMCP, transport: httpx.AsyncClient) -> None:
    graph = graph_client_for_caller(transport, *GRAPH_PERMISSIONS)

    @mcp.tool(
        name=TOOL_NAME,
        title="Outlook: Search Mail",
        description=_DESCRIPTION,
        annotations=READ_ONLY,
    )
    async def outlook_search_mail(
        query: Annotated[
            str | None,
            Field(
                min_length=1,
                description="Words to find in the subject or body, not an attachment's text.",
            ),
        ] = None,
        sender: Annotated[
            str | None,
            Field(min_length=1, description="Only mail from this person."),
        ] = None,
        recipient: Annotated[
            str | None,
            Field(
                min_length=1,
                description="Only mail this person appears on anywhere, as sender or recipient.",
            ),
        ] = None,
        to: Annotated[
            str | None,
            Field(min_length=1, description="Only mail addressed directly to this person."),
        ] = None,
        subject: Annotated[
            str | None,
            Field(min_length=1, description="Only mail whose subject carries these words."),
        ] = None,
        attachment_name: Annotated[
            str | None,
            Field(
                min_length=1,
                description="Only mail with an attachment whose file name matches.",
            ),
        ] = None,
        received_after: Annotated[
            DayOrMoment | None,
            Field(description="Only mail received on or after this date or moment."),
        ] = None,
        received_before: Annotated[
            DayOrMoment | None,
            Field(description="Only mail received on or before this date or moment."),
        ] = None,
        importance: Annotated[
            MailImportance | None,
            Field(
                description=(
                    "Only mail with this importance: `low`, `normal`, or `high`. Graph applies "
                    "this filter inside the search, together with the other arguments."
                )
            ),
        ] = None,
        flagged: Annotated[
            bool | None,
            Field(
                description=(
                    "Set to true for only the mail flagged for follow-up. Set to false for only "
                    "the mail that is not flagged. A completed follow-up counts as not flagged. "
                    "A message for which Microsoft 365 reports no flag matches neither value. "
                    "The tool applies this filter to the page that Graph returns, so the result "
                    "can hold fewer than `limit` messages."
                )
            ),
        ] = None,
        has_attachments: Annotated[
            bool | None,
            Field(
                description=(
                    "Set to true for only the mail that has attachments. Set to false for only "
                    "the mail that has none. Inline attachments do not count. The tool applies "
                    "this filter to the page that Graph returns, so the result can hold fewer "
                    "than `limit` messages."
                )
            ),
        ] = None,
        category: Annotated[
            str | None,
            Field(
                min_length=1,
                description=(
                    "Only mail with this Outlook category. The match uses the category name and "
                    "ignores case. The tool applies this filter to the page that Graph returns, "
                    "so the result can hold fewer than `limit` messages."
                ),
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_RESULTS,
                description=f"How many messages to return, at most {MAX_RESULTS}.",
            ),
        ] = 25,
        folder: Annotated[
            WellKnownFolder | None,
            Field(
                description=(
                    "Searches only this well-known folder (`inbox`, `sentitems`, `drafts`, "
                    "`archive`, `deleteditems`, `junkemail`, or `clutter`); alternative to "
                    "`folder_ref`. Omit both to search the whole mailbox."
                )
            ),
        ] = None,
        folder_ref: Annotated[
            str | None,
            Field(
                min_length=1,
                description=(
                    "Searches only this folder, as the `uri` handle from an "
                    "outlook_browse_folders result; alternative to `folder`."
                ),
            ),
        ] = None,
        mailbox: Annotated[str | None, Field(min_length=1, description=MAILBOX_FIELD)] = None,
        client: GraphServiceClient = graph,
    ) -> MailSearchResults:
        return await search_mail(
            client,
            SearchCriteria(
                query=query,
                sender=sender,
                recipient=recipient,
                to=to,
                subject=subject,
                attachment_name=attachment_name,
            ),
            received_after=received_after,
            received_before=received_before,
            importance=importance,
            flagged=flagged,
            has_attachments=has_attachments,
            category=category,
            limit=limit,
            folder=folder,
            folder_ref=folder_ref,
            mailbox=mailbox,
        )
