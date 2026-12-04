"""Read and clean up the dogfood tenant directly, to check what a chat turn changed."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

GRAPH = "https://graph.microsoft.com/v1.0"
GET_TOKEN = Path(__file__).resolve().parent.parent / "dogfood" / "get_token.py"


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


def find_drafts(graph: httpx.Client, mailbox: str, subject: str) -> list[dict[str, Any]]:
    response = graph.get(
        f"/users/{mailbox}/mailFolders/drafts/messages",
        params={
            "$filter": f"subject eq '{subject}'",
            "$select": "id,subject,body,toRecipients,from",
        },
    )
    response.raise_for_status()
    return response.json()["value"]


def find_events(graph: httpx.Client, subject: str, start: str, end: str) -> list[dict[str, Any]]:
    response = graph.get(
        "/me/calendarView",
        params={
            "startDateTime": start,
            "endDateTime": end,
            "$filter": f"subject eq '{subject}'",
            "$select": "id,subject,body,isAllDay,start,end",
        },
    )
    response.raise_for_status()
    return response.json()["value"]


def create_event(
    graph: httpx.Client, subject: str, start: str, end: str, time_zone: str
) -> dict[str, Any]:
    response = graph.post(
        "/me/events",
        json={
            "subject": subject,
            "start": {"dateTime": start, "timeZone": time_zone},
            "end": {"dateTime": end, "timeZone": time_zone},
        },
    )
    response.raise_for_status()
    return response.json()


def find_tasks(graph: httpx.Client, title: str) -> list[tuple[str, dict[str, Any]]]:
    lists = graph.get("/me/todo/lists")
    lists.raise_for_status()
    found = []
    for task_list in lists.json()["value"]:
        tasks = graph.get(
            f"/me/todo/lists/{task_list['id']}/tasks", params={"$filter": f"title eq '{title}'"}
        )
        tasks.raise_for_status()
        found.extend((task_list["id"], task) for task in tasks.json()["value"])
    return found


def delete(graph: httpx.Client, path: str) -> None:
    response = graph.delete(path)
    if response.status_code not in (204, 404):
        response.raise_for_status()
