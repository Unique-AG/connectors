"""Read and clean up the dogfood tenant directly, to check what a chat turn changed."""

import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

GRAPH = "https://graph.microsoft.com/v1.0"
GET_TOKEN = Path(__file__).resolve().parent.parent / "dogfood" / "get_token.py"
_PAGE = 50
_RECENT_SECONDS = 86_400


class SignInNeeded(RuntimeError):
    pass


def client_for(upn: str) -> httpx.Client:
    """A Graph client for one tester, from the cached sign-in of `record_all.sh login`."""
    done = subprocess.run(
        [sys.executable, str(GET_TOKEN), upn, "--silent"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise SignInNeeded(
            f"{upn}: no cached Graph sign-in. Run scripts/dogfood/record_all.sh login."
        )
    return httpx.Client(
        base_url=GRAPH,
        headers={
            "Authorization": f"Bearer {done.stdout.strip()}",
            "Prefer": 'outlook.body-content-type="html"',
        },
        timeout=30,
    )


def text_of(body: object) -> str:
    return str(body.get("content", "")).lower() if isinstance(body, Mapping) else ""


def _values(response: httpx.Response) -> list[dict[str, Any]]:
    response.raise_for_status()
    return response.json()["value"]


def _all_values(
    graph: httpx.Client, path: str, params: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    response = graph.get(path, params=params)
    found: list[dict[str, Any]] = []
    while True:
        response.raise_for_status()
        page = response.json()
        found += page["value"]
        link = page.get("@odata.nextLink")
        if not link:
            return found
        response = graph.get(link)


def find_messages(
    graph: httpx.Client, folder: str, tag: str, mailbox: str = ""
) -> list[dict[str, Any]]:
    root = f"/users/{mailbox}" if mailbox else "/me"
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - _RECENT_SECONDS))
    found = _all_values(
        graph,
        f"{root}/mailFolders/{folder}/messages",
        {
            "$top": str(_PAGE),
            "$filter": f"lastModifiedDateTime ge {since}",
            "$orderby": "lastModifiedDateTime desc",
            "$select": "id,subject,body,conversationId,toRecipients,ccRecipients,bccRecipients",
        },
    )
    return [m for m in found if tag in str(m.get("subject", "")) or tag in text_of(m.get("body"))]


def find_events(graph: httpx.Client, tag: str, start: str, end: str) -> list[dict[str, Any]]:
    found = _all_values(
        graph,
        "/me/calendarView",
        {
            "startDateTime": start,
            "endDateTime": end,
            "$top": "200",
            "$select": "id,subject,body,isAllDay,start,end",
        },
    )
    return [
        event
        for event in found
        if tag in str(event.get("subject", "")) or tag in text_of(event.get("body"))
    ]


def find_tasks(graph: httpx.Client, tag: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    found = []
    for task_list in _all_values(graph, "/me/todo/lists"):
        tasks = _all_values(graph, f"/me/todo/lists/{task_list['id']}/tasks")
        found += [(task_list, task) for task in tasks if tag in str(task.get("title", ""))]
    return found


def newest_from(
    graph: httpx.Client, address: str, count: int, before: str = ""
) -> list[dict[str, Any]]:
    received = (
        f"receivedDateTime lt {before}" if before else "receivedDateTime ge 1900-01-01T00:00:00Z"
    )
    return _values(
        graph.get(
            "/me/mailFolders/inbox/messages",
            params={
                "$top": str(count),
                "$orderby": "receivedDateTime desc",
                "$filter": f"{received} and from/emailAddress/address eq '{address}'",
                "$select": "id,conversationId",
            },
        )
    )


def unread_count(graph: httpx.Client) -> int:
    response = graph.get("/me/mailFolders/inbox", params={"$select": "unreadItemCount"})
    response.raise_for_status()
    return int(response.json()["unreadItemCount"])


def recent_sent_subjects(graph: httpx.Client, count: int = 10) -> list[str]:
    found = _values(
        graph.get(
            "/me/mailFolders/sentitems/messages",
            params={"$top": str(count), "$orderby": "sentDateTime desc", "$select": "subject"},
        )
    )
    return [str(message["subject"]) for message in found]


def delete(graph: httpx.Client, path: str) -> None:
    response = graph.delete(path)
    if response.status_code not in (204, 404):
        response.raise_for_status()
