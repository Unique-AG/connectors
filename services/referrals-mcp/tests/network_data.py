"""A fictional network as the space's skill answers it: the final message, and the result file it
names, which holds everyone with their sources.
"""

from collections.abc import Callable
import json
import time
from zoneinfo import ZoneInfo

from pydantic import JsonValue

from referrals_mcp.contexts import Handles
from referrals_mcp.contexts import NetworkSource
from tests.skill_schemas import NETWORK_ANSWER
from tests.skill_schemas import schema_errors

PERSON: dict[str, JsonValue] = {
    "first_name": "Ada",
    "last_name": "Example",
    "location": "Exampleville",
}
NAMED: dict[str, JsonValue] = {"person": {"type": "name", **PERSON}}
BY_ID = {"person": {"type": "id", "client_id": "cw-ab12cd"}}
CLIENT: dict[str, object] = {
    "client_id": "cw-ab12cd",
    "name": "Ada Example",
    "location": "Exampleville",
    "coverage_countries": ["Examplestan"],
    "headline": "Founder, Example Widgets",
    "summary": "Founded and sold Example Widgets.",
}
SOURCES: list[dict[str, object]] = [
    {"title": "Register entry", "type": "web", "used": "role", "url": "https://r.example/1"},
    {"title": "Lead notes", "type": "file", "used": "warmth", "doc": "notes.md", "url": ""},
]
LEAD: dict[str, object] = {
    "id": "cn-0123456789ab",
    "name": "Bea Sample",
    "lead_type": "qualified",
    "network": "business",
    "kind": "board",
    "relation": "board together · Example Foundation",
    "strength": 3,
    "company": "Sample Holdings",
    "role": "Chair",
    "town": "Exampleville",
    "country": "Examplestan",
    "location": "unknown",
    "score": 8,
    "scores": {"wealth": 3, "propensity": 2, "warmth": 3},
    "why": {"wealth": "Sold Sample Holdings.", "warmth": "Board since 2019.", "interest": ""},
    "money_event": {"event": "Sale of Sample Holdings", "date": "2026-05", "expected": False},
    "propensity_source": "money_event",
    "checks": {"pep": {"result": "pass", "why": "No public office."}},
    "disqualified": [],
    "came_into_money": True,
    "works_in_banking": False,
    "prospect_id": "",
    "rank": 1,
    "band": "ask_first",
    "researched": False,
    "sources": SOURCES,
}
RELATIVE: dict[str, object] = {
    "id": "cn-ba98765432dc",
    "name": "Cy Example",
    "lead_type": "family",
    "network": "family",
    "kind": "family",
    "relation": "brother",
    "sources": [
        {
            "title": "Family register",
            "type": "web",
            "url": "https://r.example/2",
            "used": "relation",
        }
    ],
}
COUNTS: dict[str, object] = {"people": 2, "leads": 1, "ranked": 1, "ask_first": 1}
NARRATIVE = "## Ada Example\nOne lead to ask first."
# The final message: the best ranked leads, without their sources.
DONE_BLOCK: dict[str, object] = {
    "schema": "network-answer",
    "schema_version": 1,
    "status": "done",
    "client": CLIENT,
    "counts": COUNTS,
    "generated_at": "2026-12-15T10:00:00+00:00",
    "narrative": NARRATIVE,
    "people": [{key: value for key, value in LEAD.items() if key != "sources"}],
    "people_left_out": 0,
    "files": {"result": {"path": "clients/cw-ab12cd/network-result.json", "content_id": "cont_1"}},
}
# The research as the space hands it to another Remy: its own format, passed on as it is.
RECORDS: list[JsonValue] = [
    {"record": "strategy", "strategy": "boards", "queries": ["Ada Example board"]},
    {"record": "person", "strategy": "boards", "person": {"entry": {"name": "Bea Sample"}}},
    {"record": "lead", "findings": {"entry": {"name": "Bea Sample"}, "verdicts": []}},
]
RESULT_FILE: dict[str, object] = {
    **DONE_BLOCK,
    "people": [LEAD, RELATIVE],
    "discovery": [{"strategy": "boards", "ran_at": "2026-12-15", "fits": True}],
    "records": RECORDS,
}
OTHER_CLIENT: dict[str, object] = {**CLIENT, "client_id": "cw-zz99zz", "name": "Zed Other"}
# The name fits two people: a new one, and one whose network was researched before.
CHOICE_BLOCK: dict[str, object] = {
    "schema": "network-answer",
    "schema_version": 1,
    "status": "needs_choice",
    "asked": PERSON,
    "candidates": [
        {"id": "nc-ab12cd", "name": "Ada Example"},
        {"id": "nc-cd34ef", "name": "Ada Example", "client_id": "cw-cd34ef"},
    ],
}
LEAD_RESEARCH: dict[str, object] = {
    "ran_at": "2026-12-15T10:00:00+00:00",
    "identity": "certain",
    "verdicts": [{"question": "Did they sell?", "outcome": "yes", "why": "Register."}],
    "pages_opened": 4,
}
LEAD_BLOCK: dict[str, object] = {
    "schema": "network-answer",
    "schema_version": 1,
    "status": "done",
    "client": CLIENT,
    "narrative": "Bea Sample sold Sample Holdings in 2026.",
    "lead": LEAD,
    "research": [LEAD_RESEARCH],
}


def fake_handles(handle_key: bytes, clock: Callable[[], float] = time.time) -> Handles:
    """The handles of a server that keeps results for two business days in Zurich."""
    return Handles(handle_key, clock, business_days=2, timezone=ZoneInfo("Europe/Zurich"))


def answer(block: dict[str, object], text: str | None = None) -> dict[str, object]:
    """A space message with the skill's JSON, which the skill's schema accepts: alone, as the
    skill sends it, or after `text` in a ```json block.
    """
    assert schema_errors(NETWORK_ANSWER, block) == []
    body = json.dumps(block) if text is None else f"{text}\n\n```json\n{json.dumps(block)}\n```"
    return {"text": body, "completedAt": "2026-12-15T10:00:00.000Z"}


def network_id(
    handle_key: bytes,
    content_id: str = "cont_1",
    client_id: str = "cw-ab12cd",
    *,
    issued_at: float | None = None,
    oauth_client: str = "",
) -> str:
    """A network id the server with `handle_key` gave the OAuth client `oauth_client`, the one
    local caller of a server without sign-in unless named, for a request made at `issued_at`, or
    now.
    """
    handles = fake_handles(handle_key)
    return handles.seal(
        NetworkSource(
            content_id=content_id,
            client_id=client_id,
            user_id="user_fake",
            client_key=handles.client_key(oauth_client),
            issued_at=time.time() if issued_at is None else issued_at,
        )
    )


def sealed_file(handle_key: bytes, network_id: str) -> tuple[str, str] | None:
    """The result file and client a network id seals for the local caller."""
    handles = fake_handles(handle_key)
    source = handles.open_network(network_id, client_key=handles.client_key(""))
    return None if source is None else (source.content_id, source.client_id)
