import pytest

from swiss_registry_mcp.contexts.persons import PersonEntry
from swiss_registry_mcp.contexts.persons.identity import anchor_entry
from swiss_registry_mcp.contexts.persons.identity import people
from tests.test_persons import entered


def guessed(name: str) -> PersonEntry:
    """A comma-less name as the parser splits it by position: its first word is the last name."""
    last_name, _, first_name = name.partition(" ")
    return PersonEntry(
        last_name=last_name,
        first_name=first_name,
        origin="Adorf",
        residence="Bern",
        role="gérant",
        on_board=False,
        change="entered",
        name_split_uncertain=True,
    )


@pytest.mark.parametrize(
    ("written", "last_name", "first_name", "expected"),
    [
        ("Alpha Beta Gamma", "Alpha Beta", "Gamma", ("Alpha Beta", "Gamma")),
        ("Alpha Beta Gamma Delta", "Alpha Beta", "Gamma", ("Alpha Beta", "Gamma Delta")),
        ("Alpha Beta Gamma Delta", "Alpha Beta", "Gamma Delta", ("Alpha Beta", "Gamma Delta")),
        ("Alpha Beta Gamma", "Alpha-Beta", "Gamma", ("Alpha Beta", "Gamma")),
        ("Alpha-Beta Gamma Delta", "Alpha Beta", "Gamma", ("Alpha-Beta", "Gamma Delta")),
        ("von Alpha Beta Gamma", "von Alpha Beta", "Gamma", ("von Alpha Beta", "Gamma")),
        ("de Alpha Beta Gamma", "DE ALPHA", "Beta", ("de Alpha", "Beta Gamma")),
        ("Alpha Beta Alpha", "Alpha Beta", "Alpha", ("Alpha Beta", "Alpha")),
        ("Alpha Beta Alpha", "Alpha", "Beta", ("Alpha", "Beta Alpha")),
    ],
)
def test_anchors_a_guessed_split_on_the_searched_name(
    *, written: str, last_name: str, first_name: str, expected: tuple[str, str]
) -> None:
    anchored = anchor_entry(guessed(written), last_name, first_name)

    assert (anchored.last_name, anchored.first_name) == expected
    assert not anchored.name_split_uncertain


@pytest.mark.parametrize(
    ("written", "last_name", "first_name"),
    [
        ("Delta Beta Gamma", "Alpha Beta", "Gamma"),
        ("Alpha Beta Delta", "Alpha Beta", "Gamma"),
        ("Alpha Beta Gamma", "Alpha Beta Gamma", "Delta"),
        ("Alpha Beta Gamma", "Beta", "Gamma"),
        ("Alpha Beta Gamma", "Alpha", "Gamma"),
    ],
)
def test_leaves_a_name_that_does_not_start_with_the_searched_name_guessed(
    written: str, last_name: str, first_name: str
) -> None:
    entry = guessed(written)

    assert anchor_entry(entry, last_name, first_name) == entry


def test_leaves_a_split_the_parser_is_sure_of() -> None:
    entry = guessed("Alpha Beta Gamma").model_copy(update={"name_split_uncertain": False})

    assert anchor_entry(entry, "Alpha Beta", "Gamma") == entry


def test_a_wrong_split_never_joins_two_people() -> None:
    searched = ("Muster", "Beispiel")
    wrongly_split = anchor_entry(guessed("Muster Beispiel Alpha"), *searched)
    true_surname = guessed("Muster Beispiel Alpha").model_copy(
        update={"last_name": "Muster Beispiel", "first_name": "Alpha"}
    )
    events = [
        entered("Alpha", residence="Bern", published="2015-01-01", origin="Adorf").model_copy(
            update={"entry": entry}
        )
        for entry in (wrongly_split, true_surname)
    ]

    groups, unclaimed = people(events)

    assert [{e.entry.last_name for e in group} for group in groups] == [
        {"Muster"},
        {"Muster Beispiel"},
    ]
    assert unclaimed == []
