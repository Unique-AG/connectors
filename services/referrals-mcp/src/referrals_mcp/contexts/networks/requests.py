import json
from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from referrals_mcp.contexts.prompt_templates import check_template
from referrals_mcp.contexts.subjects import Subject

# The network space's skill reads the request from the JSON object in place of `{request}`.
NETWORK_PROMPT = "Use the remy-referral-network-research skill.\n{request}"


def build_request(template: str, request: NetworkRequest) -> str:
    """`template` with the request's JSON object in place of `{request}`. `check_network_prompt`
    has accepted it.
    """
    return template.format(request=json.dumps(_fields(request), ensure_ascii=False))


def check_network_prompt(template: str) -> str:
    """Accepts a template that names `{request}` at least once and nothing else in braces."""
    return check_template(template, frozenset({"request"}))


def _fields(request: NetworkRequest) -> dict[str, str | int | list[str]]:
    """The request as the skill reads it, optional fields left out."""
    fields: dict[str, str | int | list[str]] = {"request": request.kind}
    if isinstance(request.client, Subject):
        fields |= {
            "first_name": request.client.first_name,
            "last_name": request.client.last_name,
            "location": request.client.location,
        }
    else:
        fields["client"] = request.client
    if isinstance(request, ResearchNetwork):
        if request.coverage:
            fields["coverage"] = list(request.coverage)
        if request.leads is not None:
            fields["leads"] = request.leads
        if request.minutes is not None:
            fields["minutes"] = request.minutes
    if isinstance(request, ResearchLead):
        fields["lead"] = request.lead
        if request.focus:
            fields["focus"] = request.focus
    return fields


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


class NetworkSource(_Request):
    """What a network id seals: the result file a finished network keeps in the knowledge base,
    and the client it must be about, since the run user may read the files of other clients.
    """

    content_id: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    # The pool user the file is read as, and the opaque key of the OAuth client it is for.
    user_id: str = Field(min_length=1)
    client_key: str = Field(min_length=1)
    # When the request that found the network was first made, which its id expires after.
    issued_at: float
    # When the space drew the file, so a file a later research drew again under the same id is
    # told apart. None when the answer did not say, or in an id sealed before it was kept.
    generated_at: str | None = None
    # For a lead's research, whose answer names no file: the latest the file may have been drawn,
    # in seconds since the epoch, so a file drawn after the lead's is told apart.
    drawn_by: float | None = None


class ResearchLead(_Request):
    """Research one lead of a client's network further."""

    kind: Literal["research_lead"] = "research_lead"
    network: NetworkSource
    lead: str = Field(min_length=1, description="The lead's id or name.")
    focus: str | None = None

    @property
    def client(self) -> str:
        return self.network.client_id


type NetworkRequest = ResearchNetwork | GetNetwork | ResearchLead
