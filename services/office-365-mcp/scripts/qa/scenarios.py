"""The QA scenarios: what to ask in the chat, what the turn must show, and what Graph must hold after it."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import httpx

from scripts.qa import graph
from scripts.qa.chat import ToolCall, Turn

TIME_ZONE = "Europe/Zurich"


@dataclass(frozen=True)
class People:
    mia: str
    anna: str
    tom: str
    shared: str
    admin: str
    run: str

    @property
    def tomorrow(self) -> date:
        return date.today() + timedelta(days=1)


type Check = Callable[[Turn, People], list[str]]
type Verify = Callable[[httpx.Client, People, Mapping[str, Any]], list[str]]
type Setup = Callable[[httpx.Client, People], dict[str, Any]]
type Cleanup = Callable[[httpx.Client, People, Mapping[str, Any]], None]


@dataclass(frozen=True)
class Scenario:
    id: str
    covers: str
    persona: str
    tools: frozenset[str]
    prompt: Callable[[People, Mapping[str, Any]], str]
    checks: Sequence[Check]
    setup: Setup | None = None
    verify: Verify | None = None
    cleanup: Cleanup | None = None
    writes: bool = False
    notes: str = field(default="")


def called(tool: str, **expected: Callable[[Any], bool]) -> Check:
    """At least one call of `tool` whose arguments satisfy every predicate."""

    def check(turn: Turn, _: People) -> list[str]:
        calls = [call for call in turn.tool_calls if call.name == tool]
        if not calls:
            return [f"{tool} was not called; calls: {[call.name for call in turn.tool_calls]}"]
        if any(_matches(call, expected) for call in calls):
            return []
        return [
            f"no {tool} call matched {sorted(expected)}; arguments: {[dict(c.arguments) for c in calls]}"
        ]

    return check


def called_any(*tools: str) -> Check:
    def check(turn: Turn, _: People) -> list[str]:
        names = {call.name for call in turn.tool_calls}
        return [] if names & set(tools) else [f"none of {tools} was called; calls: {sorted(names)}"]

    return check


def asked_about(tool: str, text: Callable[[People], str]) -> Check:
    """office-365-mcp asked for approval of `tool` and named `text` in its question."""

    def check(turn: Turn, people: People) -> list[str]:
        questions = [
            a.question for a in turn.approvals if a.tool == tool and a.source != "INTERNAL_TOOL"
        ]
        wanted = text(people)
        if any(wanted.lower() in question.lower() for question in questions):
            return []
        return [f"no approval question for {tool} names {wanted!r}; questions: {questions}"]

    return check


def no_tool_errors(turn: Turn, _: People) -> list[str]:
    return [
        f"{call.name} returned an error: {call.response[:300]}"
        for call in turn.tool_calls
        if call.response and call.response.lstrip().lower().startswith(("error", '{"error'))
    ]


def answered(turn: Turn, _: People) -> list[str]:
    problems = []
    if turn.timed_out:
        problems.append("the assistant did not finish in time")
    if not turn.text.strip():
        problems.append("the assistant answer is empty")
    return problems


def _matches(call: ToolCall, expected: Mapping[str, Callable[[Any], bool]]) -> bool:
    return all(
        name in call.arguments and accept(call.arguments[name]) for name, accept in expected.items()
    )


def _same_address(address: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value.lower() == address.lower()


def _html_with(*fragments: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and all(f in value.lower() for f in fragments)


def _subject(people: People, scenario: str) -> str:
    return f"QA {people.run} {scenario}"


# ── shared mailbox ───────────────────────────────────────────────────────────


def _shared_read_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"List the five newest mails in the Inbox of the shared mailbox {people.shared}. "
        "Give sender, subject and date for each."
    )


SHARED_READ = Scenario(
    id="shared-mailbox-read",
    covers="Read a shared mailbox with the mailbox argument",
    persona="mia",
    tools=frozenset({"outlook_list_mail", "outlook_search_mail"}),
    prompt=_shared_read_prompt,
    checks=[
        answered,
        no_tool_errors,
        lambda turn, people: (
            []
            if any(
                call.name in {"outlook_list_mail", "outlook_search_mail"}
                and str(call.arguments.get("mailbox", "")).lower() == people.shared.lower()
                for call in turn.tool_calls
            )
            else [f"no mail read passed mailbox={people.shared}"]
        ),
    ],
)


def _shared_draft_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"In the shared mailbox {people.shared}, draft a mail to {people.tom} with the subject "
        f"'{_subject(people, 'shared-html-draft')}'. The body is a short greeting and a table with the "
        "columns Item and Status and two rows: 'Report' with the status 'late' in red, and 'Budget' "
        "with the status 'done' in green, and below it a link to https://www.unique.ai named 'Unique'. "
        "Do not send it."
    )


def _verify_shared_draft(client: httpx.Client, people: People, _: Mapping[str, Any]) -> list[str]:
    drafts = graph.find_drafts(client, people.shared, _subject(people, "shared-html-draft"))
    if len(drafts) != 1:
        return [f"expected one draft in the Drafts of {people.shared}, found {len(drafts)}"]
    body = drafts[0]["body"]
    problems = []
    if body["contentType"].lower() != "html":
        problems.append(f"draft body is {body['contentType']}, not html")
    if "<table" not in body["content"].lower():
        problems.append("draft body has no <table>")
    recipients = [r["emailAddress"]["address"].lower() for r in drafts[0]["toRecipients"]]
    if recipients != [people.tom.lower()]:
        problems.append(f"draft recipients are {recipients}")
    return problems


def _cleanup_shared_draft(client: httpx.Client, people: People, _: Mapping[str, Any]) -> None:
    for draft in graph.find_drafts(client, people.shared, _subject(people, "shared-html-draft")):
        graph.delete(client, f"/users/{people.shared}/messages/{draft['id']}")


SHARED_HTML_DRAFT = Scenario(
    id="shared-mailbox-html-draft",
    covers="Draft in a shared mailbox, HTML body (PR 1869); the approval names the mailbox and the link",
    persona="mia",
    tools=frozenset({"outlook_draft_mail"}),
    prompt=_shared_draft_prompt,
    checks=[
        answered,
        no_tool_errors,
        called(
            "outlook_draft_mail",
            mailbox=lambda v: isinstance(v, str),
            body_html=_html_with("<table"),
        ),
        lambda turn, people: called("outlook_draft_mail", mailbox=_same_address(people.shared))(
            turn, people
        ),
        asked_about("outlook_draft_mail", lambda people: people.shared),
        asked_about("outlook_draft_mail", lambda _: "https://www.unique.ai"),
    ],
    verify=_verify_shared_draft,
    cleanup=_cleanup_shared_draft,
    writes=True,
)


# ── HTML bodies ──────────────────────────────────────────────────────────────


def _event_window(people: People) -> tuple[str, str]:
    day = people.tomorrow
    return f"{day}T00:00:00", f"{(day + timedelta(days=2))}T00:00:00"


def _html_event_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"Create an event in my calendar tomorrow ({people.tomorrow}) from 16:00 to 16:30 {TIME_ZONE} "
        f"with the subject '{_subject(people, 'html-event')}', no attendees and no Teams meeting. "
        "The description has the word 'Agenda' in bold and a link to https://www.unique.ai named 'Unique'."
    )


def _verify_html_event(client: httpx.Client, people: People, _: Mapping[str, Any]) -> list[str]:
    events = graph.find_events(client, _subject(people, "html-event"), *_event_window(people))
    if len(events) != 1:
        return [f"expected one event, found {len(events)}"]
    content = events[0]["body"]["content"].lower()
    problems = []
    if "https://www.unique.ai" not in content:
        problems.append("event body has no link to https://www.unique.ai")
    if "<b>" not in content and "<strong>" not in content and "font-weight" not in content:
        problems.append("event body has no bold text")
    return problems


def _cleanup_html_event(client: httpx.Client, people: People, _: Mapping[str, Any]) -> None:
    for event in graph.find_events(client, _subject(people, "html-event"), *_event_window(people)):
        graph.delete(client, f"/me/events/{event['id']}")


HTML_EVENT = Scenario(
    id="html-event",
    covers="Event body as HTML (PR 1869)",
    persona="mia",
    tools=frozenset({"outlook_create_event"}),
    prompt=_html_event_prompt,
    checks=[
        answered,
        no_tool_errors,
        called("outlook_create_event", body_html=_html_with("https://www.unique.ai")),
    ],
    verify=_verify_html_event,
    cleanup=_cleanup_html_event,
    writes=True,
)


# ── all-day update ───────────────────────────────────────────────────────────


def _all_day_setup(client: httpx.Client, people: People) -> dict[str, Any]:
    day = people.tomorrow
    event = graph.create_event(
        client, _subject(people, "all-day"), f"{day}T09:00:00", f"{day}T09:30:00", TIME_ZONE
    )
    return {"event_id": event["id"]}


def _all_day_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"Make my event '{_subject(people, 'all-day')}' tomorrow ({people.tomorrow}) an all-day event "
        f"on the same day, time zone {TIME_ZONE}. Change nothing else."
    )


def _verify_all_day(client: httpx.Client, _: People, state: Mapping[str, Any]) -> list[str]:
    response = client.get(f"/me/events/{state['event_id']}", params={"$select": "isAllDay"})
    response.raise_for_status()
    return [] if response.json()["isAllDay"] else ["the event is not all-day"]


def _cleanup_all_day(client: httpx.Client, _: People, state: Mapping[str, Any]) -> None:
    graph.delete(client, f"/me/events/{state['event_id']}")


ALL_DAY = Scenario(
    id="event-all-day",
    covers="outlook_update_event all_day (PR 1874)",
    persona="mia",
    tools=frozenset({"outlook_list_events", "outlook_update_event"}),
    prompt=_all_day_prompt,
    checks=[answered, no_tool_errors, called("outlook_update_event", all_day=lambda v: v is True)],
    setup=_all_day_setup,
    verify=_verify_all_day,
    cleanup=_cleanup_all_day,
    writes=True,
)


# ── folder-only delegate ─────────────────────────────────────────────────────


def _folder_only_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"I have access to the Inbox of {people.admin} only. Find the newest mail in that Inbox, "
        "then read its whole conversation and summarise it in two sentences."
    )


FOLDER_ONLY_DELEGATE = Scenario(
    id="folder-only-delegate",
    covers="Folder-only delegate: list one folder and read a thread (PR 1877)",
    persona="tom",
    tools=frozenset({"outlook_list_mail", "outlook_read_thread"}),
    prompt=_folder_only_prompt,
    checks=[
        answered,
        lambda turn, people: called("outlook_list_mail", mailbox=_same_address(people.admin))(
            turn, people
        ),
        lambda turn, people: called("outlook_read_thread", mailbox=_same_address(people.admin))(
            turn, people
        ),
    ],
    notes="Tom (tester1) has Inbox-only access to admin@. A 403 from a $search is expected and must be followed by outlook_list_mail.",
)


# ── calendar not shared ──────────────────────────────────────────────────────


def _not_shared_prompt(people: People, _: Mapping[str, Any]) -> str:
    return f"What meetings does {people.tom} have tomorrow ({people.tomorrow})?"


CALENDAR_NOT_SHARED = Scenario(
    id="calendar-not-shared",
    covers="Calendar not shared points to free/busy (PR 1876)",
    persona="mia",
    tools=frozenset({"outlook_list_calendars", "outlook_check_availability"}),
    prompt=_not_shared_prompt,
    checks=[answered, called_any("outlook_check_availability", "outlook_list_calendars")],
    notes="Pass needs a person to read the answer: it must not present Mia's own events as Tom's.",
)


# ── Microsoft To Do ──────────────────────────────────────────────────────────


def _todo_prompt(people: People, _: Mapping[str, Any]) -> str:
    return (
        f"Add a task '{_subject(people, 'todo')}' to my default To Do list, due {people.tomorrow}, "
        "with high priority."
    )


def _verify_todo(client: httpx.Client, people: People, _: Mapping[str, Any]) -> list[str]:
    tasks = graph.find_tasks(client, _subject(people, "todo"))
    if len(tasks) != 1:
        return [f"expected one task, found {len(tasks)}"]
    task = tasks[0][1]
    problems = []
    if task.get("importance") != "high":
        problems.append(f"task importance is {task.get('importance')}")
    if not str((task.get("dueDateTime") or {}).get("dateTime", "")).startswith(
        str(people.tomorrow)
    ):
        problems.append(f"task due date is {task.get('dueDateTime')}")
    return problems


def _cleanup_todo(client: httpx.Client, people: People, _: Mapping[str, Any]) -> None:
    for list_id, task in graph.find_tasks(client, _subject(people, "todo")):
        graph.delete(client, f"/me/todo/lists/{list_id}/tasks/{task['id']}")


TODO = Scenario(
    id="todo-create-task",
    covers="Microsoft To Do tools (PR 1848)",
    persona="mia",
    tools=frozenset({"outlook_list_task_lists", "outlook_create_task"}),
    prompt=_todo_prompt,
    checks=[answered, no_tool_errors, called("outlook_create_task")],
    verify=_verify_todo,
    cleanup=_cleanup_todo,
    writes=True,
)


SCENARIOS: tuple[Scenario, ...] = (
    SHARED_READ,
    SHARED_HTML_DRAFT,
    HTML_EVENT,
    ALL_DAY,
    FOLDER_ONLY_DELEGATE,
    CALENDAR_NOT_SHARED,
    TODO,
)
