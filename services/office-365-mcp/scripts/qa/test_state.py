import httpx

from scripts.qa.graph import find_tasks
from scripts.qa.state import Tenant, reply_to_the_second_message_was_sent, shared_draft_was_made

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
