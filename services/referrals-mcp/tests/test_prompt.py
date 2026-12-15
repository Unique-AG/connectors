from fastmcp import Client
from pydantic import ValidationError
import pytest

from referrals_mcp.contexts import ReportSettings
from referrals_mcp.contexts import Subject
from referrals_mcp.contexts.reports.prompt import build_prompt
from referrals_mcp.contexts.reports.prompt import check_prompt
from referrals_mcp.contexts.reports.prompt import RESEARCH_PERSON_PROMPT
from referrals_mcp.upstream import UpstreamSettings
from tests.offline_server import build_server
from tests.offline_server import fake_report_settings
from tests.offline_server import FakeSpace

ADA = Subject(first_name="Ada", last_name="Example", location="Exampleville")
OVERRIDE = "Research {first_name} {last_name}\nof {location}, and answer in {{json}}."


def test_accepts_the_built_in_prompt() -> None:
    assert check_prompt(RESEARCH_PERSON_PROMPT) == RESEARCH_PERSON_PROMPT


def test_names_the_person_in_the_built_in_prompt() -> None:
    prompt = build_prompt(RESEARCH_PERSON_PROMPT, ADA)

    assert "Full legal name: Ada Example." in prompt
    assert "Location: Exampleville." in prompt


def test_fills_a_template_and_keeps_its_doubled_braces_as_one() -> None:
    assert build_prompt(check_prompt(OVERRIDE), ADA) == (
        "Research Ada Example\nof Exampleville, and answer in {json}."
    )


@pytest.mark.parametrize(
    "template",
    [
        pytest.param("Research {first_name} {last_name}.", id="a field left out"),
        pytest.param("{first_name} {last_name} {location} {age}", id="an unknown field"),
        pytest.param("{first_name.__class__} {last_name} {location}", id="an attribute"),
        pytest.param("{first_name[0]} {last_name} {location}", id="an index"),
        pytest.param("{first_name!r} {last_name} {location}", id="a conversion"),
        pytest.param("{first_name:>20} {last_name} {location}", id="a format spec"),
        pytest.param("{} {first_name} {last_name} {location}", id="a positional field"),
        pytest.param("{first_name} {last_name} {location} {", id="a single open brace"),
        pytest.param("{first_name} {last_name} {location} }", id="a single close brace"),
        pytest.param("", id="an empty prompt"),
    ],
)
def test_refuses_a_template_that_does_not_name_exactly_the_three_fields(template: str) -> None:
    with pytest.raises(ValueError, match="prompt|brace|Single"):
        _ = check_prompt(template)


def test_reads_the_override_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPORTS_PROMPT", OVERRIDE)

    settings = ReportSettings(space_id="space_1", _env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.prompt == OVERRIDE


def test_keeps_the_built_in_prompt_without_an_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REPORTS_PROMPT", raising=False)

    settings = ReportSettings(space_id="space_1", _env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.prompt == RESEARCH_PERSON_PROMPT


def test_refuses_to_start_with_an_override_that_misses_a_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPORTS_PROMPT", "Research {first_name}.")

    with pytest.raises(ValidationError, match="has to name each of"):
        _ = ReportSettings(space_id="space_1", _env_file=None)  # pyright: ignore[reportCallIssue]


async def test_sends_the_overriding_prompt_to_the_space(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> None:
    settings = fake_report_settings().model_copy(update={"prompt": OVERRIDE})
    server = build_server(upstream_settings, settings, space.transport())

    async with Client(server) as client:
        _ = await client.call_tool(
            "research_person",
            {"first_name": "Ada", "last_name": "Example", "location": "Exampleville"},
        )

    [message] = space.bodies("/space/message")
    assert message["text"] == "Research Ada Example\nof Exampleville, and answer in {json}."
