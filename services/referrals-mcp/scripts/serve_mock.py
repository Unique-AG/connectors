"""Serves the MCP as `uv run referrals-mcp` does, with the same `.env`, sign-in and tunnel, but
with a fake unique-api whose spaces answer in seconds instead of hours. A client sees the real
tools, jobs, tasks and map; only the research is made up, and its people are fictional.

    uv run poe serve-mock                         # 12 research steps, the answer after 60 s
    uv run poe serve-mock --seconds 180 --steps 30
    uv run poe serve-mock --seconds 3 --steps 1   # for a quick answer

While a chat runs, the space writes one research step after another, evenly over the answer's
time, so a client sees the job's progress ("Researching the network: 4 steps, 20 s so far.")
grow as it would for a real run.

research_network answers with the network below around the person asked about, research_lead with
one of its leads, research_news with two findings about them. As the real space does, the answer
is the skill's JSON alone, with the best ranked leads without their sources, and the result file
holds everyone with theirs. A last name of "Nobody" answers `not_found`, and of "Twins"
`needs_choice`.
"""

import argparse
from collections.abc import Callable
from datetime import date
from datetime import timedelta
import json
from pathlib import Path
import re
import time

import httpx2
from pydantic import BaseModel
from pydantic import TypeAdapter
from pydantic import ValidationError

from referrals_mcp.main import main as serve

# Matched at the end of the path: through the API gateway, UPSTREAM_API_URL adds a prefix such as
# /public/chat.
_MESSAGES = re.compile(r"/space/chat/(?P<chat_id>[^/]+)/messages$")
_CHAT = re.compile(r"/space/chat/(?P<chat_id>[^/]+)$")
_FILE = re.compile(r"/content/(?P<content_id>[^/]+)/file$")
_CLIENT_ID = "cw-mock01"
_CHECKS = ("domicile", "pep", "adverse_news", "family_office", "banking")
_JSON = TypeAdapter(dict[str, object])
# As many ranked leads as the real space's final message has room for, about.
_SHOWN = 10
# The space draws a client's result again under the same id.
_RESULT_ID = "cont_mock_result"


class _Event(BaseModel):
    event: str
    date: str
    expected: bool = False


class _Person(BaseModel):
    """One fictional person around the client, as `mock_people.json` lists them."""

    name: str
    network: str
    kind: str
    lead_type: str
    score: int | None = None
    # wealth, propensity, warmth
    scores: tuple[int, int, int] | None = None
    money_event: _Event | None = None
    came_into_money: bool = False
    location: str = "in"
    company: str = ""
    role: str = ""
    town: str = ""
    country: str = ""
    relation: str
    # The check the person fails, which disqualifies them.
    failed: str = ""


# Fictional people only: the mock never names a real person but the one asked about.
_PEOPLE = TypeAdapter(tuple[_Person, ...]).validate_json(
    (Path(__file__).parent / "mock_people.json").read_bytes()
)


def _lead(index: int, person: _Person) -> dict[str, object]:
    lead: dict[str, object] = {
        **person.model_dump(exclude={"scores", "money_event", "failed"}),
        "id": f"cn-mock{index:07d}",
        "strength": 2,
        "works_in_banking": person.failed == "banking",
        "rank": 0,
        "band": "",
        "researched": index <= 5,
        "sources": [
            {
                "title": f"Register entry of {person.company or person.name}",
                "type": "Web, register.example",
                "used": "role",
                "date": "2026-12-01",
                "url": "https://register.example/entry",
            },
            {
                "title": "Interview in Example Times",
                "type": "Web, times.example",
                "used": "warmth",
                "date": "2026-11-20",
                "url": "https://times.example/interview",
            },
        ],
    }
    if person.scores is not None:
        wealth, propensity, warmth = person.scores
        lead["scores"] = {"wealth": wealth, "propensity": propensity, "warmth": warmth}
        lead["why"] = {
            "wealth": f"Holds a large stake in {person.company or 'a family business'}.",
            "warmth": f"Known to the client since 2015: {person.relation}.",
            "interest": ""
            if person.money_event is None
            else f"Came into money: {person.money_event.event}.",
        }
    if person.money_event is not None:
        lead["money_event"] = person.money_event.model_dump()
    if person.lead_type != "family":
        lead["checks"] = {
            check: {"result": _result(person, check), "why": f"Mock {check} check."}
            for check in _CHECKS
        }
        lead["disqualified"] = [f"Failed the {person.failed} check."] if person.failed else []
    return lead


def _result(person: _Person, check: str) -> str:
    if check == person.failed:
        return "fail"
    return "open" if check == "domicile" and person.location == "unknown" else "pass"


def _people() -> list[dict[str, object]]:
    people = [_lead(index, row) for index, row in enumerate(_PEOPLE, start=1)]
    ranked = sorted(
        (lead for lead in people if lead["lead_type"] in {"qualified", "potential"}),
        key=lambda lead: -int(str(lead["score"])),
    )
    for rank, lead in enumerate(ranked, start=1):
        score = int(str(lead["score"]))
        lead["rank"] = rank
        lead["band"] = (
            "ask_first" if score >= 6 else "worth_a_look" if score >= 4 else "further_out"
        )
    return sorted(people, key=lambda lead: (int(str(lead["rank"])) or 999, str(lead["name"])))


def _client(asked: dict[str, object]) -> dict[str, object]:
    name = f"{asked.get('first_name', 'Ada')} {asked.get('last_name', 'Example')}"
    return {
        "client_id": _CLIENT_ID,
        "name": name,
        "location": asked.get("location", "Zurich"),
        "headline": "Founder, Example Widgets (mock)",
        "summary": f"{name} founded and sold Example Widgets. This network is a mock.",
    }


def _answer_json(block: dict[str, object]) -> str:
    """The final message, which the skill sends as its JSON alone."""
    return json.dumps(
        {"schema": "network-answer", "schema_version": 1, **block}, ensure_ascii=False
    )


def _news(asked: dict[str, object], client: dict[str, object]) -> str:
    """The final message of the news skill, each finding with its page."""
    name = client["name"]
    narrative = (
        f"**What stands out:** Example Widgets, which {name} founded, took in a new investor "
        "(mock).\n\n"
        "- **12 November 2026:** Sample Capital bought 20% of Example Widgets "
        "([Example Times](https://times.example/widgets)).\n"
        f"- **3 October 2026:** {name} joined the board of the Example Foundation "
        "([register entry](https://register.example/entry)).\n\n"
        "**Not found:** what Sample Capital paid."
    )
    return json.dumps(
        {
            "schema": "news-answer",
            "schema_version": 1,
            "status": "done",
            "person": {
                "id": _CLIENT_ID,
                **{key: client[key] for key in ("name", "headline", "location")},
            },
            "since": asked.get("since", (date.today() - timedelta(days=365)).isoformat()),
            "generated_at": "2026-12-15T10:00:00+00:00",
            "narrative": narrative,
        },
        ensure_ascii=False,
    )


class MockSpace:
    """unique-api's space routes, answering each question `seconds` after it was asked, after
    `steps` research steps.
    """

    def __init__(
        self, seconds: float, steps: int = 12, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._seconds: float = seconds
        self._steps: int = steps
        self._clock: Callable[[], float] = clock
        # Each chat's question: when it was asked, and the answer's text.
        self._chats: dict[str, tuple[float, str]] = {}
        self._files: dict[str, str] = {}

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._handle)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/space/chat"):
            chat_id = f"chat_mock_{len(self._chats) + 1}"
            self._chats[chat_id] = (self._clock(), "")
            return httpx2.Response(201, json={"id": chat_id, "object": "chat"})
        if request.method == "POST" and path.endswith("/space/message"):
            body = _JSON.validate_json(request.content)
            chat_id, question = str(body["chatId"]), str(body["text"])
            self._chats[chat_id] = (self._clock(), self._answer(question))
            return httpx2.Response(201, json=_message(f"{chat_id}_q", "USER", question, done=True))
        if request.method == "GET" and (listed := _MESSAGES.search(path)):
            return httpx2.Response(200, json=self._messages(listed["chat_id"]))
        if request.method == "DELETE" and (chat := _CHAT.search(path)):
            return httpx2.Response(200, json={"id": chat["chat_id"], "object": "deleted-chat"})
        if request.method == "GET" and (file := _FILE.search(path)):
            content = self._files.get(file["content_id"])
            if content is None:
                return httpx2.Response(404, json={"message": "Not found"})
            return httpx2.Response(200, text=content)
        return httpx2.Response(404, json={"message": f"The mock has no {request.method} {path}"})

    def _messages(self, chat_id: str) -> dict[str, object]:
        """The question and its turn: the research steps taken so far, evenly over the answer's
        time with the latest still open, and once the time is up the answer after all of them.
        """
        if chat_id not in self._chats:
            return {"messages": [], "totalCount": 0}
        asked_at, text = self._chats[chat_id]
        elapsed = self._clock() - asked_at
        done = elapsed >= self._seconds
        steps = (
            self._steps
            if done
            else min(self._steps, int(elapsed / self._seconds * self._steps) + 1)
        )
        question_id = f"{chat_id}_q"
        turn = [
            _segment(
                f"{chat_id}_s{index}",
                question_id,
                f"Research step {index + 1}",
                index=index,
                kind="PROCESS",
                done=done or index < steps - 1,
            )
            for index in range(steps)
        ]
        if done:
            turn.append(
                {
                    **_segment(
                        f"{chat_id}_a",
                        question_id,
                        text,
                        index=self._steps,
                        kind="ANSWER",
                        done=True,
                    ),
                    "references": [
                        {
                            "name": "Register entry",
                            "url": "https://register.example/entry",
                            "sequenceNumber": 1,
                        },
                    ],
                }
            )
        messages = [_message(question_id, "USER", "The question", done=True), *turn]
        return {"messages": messages, "totalCount": len(messages)}

    def _answer(self, question: str) -> str:
        start = question.find("{")
        try:
            asked = _JSON.validate_json(question[start:]) if start >= 0 else {}
        except ValidationError:
            asked = {}
        if "request" not in asked:
            return _answer_json({"status": "failed", "why": "The mock read no request."})
        last_name = str(asked.get("last_name", ""))
        if last_name == "Nobody":
            return _answer_json({"status": "not_found"})
        if last_name == "Twins":
            candidates = [
                {
                    "id": f"nc-mock0{n}",
                    "name": f"{asked.get('first_name', 'Ada')} Twins",
                    "headline": headline,
                    "town": town,
                    "country": "Switzerland",
                }
                for n, (headline, town) in enumerate(
                    (
                        ("Founder, Twin Widgets", "Zurich"),
                        ("Professor, Example University", "Bern"),
                    ),
                    start=1,
                )
            ]
            return _answer_json({"status": "needs_choice", "candidates": candidates})
        client = _client(asked)
        if asked["request"] == "research_news":
            return _news(asked, client)
        people = _people()
        if asked["request"] == "research_lead":
            wanted = str(asked.get("lead", ""))
            lead = next((one for one in people if wanted in {one["id"], one["name"]}), people[0])
            research = {
                "ran_at": "2026-12-15T10:00:00+00:00",
                "identity": "certain",
                "verdicts": [
                    {
                        "question": "Did they come into money?",
                        "outcome": "yes",
                        "why": "Mock register entry.",
                    }
                ],
                "pages_opened": 7,
            }
            return _answer_json(
                {
                    "status": "done",
                    "client": client,
                    "narrative": f"{lead['name']}: the mock research confirms the lead.",
                    "lead": lead,
                    "research": [research],
                }
            )
        ranked = [lead for lead in people if lead["rank"]]
        counts = {
            "people": len(people),
            "leads": sum(lead["lead_type"] != "family" for lead in people),
            "ranked": len(ranked),
            "ask_first": sum(lead["band"] == "ask_first" for lead in ranked),
            "worth_a_look": sum(lead["band"] == "worth_a_look" for lead in ranked),
            "further_out": sum(lead["band"] == "further_out" for lead in ranked),
            "disqualified": sum(lead["lead_type"] == "disqualified" for lead in people),
            "researched": sum(bool(lead["researched"]) for lead in people),
            "waiting": sum(not lead["researched"] for lead in people),
        }
        top = ", ".join(str(lead["name"]) for lead in ranked[:3])
        block: dict[str, object] = {
            "status": "done",
            "client": client,
            "counts": counts,
            "generated_at": "2026-12-15T10:00:00+00:00",
            "narrative": f"## {client['name']} (mock)\nAsk first: {top}.",
            "files": {
                "result": {
                    "path": f"clients/{_CLIENT_ID}/network-result.json",
                    "content_id": _RESULT_ID,
                }
            },
        }
        self._files[_RESULT_ID] = _answer_json({**block, "people": people})
        shown = [
            {key: value for key, value in lead.items() if key != "sources"}
            for lead in ranked[:_SHOWN]
        ]
        return _answer_json(
            {**block, "people": shown, "people_left_out": max(0, len(ranked) - _SHOWN)}
        )


def _message(message_id: str, role: str, text: str, *, done: bool) -> dict[str, object]:
    return {
        "object": "message",
        "id": message_id,
        "role": role,
        "text": text,
        "createdAt": "2026-12-15T10:00:00.000Z",
        "completedAt": "2026-12-15T10:00:00.000Z" if done else None,
        "stoppedStreamingAt": None,
        "userAbortedAt": None,
        "turnInterruptionReason": None,
        "previousMessageId": None,
        "responseTurnId": None,
        "segmentIndex": None,
        "segmentKind": None,
        "references": [],
    }


def _segment(
    message_id: str, question_id: str, text: str, *, index: int, kind: str, done: bool
) -> dict[str, object]:
    return {
        **_message(message_id, "ASSISTANT", text, done=done),
        "previousMessageId": question_id,
        "responseTurnId": question_id,
        "segmentIndex": index,
        "segmentKind": kind,
    }


class _Args(argparse.Namespace):
    seconds: float = 60
    steps: int = 12


def main() -> None:
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    _ = parser.add_argument("--seconds", type=float, default=60, help="how long each answer takes")
    _ = parser.add_argument(
        "--steps", type=int, default=12, help="how many research steps each answer takes"
    )
    args = parser.parse_args(namespace=_Args())
    serve(MockSpace(args.seconds, args.steps).transport())


if __name__ == "__main__":
    main()
