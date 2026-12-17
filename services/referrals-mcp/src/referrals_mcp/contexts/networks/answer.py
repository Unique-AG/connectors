"""The answer of the network research space, and what of it a caller gets.

Every answer ends with one ```json block in the skill's `network-answer` shape, or is that JSON
alone, without the fence, as the space sometimes answers. The models read it leniently, ignoring
keys they do not show, so a field the skill adds later breaks nothing.
"""

import re
from typing import cast, ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError

from referrals_mcp.contexts.space_chat import SpaceAnswerError

_BLOCK = re.compile(r"```json[ \t]*\n(.*?)\n[ \t]*```", re.DOTALL)


def read_answer(text: str) -> SpaceNetworkAnswer | None:
    """The answer's JSON, or None when it has none the models can read."""
    block = _json(text)
    if block is None:
        return None
    try:
        return SpaceNetworkAnswer.model_validate_json(block)
    except ValidationError:
        return None


def follow_up(text: str) -> str | None:
    """What to send when the answer has no ```json block, else None. A long run sometimes ends
    on a step rather than on its answer.

    A block the models cannot read is no such step: the space answered without the skill, most
    often because the skill is not installed, and asking again gets the same answer.
    """
    if _json(text) is None:
        return (
            "Continue the request where you stopped, and end with the answer the skill "
            "describes, its JSON block last."
        )
    if read_answer(text) is None:
        raise SpaceAnswerError(
            "The space answered without its network research skill. Check that the skill is "
            "installed in the space."
        )
    return None


def prose(text: str) -> str:
    """The answer's text for a reader: everything but its JSON."""
    if _bare(text):
        return ""
    return _BLOCK.sub("", text).strip()


def _json(text: str) -> str | None:
    """The answer's last ```json block, else the whole answer when it is JSON without a fence."""
    # One group in the pattern, so each match is the block's text.
    blocks = cast(list[str], _BLOCK.findall(text))
    if blocks:
        return blocks[-1]
    return text.strip() if _bare(text) else None


def _bare(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("{") and stripped.endswith("}")


class _Read(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore", frozen=True)


class Candidate(_Read):
    """One person the name could mean."""

    id: str = Field(
        description="Their id, to choose them as the next step says: `nc-…` for a person the "
        "name could mean, `cn-…` for a lead of a network."
    )
    name: str = Field(description="Their full name.")
    headline: str = Field(default="", description="Role and organisation, one line.")
    summary: str = Field(default="", description="Who this is, career first.")
    town: str = Field(default="", description="Where they are based.")
    country: str = Field(default="", description="The country they are based in.")
    career: list[str] = Field(
        default=[], description="Facts about them, one sentence each, to tell them apart."
    )
    evidence: list[str] = Field(default=[], description="Pages that show this person.")
    client_id: str = Field(
        default="",
        description="Their `cw-…` id when the network around them was researched before; "
        "empty otherwise.",
    )


class NetworkClient(_Read):
    """The person the network is researched around."""

    client_id: str = Field(description="Their id for later requests: `cw-…`.")
    name: str = Field(description="Their full name.")
    location: str = Field(default="", description="Where they are based.")
    coverage_countries: list[str] = Field(
        default=[], description="The countries a lead must live in to pass the domicile check."
    )
    headline: str = Field(default="", description="Role and organisation, one line.")
    summary: str = Field(default="", description="Who this is, career first.")


class NetworkCounts(_Read):
    """How many people the network holds, by where they stand."""

    people: int = Field(default=0, description="Everyone found around the client.")
    leads: int = Field(default=0, description="People who are not family.")
    ranked: int = Field(default=0, description="Leads with a rank.")
    ask_first: int = Field(default=0, description="Ranked leads in the `ask_first` band.")
    worth_a_look: int = Field(default=0, description="Ranked leads in the `worth_a_look` band.")
    further_out: int = Field(default=0, description="Ranked leads in the `further_out` band.")
    disqualified: int = Field(default=0, description="Leads a failed check rules out.")
    researched: int = Field(default=0, description="Leads a research run has looked at.")
    waiting: int = Field(default=0, description="Leads no research run has looked at yet.")


class LeadScores(_Read):
    """The parts the lead's score adds up from."""

    wealth: int = Field(description="0 to 3.")
    propensity: int = Field(description="How likely they are to move money now.")
    warmth: int = Field(description="0 to 3: how close and how recent the tie is.")


class LeadWhy(_Read):
    """What each part of the score rests on, one line each."""

    wealth: str = Field(default="", description="Why the wealth score.")
    warmth: str = Field(default="", description="The tie, with the years it began and was active.")
    interest: str = Field(default="", description="The money event or the interest in a new bank.")


class MoneyEvent(_Read):
    """The event the lead's propensity is read from."""

    event: str = Field(description="What happened or will happen, e.g. the sale of a company.")
    date: str = Field(default="", description="A day, a month or a year; empty when unknown.")
    expected: bool = Field(default=False, description="It has not happened yet.")


class LeadCheck(_Read):
    """One check that may rule the lead out."""

    result: str = Field(description="`pass`, `fail` or `open`.")
    why: str = Field(default="", description="What the result rests on.")


class LeadSource(_Read):
    """What a fact of the lead's row rests on, as the research recorded it."""

    title: str = Field(description="What the source is or says.")
    type: str = Field(default="", description="The kind of source, as the research named it.")
    used: str = Field(default="", description="Which part of the row it was used for.")
    date: str = Field(default="", description="The day the source is of, when it has one.")
    doc: str = Field(
        default="", description="A file in the research's knowledge base, for a source kept there."
    )
    url: str = Field(default="", description="The public page an outside source is.")


class LeadRow(_Read):
    """One person around the client, without the sources their row rests on."""

    id: str = Field(description="The lead's id, for research_lead: `cn-…`.")
    name: str = Field(description="Their full name.")
    rank: int = Field(default=0, description="1 is the best lead; 0 when unranked.")
    band: str = Field(
        default="",
        description="`ask_first`, `worth_a_look` or `further_out`; empty when unranked.",
    )
    lead_type: str = Field(
        default="",
        description=(
            "`qualified`: every check passed. `potential`: none failed, some open. "
            "`disqualified`: a check failed. `family`: a relative, shown for context only."
        ),
    )
    relation: str = Field(default="", description="How they know the client, then where.")
    network: str = Field(default="", description="The kind of network the tie belongs to.")
    kind: str = Field(default="", description="The tie, finer: board, acquisition, alumni…")
    strength: int = Field(default=2, description="How close the tie is, 1 to 3.")
    company: str = Field(default="", description="Where they work.")
    role: str = Field(default="", description="What they do there.")
    town: str = Field(default="", description="Where they live.")
    country: str = Field(default="", description="The country they live in.")
    location: str = Field(
        default="in",
        description="The domicile check: `in` when it passed, `out` when it failed, `unknown` "
        "while it is open.",
    )
    score: int | None = Field(default=None, description="Their priority, 0 to 9; null for family.")
    scores: LeadScores | None = None
    why: LeadWhy | None = None
    money_event: MoneyEvent | None = None
    checks: dict[str, LeadCheck] = Field(
        default={},
        description=("By name: `domicile`, `pep`, `adverse_news`, `family_office` and `banking`."),
    )
    disqualified: list[str] = Field(default=[], description="One reason per failed check.")
    came_into_money: bool = Field(
        default=False,
        description="The money event came in the last 12 months, or is due within three months.",
    )
    works_in_banking: bool = Field(
        default=False, description="They work in banking or wealth management."
    )
    researched: bool = Field(default=False, description="A research run has looked at them.")


class Lead(LeadRow):
    """One person around the client, with the sources their row rests on."""

    sources: list[LeadSource] = Field(default=[], description="What their row rests on.")


class Verdict(_Read):
    """One question a lead's research answered."""

    question: str = Field(description="What was asked.")
    outcome: str = Field(description="What the research found.")
    why: str = Field(default="", description="What the outcome rests on.")


class LeadResearch(_Read):
    """One research run on a lead."""

    ran_at: str = Field(default="", description="When it ran, ISO 8601.")
    identity: str = Field(default="", description="How sure the run is it found the person.")
    conflict: str = Field(default="", description="What contradicts the lead's row, if anything.")
    verdicts: list[Verdict] = Field(default=[], description="The questions it answered.")
    pages_opened: int = Field(default=0, description="How many pages it read.")


class _File(_Read):
    content_id: str


class SpaceNetworkAnswer(_Read):
    """The JSON block the space ends an answer with, and the result file it points to."""

    status: Literal["needs_choice", "not_found", "done", "partial", "failed"]
    why: str = ""
    candidates: list[Candidate] = []
    client: NetworkClient | None = None
    generated_at: str = ""
    narrative: str = ""
    counts: NetworkCounts | None = None
    # The best ranked leads that fit in the final message, which leaves out their sources.
    people: list[LeadRow] = []
    people_left_out: int = 0
    lead: Lead | None = None
    research: list[LeadResearch] = []
    files: dict[str, _File] = {}


class NetworkResult(BaseModel):
    """What the network research answered. Which parts are filled goes by the status and the
    request: a network has `leads`, a lead request `lead`.
    """

    status: Literal["needs_choice", "not_found", "done", "partial"] = Field(
        description=(
            "`needs_choice`: the name fits several people, see candidates. `not_found`: nobody "
            "fits. `done`: the research finished. `partial`: it stopped before covering "
            "everyone, for example at its time limit."
        )
    )
    narrative: str = Field(
        description="The answer for a reader, in Markdown: for a network, who the client is, "
        "what was researched and the ranked leads with a reason for each; for a lead, what the "
        "research found."
    )
    candidates: list[Candidate] = Field(description="With `needs_choice`: who the name could mean.")
    client: NetworkClient | None = Field(description="The person the research runs around.")
    counts: NetworkCounts | None = Field(description="How many people the network holds.")
    generated_at: str = Field(description="When the result was drawn, ISO 8601.")
    leads: list[LeadRow] = Field(
        description="For a network: its best ranked leads by rank, without their sources. "
        "get_network_people gives the rest, best first, a page at a time, get_lead_details one "
        "lead with its sources."
    )
    people_left_out: int = Field(
        description="For a network: how many ranked leads `leads` has no room for."
    )
    lead: Lead | None = Field(description="For research_lead: the lead, with its sources.")
    research: list[LeadResearch] = Field(description="For research_lead: the runs on the lead.")
    network_id: str | None = Field(
        description="The network's id: show_network, get_network_people, get_lead_details and "
        "research_lead take it. Null when there is no network on file, as without a result."
    )
