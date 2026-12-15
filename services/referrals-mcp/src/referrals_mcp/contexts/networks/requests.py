from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from referrals_mcp.contexts.prompt_templates import check_template
from referrals_mcp.contexts.subjects import Subject

# The network research space's skill reads the request from the lines `{request}` stands for.
NETWORK_PROMPT = "Use the remy-referral-network-research skill.\n{request}"


def build_request(template: str, request: NetworkRequest) -> str:
    """`template` with the request's lines in place of `{request}`. `check_network_prompt` has
    accepted it.
    """
    return template.format(request="\n".join(_lines(request)))


def check_network_prompt(template: str) -> str:
    """Accepts a template that names `{request}` at least once and nothing else in braces."""
    return check_template(template, frozenset({"request"}))


def _lines(request: NetworkRequest) -> list[str]:
    """The request as the skill reads it: one `Label: value` a line, optional ones left out."""
    lines = [f"Request: {request.kind}"]
    if isinstance(request.client, Subject):
        lines += [
            f"First name: {request.client.first_name}",
            f"Last name: {request.client.last_name}",
            f"Location: {request.client.location}",
        ]
    else:
        lines.append(f"Client: {request.client}")
    if isinstance(request, ResearchNetwork):
        if request.coverage:
            lines.append(f"Coverage: {', '.join(request.coverage)}")
        if request.leads is not None:
            lines.append(f"Leads: {request.leads}")
        if request.minutes is not None:
            lines.append(f"Minutes: {request.minutes}")
    if isinstance(request, ResearchLead):
        lines.append(f"Lead: {request.lead}")
        if request.focus:
            lines.append(f"Focus: {request.focus}")
    return lines


class _Request(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class ResearchNetwork(_Request):
    """Find out who is meant, then research the network around them."""

    kind: Literal["research_network"] = "research_network"
    client: Subject | str = Field(description="The person by name and place, or an id.")
    coverage: tuple[str, ...] = ()
    leads: int | None = None
    minutes: int | None = None


class GetNetwork(_Request):
    """The result on file; the research runs when there is none."""

    kind: Literal["get_network"] = "get_network"
    client: Subject | str = Field(description="The person by name and place, or an id.")


class ResearchLead(_Request):
    """Research one lead of a client further."""

    kind: Literal["research_lead"] = "research_lead"
    client: str = Field(description="The client's id.")
    lead: str = Field(min_length=1, description="The lead's id or name.")
    focus: str | None = None


type NetworkRequest = ResearchNetwork | GetNetwork | ResearchLead
