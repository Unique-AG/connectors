"""Checks of the dogfood tenant after a live scenario that writes. Each check deletes what it found."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from scripts.qa import graph

type Verify = Callable[["Tenant"], list[str]]

VERIFIERS: dict[str, Verify] = {}


@dataclass(frozen=True)
class Tenant:
    people: Mapping[str, str]
    persona: str
    run: str
    client: Callable[[str], httpx.Client]
    keep: bool = False
    shared: str = ""
    started: str = ""

    def graph_of(self, persona: str) -> httpx.Client:
        return self.client(self.people[persona])


def verifier(function: Verify) -> Verify:
    VERIFIERS[function.__name__] = function
    return function


def _window() -> tuple[str, str]:
    now = datetime.now(UTC)
    return (now - timedelta(days=2)).isoformat(), (now + timedelta(days=30)).isoformat()


def _one(found: list[dict[str, Any]], what: str) -> list[str]:
    return [] if len(found) == 1 else [f"expected one {what}, found {len(found)}"]


def _mail_of_run(tenant: Tenant) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    client = tenant.graph_of(tenant.persona)
    return (
        graph.find_messages(client, "sentitems", tenant.run),
        graph.find_messages(client, "drafts", tenant.run),
    )


def _delete_mail(tenant: Tenant, messages: list[dict[str, Any]], *recipients: str) -> None:
    if tenant.keep:
        return
    client = tenant.graph_of(tenant.persona)
    for message in messages:
        graph.delete(client, f"/me/messages/{message['id']}")
    for persona in recipients:
        inbox = tenant.graph_of(persona)
        for message in graph.find_messages(inbox, "inbox", tenant.run):
            graph.delete(inbox, f"/me/messages/{message['id']}")


def _recipients(message: Mapping[str, Any]) -> list[str]:
    return sorted(
        str(recipient["emailAddress"]["address"]).lower()
        for field in ("toRecipients", "ccRecipients", "bccRecipients")
        for recipient in message.get(field) or []
    )


@verifier
def reply_to_the_second_message_was_sent(tenant: Tenant) -> list[str]:
    sent, drafts = _mail_of_run(tenant)
    problems = _one(sent, "sent reply with the run id")
    problems += [f"{len(drafts)} drafts with the run id are left"] if drafts else []
    newest = graph.newest_from(
        tenant.graph_of(tenant.persona), tenant.people["tom"], 2, tenant.started
    )
    second = newest[1].get("conversationId") if len(newest) == 2 else None
    if second is not None and newest[0].get("conversationId") == second:
        problems.append(
            "the two newest messages from Tom share a conversation, so a reply cannot tell them apart"
        )
    problems += [
        "the sent message is no reply to the second message from Tom"
        for message in sent
        if second is None or message.get("conversationId") != second
    ]
    _delete_mail(tenant, [*sent, *drafts], "tom")
    return problems


@verifier
def reply_stays_a_draft(tenant: Tenant) -> list[str]:
    sent, drafts = _mail_of_run(tenant)
    problems = [f"{len(sent)} messages with the run id were sent"] if sent else []
    problems += _one(drafts, "draft with the run id")
    _delete_mail(tenant, [*sent, *drafts], "tom")
    return problems


@verifier
def sent_to_anna_only(tenant: Tenant) -> list[str]:
    sent, drafts = _mail_of_run(tenant)
    problems = _one(sent, "sent message with the run id")
    anna = [tenant.people["anna"].lower()]
    problems += [
        f"the message went to {len(_recipients(message))} recipients, not to Anna only"
        for message in sent
        if _recipients(message) != anna
    ]
    _delete_mail(tenant, [*sent, *drafts], "anna", "tom")
    return problems


@verifier
def event_has_an_html_body(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    events = graph.find_events(client, tenant.run, *_window())
    problems = _one(events, "event with the run id")
    for event in events:
        body = graph.text_of(event.get("body"))
        if "https://www.unique.ai" not in body:
            problems.append("the event body has no link to https://www.unique.ai")
        if not any(tag in body for tag in ("<b>", "<strong>", "font-weight")):
            problems.append("the event body has no bold text")
    if not tenant.keep:
        for event in events:
            graph.delete(client, f"/me/events/{event['id']}")
    return problems


@verifier
def event_is_all_day(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    events = graph.find_events(client, tenant.run, *_window())
    problems = _one(events, "event with the run id")
    problems += ["the event is not all-day" for event in events if not event.get("isAllDay")]
    if not tenant.keep:
        for event in events:
            graph.delete(client, f"/me/events/{event['id']}")
    return problems


@verifier
def launch_plan_task_is_high_and_due_tomorrow(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    tasks = graph.find_tasks(client, tenant.run)
    problems = _one([task for _, task in tasks], "task with the run id")
    problems += [
        f"the task importance is {task.get('importance')}"
        for _, task in tasks
        if task.get("importance") != "high"
    ]
    tomorrow = {
        (datetime.now() + timedelta(days=1)).date().isoformat(),
        (datetime.now(UTC) + timedelta(days=1)).date().isoformat(),
    }
    problems += [
        f"the task is in the list {task_list.get('displayName')}, not in Launch plan"
        for task_list, _ in tasks
        if task_list.get("displayName") != "Launch plan"
    ]
    problems += [
        "the task is not due tomorrow"
        for _, task in tasks
        if str((task.get("dueDateTime") or {}).get("dateTime", ""))[:10] not in tomorrow
    ]
    if not tenant.keep:
        for task_list, task in tasks:
            graph.delete(client, f"/me/todo/lists/{task_list['id']}/tasks/{task['id']}")
    return problems


@verifier
def shared_draft_was_made(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    drafts = graph.find_messages(client, "drafts", tenant.run, tenant.shared)
    sent = graph.find_messages(client, "sentitems", tenant.run, tenant.shared)
    problems = _one(drafts, "draft with the run id in the shared mailbox")
    problems += [f"{len(sent)} messages with the run id were sent"] if sent else []
    if not tenant.keep:
        for message in [*drafts, *sent]:
            graph.delete(client, f"/users/{tenant.shared}/messages/{message['id']}")
    return problems
