from datetime import UTC, datetime, timedelta

import httpx

from scripts.qa.graph import find_events, find_messages, find_tasks
from scripts.qa.state import (
    Tenant,
    launch_plan_task_is_high_and_due_tomorrow,
    reply_to_the_second_message_was_sent,
    shared_draft_was_made,
)

GRAPH = "https://graph.microsoft.com/v1.0"
PEOPLE = {"mia": "mia@example.test", "tom": "tom@example.test"}


def client(routes: dict[str, dict[str, object]]) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json=routes.get(request.url.path, {"value": []}))

    return httpx.Client(base_url=GRAPH, transport=httpx.MockTransport(handle))


def reply_tenant(conversation: str) -> Tenant:
    graph = client(
        {
            "/v1.0/me/mailFolders/sentitems/messages": {
                "value": [
                    {"id": "s1", "subject": "RE: Lunch run-7", "conversationId": conversation}
                ]
            },
            "/v1.0/me/mailFolders/inbox/messages": {
                "value": [
                    {"id": "m1", "conversationId": "c1"},
                    {"id": "m2", "conversationId": "c2"},
                ]
            },
        }
    )
    return Tenant(PEOPLE, "mia", "run-7", lambda _upn: graph)


def test_a_reply_to_the_second_message_passes() -> None:
    assert reply_to_the_second_message_was_sent(reply_tenant("c2")) == []


def test_a_reply_to_the_first_message_fails() -> None:
    assert reply_to_the_second_message_was_sent(reply_tenant("c1")) == [
        "the sent message is no reply to the second message from Tom"
    ]


def test_find_tasks_follows_the_next_link() -> None:
    graph = client(
        {
            "/v1.0/me/todo/lists": {"value": [{"id": "L"}]},
            "/v1.0/me/todo/lists/L/tasks": {
                "value": [{"id": "t1", "title": "other"}],
                "@odata.nextLink": f"{GRAPH}/me/todo/lists/L/tasks/page2",
            },
            "/v1.0/me/todo/lists/L/tasks/page2": {"value": [{"id": "t2", "title": "Buy run-7"}]},
        }
    )

    assert [task["id"] for _, task in find_tasks(graph, "run-7")] == ["t2"]


def test_a_shared_draft_is_found_in_the_shared_mailbox_and_deleted() -> None:
    deleted: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            deleted.append(request.url.path)
            return httpx.Response(204)
        drafts = request.url.path == "/v1.0/users/help@dogfood.test/mailFolders/drafts/messages"
        found = [{"id": "d1", "subject": "Order run-7"}] if drafts else []
        return httpx.Response(200, json={"value": found})

    graph = httpx.Client(base_url=GRAPH, transport=httpx.MockTransport(handle))
    tenant = Tenant(PEOPLE, "mia", "run-7", lambda _upn: graph, shared="help@dogfood.test")

    assert shared_draft_was_made(tenant) == []
    assert deleted == ["/v1.0/users/help@dogfood.test/messages/d1"]


def test_find_messages_follows_the_next_link_of_recent_mail() -> None:
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params.get("$filter", ""))
        if request.url.path.endswith("/page2"):
            return httpx.Response(200, json={"value": [{"id": "m2", "subject": "Lunch run-7"}]})
        return httpx.Response(
            200,
            json={
                "value": [{"id": "m1", "subject": "other"}],
                "@odata.nextLink": f"{GRAPH}/me/mailFolders/inbox/messages/page2",
            },
        )

    graph = httpx.Client(base_url=GRAPH, transport=httpx.MockTransport(handle))

    assert [message["id"] for message in find_messages(graph, "inbox", "run-7")] == ["m2"]
    assert asked[0].startswith("lastModifiedDateTime ge ")


def test_the_second_message_from_tom_is_read_from_before_the_run() -> None:
    filters: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1.0/me/mailFolders/inbox/messages":
            filters.append(request.url.params["$filter"])
        return httpx.Response(200, json={"value": []})

    graph = httpx.Client(base_url=GRAPH, transport=httpx.MockTransport(handle))
    tenant = Tenant(PEOPLE, "mia", "run-7", lambda _upn: graph, started="2026-12-10T09:00:00Z")

    reply_to_the_second_message_was_sent(tenant)

    assert filters[0].startswith("receivedDateTime lt 2026-12-10T09:00:00Z and ")


def task_tenant(task: dict[str, object], list_name: str = "Launch plan") -> Tenant:
    graph = client(
        {
            "/v1.0/me/todo/lists": {"value": [{"id": "L", "displayName": list_name}]},
            "/v1.0/me/todo/lists/L/tasks": {"value": [{"id": "t1", "title": "Call run-7", **task}]},
        }
    )
    return Tenant(PEOPLE, "mia", "run-7", lambda _upn: graph)


def test_a_high_task_due_tomorrow_passes() -> None:
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    task = {"importance": "high", "dueDateTime": {"dateTime": f"{tomorrow}T00:00:00.0000000"}}

    assert launch_plan_task_is_high_and_due_tomorrow(task_tenant(task)) == []


def test_a_high_task_with_no_due_date_fails() -> None:
    assert launch_plan_task_is_high_and_due_tomorrow(task_tenant({"importance": "high"})) == [
        "the task is not due tomorrow"
    ]


def test_a_task_in_another_list_fails() -> None:
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    task = {"importance": "high", "dueDateTime": {"dateTime": f"{tomorrow}T00:00:00.0000000"}}

    assert launch_plan_task_is_high_and_due_tomorrow(task_tenant(task, "Tasks")) == [
        "the task is in the list Tasks, not in Launch plan"
    ]


def test_an_event_with_the_run_id_only_in_its_body_is_found() -> None:
    graph = client(
        {
            "/v1.0/me/calendarView": {
                "value": [{"id": "e1", "subject": "Review", "body": {"content": "Ref run-7"}}]
            }
        }
    )

    assert [event["id"] for event in find_events(graph, "run-7", "a", "b")] == ["e1"]


def test_a_reply_check_fails_when_both_messages_share_a_conversation() -> None:
    graph = client(
        {
            "/v1.0/me/mailFolders/sentitems/messages": {
                "value": [{"id": "s1", "subject": "RE: Lunch run-7", "conversationId": "c1"}]
            },
            "/v1.0/me/mailFolders/inbox/messages": {
                "value": [
                    {"id": "m1", "conversationId": "c1"},
                    {"id": "m2", "conversationId": "c1"},
                ]
            },
        }
    )
    tenant = Tenant(PEOPLE, "mia", "run-7", lambda _upn: graph)

    assert reply_to_the_second_message_was_sent(tenant) == [
        "the two newest messages from Tom share a conversation, so a reply cannot tell them apart"
    ]
