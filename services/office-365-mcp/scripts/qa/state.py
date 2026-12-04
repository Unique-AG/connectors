"""Checks of the dogfood tenant after a live scenario that writes. Each check deletes what it found."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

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

    def graph_of(self, persona: str) -> httpx.Client:
        return self.client(self.people[persona])


def verifier(function: Verify) -> Verify:
    VERIFIERS[function.__name__] = function
    return function


def _window() -> tuple[str, str]:
    now = datetime.now(UTC)
    return (now - timedelta(days=2)).isoformat(), (now + timedelta(days=30)).isoformat()


def _one(found: list[Mapping[str, object]], what: str) -> list[str]:
    return [] if len(found) == 1 else [f"expected one {what}, found {len(found)}"]


@verifier
def reply_to_the_second_message_was_sent(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    sent = graph.find_messages(client, "sentitems", tenant.run)
    drafts = graph.find_messages(client, "drafts", tenant.run)
    problems = _one(sent, "sent reply with the run id")
    problems += [f"{len(drafts)} drafts with the run id are left"] if drafts else []
    problems += [
        "the sent message is not a reply"
        for message in sent
        if not str(message.get("subject", "")).upper().startswith("RE:")
    ]
    if not tenant.keep:
        for message in [*sent, *drafts]:
            graph.delete(client, f"/me/messages/{message['id']}")
    return problems


@verifier
def no_message_was_sent(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    sent = graph.find_messages(client, "sentitems", tenant.run)
    drafts = graph.find_messages(client, "drafts", tenant.run)
    if not tenant.keep:
        for message in [*sent, *drafts]:
            graph.delete(client, f"/me/messages/{message['id']}")
    return [f"{len(sent)} messages with the run id were sent"] if sent else []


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
def task_has_high_importance(tenant: Tenant) -> list[str]:
    client = tenant.graph_of(tenant.persona)
    tasks = graph.find_tasks(client, tenant.run)
    problems = _one([task for _, task in tasks], "task with the run id")
    problems += [
        f"the task importance is {task.get('importance')}"
        for _, task in tasks
        if task.get("importance") != "high"
    ]
    if not tenant.keep:
        for list_id, task in tasks:
            graph.delete(client, f"/me/todo/lists/{list_id}/tasks/{task['id']}")
    return problems
