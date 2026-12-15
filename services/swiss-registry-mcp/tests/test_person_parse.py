from datetime import date
from typing import Literal

import pytest

from swiss_registry_mcp.contexts.persons import ArchiveCompany
from swiss_registry_mcp.contexts.persons import is_board_role
from swiss_registry_mcp.contexts.persons import LiveCompany
from swiss_registry_mcp.contexts.persons import parse_person_entries
from swiss_registry_mcp.contexts.persons import PersonEntry
from swiss_registry_mcp.contexts.persons import PersonEvent

Change = Literal["entered", "left"]


def entry(
    name: str,
    *,
    origin: str | None = None,
    residence: str | None = None,
    role: str = "",
    change: Change = "entered",
    on_board: bool = False,
) -> PersonEntry:
    last_name, first_name = name.split(", ")
    return PersonEntry(
        last_name=last_name,
        first_name=first_name,
        origin=origin,
        residence=residence,
        role=role,
        on_board=on_board,
        change=change,
    )


def old_name(name: str) -> PersonEntry:
    return entry(name, change="left")


def test_reads_an_entered_person() -> None:
    text = (
        "Example AG, in Zürich, CHE-000.000.000. Eingetragene Personen: "
        "Muster, Hans, von Musterhausen, in Zürich, Mitglied des Verwaltungsrates, mit "
        "Kollektivunterschrift zu zweien. Weitere Angaben."
    )

    assert parse_person_entries(text, "de") == [
        entry(
            "Muster, Hans",
            origin="Musterhausen",
            residence="Zürich",
            role="Mitglied des Verwaltungsrates, mit Kollektivunterschrift zu zweien",
            on_board=True,
        )
    ]


def test_reads_a_left_person_without_a_role() -> None:
    text = "Ausgeschiedene Personen und erloschene Unterschriften: "
    text += "Muster, Hans, von Musterhausen, in Zürich."

    assert parse_person_entries(text, "de") == [
        entry("Muster, Hans", origin="Musterhausen", residence="Zürich", change="left")
    ]


def test_splits_several_entries_on_semicolons_across_both_headings() -> None:
    text = (
        "Ausgeschiedene Personen: Muster, Hans, von Musterhausen, in Zürich, Präsident; "
        "Beispiel, Anna, von Bern, in Bern, Mitglied. "
        "Eingetragene Personen: Muster, Peter, von Musterhausen, in Zug, Direktor."
    )

    assert [(e.last_name, e.first_name, e.change) for e in parse_person_entries(text, "de")] == [
        ("Muster", "Hans", "left"),
        ("Beispiel", "Anna", "left"),
        ("Muster", "Peter", "entered"),
    ]


def test_a_title_abbreviation_does_not_end_the_section() -> None:
    text = "Eingetragene Personen: Muster, Hans Dr. iur., von Musterhausen, in Zürich, Präsident. "
    text += "Ende."

    [only] = parse_person_entries(text, "de")

    assert only.first_name == "Hans Dr. iur."


def test_a_bracketed_rename_leaves_the_old_name_and_enters_the_new_one() -> None:
    text = (
        "Eingetragene Personen: Muster, Anna, von Musterhausen, in Zürich, Mitglied "
        "[bisher: Beispiel, Anna, von Bern, in Bern, Mitglied]. Ende."
    )

    assert parse_person_entries(text, "de") == [
        old_name("Beispiel, Anna"),
        entry(
            "Muster, Anna",
            origin="Musterhausen",
            residence="Zürich",
            role="Mitglied",
            on_board=True,
        ),
    ]


def test_a_dot_inside_brackets_does_not_end_the_section() -> None:
    text = (
        "Eingetragene Personen: Muster, Anna, von Musterhausen, in Zürich, Mitglied "
        "[bisher: Beispiel, Anna, in Bern, Mitglied. Frau]; "
        "Muster, Hans, von Musterhausen, in Zug, Präsident. Ende."
    )

    assert [e.first_name for e in parse_person_entries(text, "de")] == ["Anna", "Anna", "Hans"]


def test_reads_french_headings_and_rename() -> None:
    text = (
        "Personne(s) inscrite(s) ou modifiée(s): Exemple, Jean, de Lausanne, à Lausanne, "
        "administrateur [précédemment: Modèle, Jean, de Genève, à Genève]; "
        "Exemple, Marie, de Lausanne, à Lausanne, directrice. "
        "Personne(s) et signature(s) radiée(s): "
        "Test, Paul, de Sion, à Sion, président du conseil d'administration."
    )

    assert parse_person_entries(text, "fr") == [
        old_name("Modèle, Jean"),
        entry(
            "Exemple, Jean",
            origin="Lausanne",
            residence="Lausanne",
            role="administrateur",
            on_board=True,
        ),
        entry("Exemple, Marie", origin="Lausanne", residence="Lausanne", role="directrice"),
        entry(
            "Test, Paul",
            origin="Sion",
            residence="Sion",
            role="président du conseil d'administration",
            change="left",
            on_board=True,
        ),
    ]


def test_reads_italian_headings() -> None:
    text = (
        "Persone iscritte: Esempio, Luca, da Lugano, a Lugano, presidente del consiglio "
        "d'amministrazione. Persone dimissionarie e firme cancellate: "
        "Prova, Mario, da Locarno, a Locarno, amministratore."
    )

    assert parse_person_entries(text, "it") == [
        entry(
            "Esempio, Luca",
            origin="Lugano",
            residence="Lugano",
            role="presidente del consiglio d'amministrazione",
            on_board=True,
        ),
        entry(
            "Prova, Mario",
            origin="Locarno",
            residence="Locarno",
            role="amministratore",
            change="left",
            on_board=True,
        ),
    ]


def test_italian_title_abbreviations_do_not_end_the_section() -> None:
    text = (
        "Persone iscritte: Esempio, avv. Luca, da Lugano, a Lugano, membro; "
        "Prova, Dott. Mario, da Locarno, a Locarno, membro [finora: Prova , Dott. Mario]."
    )

    assert parse_person_entries(text, "it") == [
        entry(
            "Esempio, avv. Luca", origin="Lugano", residence="Lugano", role="membro", on_board=True
        ),
        entry(
            "Prova, Dott. Mario",
            origin="Locarno",
            residence="Locarno",
            role="membro",
            on_board=True,
        ),
    ]


def test_a_firm_number_does_not_end_the_section() -> None:
    text = (
        "Persone iscritte: Esempio Sagl (Nr. 12345), in Prova, socia con una quota di "
        "CHF 1000.00; Finto, Aldo, da Prova, in Prova, membro."
    )

    assert parse_person_entries(text, "it") == [
        entry("Finto, Aldo", origin="Prova", residence="Prova", role="membro", on_board=True)
    ]


def test_a_nationality_keeps_its_first_letters() -> None:
    text = "Eingetragene Personen: Muster, Hans, deutscher Staatsangehöriger, in Zürich, Mitglied."

    assert parse_person_entries(text, "de")[0].origin == "deutscher Staatsangehöriger"


def test_an_auditor_firm_is_not_a_person() -> None:
    text = (
        "Ausgeschiedene Personen: Beispiel Revision AG (CHE-123.456.789), in Bern, "
        "Revisionsstelle, [bisher: Beispiel, Treuhand AG]."
    )

    assert parse_person_entries(text, "de") == []


def test_reads_the_older_heading_formats() -> None:
    text = (
        "Eingetragene Personen Neu: Muster, Hans, Heimat: Musterhausen, in Zürich, Mitglied. "
        "Eingetragene Personen Gelöscht: Beispiel, Anna, Heimat: Adorf, in Bern, Präsidentin. "
        "Eingetragene Personen Bisher: Beispiel, Anna, Heimat: Adorf, in Bern, Präsidentin."
    )

    assert parse_person_entries(text, "de") == [
        entry(
            "Muster, Hans",
            origin="Musterhausen",
            residence="Zürich",
            role="Mitglied",
            on_board=True,
        ),
        entry(
            "Beispiel, Anna",
            origin="Adorf",
            residence="Bern",
            role="Präsidentin",
            on_board=True,
            change="left",
        ),
    ]


def test_reads_an_origin_list_with_commas() -> None:
    text = "Eingetragene Personen: Muster, Hans, von Adorf, Bdorf und Cdorf, in Zürich, Mitglied."

    assert parse_person_entries(text, "de")[0].origin == "Adorf, Bdorf und Cdorf"


def test_a_title_is_not_part_of_the_first_name_or_a_rename() -> None:
    text = (
        "Eingetragene Personen: Muster, Dr. med. Hans, von Adorf, in Zürich, Mitglied "
        "[bisher: Muster, Hans]."
    )

    assert parse_person_entries(text, "de") == [
        entry("Muster, Hans", origin="Adorf", residence="Zürich", role="Mitglied", on_board=True)
    ]


def test_a_married_name_with_geb_is_one_last_name() -> None:
    text = "Eingetragene Personen: Muster geb. Beispiel, Anna, von Adorf, in Bern, Mitglied."

    assert parse_person_entries(text, "de")[0].last_name == "Muster geb. Beispiel"


def test_an_unknown_language_still_reads_the_headings() -> None:
    text = "Eingetragene Personen: Muster, Hans, von Musterhausen, in Zürich, Präsident."

    assert parse_person_entries(text, None) == parse_person_entries(text, "de") != []


def test_a_text_without_headings_has_no_entries() -> None:
    assert parse_person_entries("Muster, Hans, von Musterhausen, in Zürich, Präsident.", "de") == []


def test_an_auditor_uid_in_the_text_changes_nothing() -> None:
    people = "Eingetragene Personen: Muster, Hans, von Musterhausen, in Zürich, Präsident. "
    auditor = "Revisionsstelle: Beispiel Revision AG (CHE-000.000.000), in Zürich. "

    assert parse_person_entries(auditor + people, "de") == parse_person_entries(people, "de")


@pytest.mark.parametrize(
    "auditor",
    [
        "Beispiel Sagl, in Adorf, ufficio di revisione [finora: Beispiel Sagl, in Bdorf]",
        "Beispiel AG, in Adorf, Revisionsstelle [bisher: Beispiel AG, in Bdorf]",
        "Beispiel SA, à Adorf, organe de révision [précédemment: Beispiel SA, à Bdorf]",
    ],
)
def test_an_auditor_line_with_a_change_note_is_not_a_person(auditor: str) -> None:
    member = "Esempio, Luca, da Lugano, a Lugano, membro."
    text = f"Nuove persone iscritte o modifiche: {auditor}; {member}"

    assert [(e.last_name, e.first_name) for e in parse_person_entries(text, "it")] == [
        ("Esempio", "Luca")
    ]


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("Präsident des Verwaltungsrates", True),
        ("Vizepräsident", True),
        ("Delegierter des Verwaltungsrates", True),
        ("Mitglied des Stiftungsrates", True),
        ("Mitglied", True),
        ("Präsident der Geschäftsleitung", False),
        ("Mitglied der Geschäftsleitung", False),
        ("Direktor", False),
        ("Mitglied der Direktion", False),
        ("Mitglied des Verwaltungsrates und Vorsitzender der Geschäftsleitung", True),
        ("Präsident des Verwaltungsrates, mit Einzelunterschrift", True),
        ("membre du conseil d'administration", True),
        ("administratrice", True),
        ("présidente du conseil", True),
        ("membre du conseil de fondation", True),
        ("directeur", False),
        ("membro del consiglio d'amministrazione", True),
        ("amministratrice", True),
        ("membro del consiglio di fondazione", True),
        ("membro della direzione", False),
        ("membro", True),
        ("membre", True),
        ("administrateur et directeur", True),
        ("presidente, con firma collettiva a due", True),
        ("vice-presidente, con firma collettiva a due", True),
        ("président, avec signature collective à deux", True),
        ("vice-présidente", True),
        ("presidente della direzione", False),
        ("", False),
    ],
)
def test_names_the_board_roles(role: str, expected: bool) -> None:
    assert is_board_role(role) is expected


def test_a_person_event_tells_a_live_company_from_an_archive_search() -> None:
    person = entry("Muster, Hans", role="Präsident").model_dump()
    base = {"entry": person, "published": date(2026, 1, 5), "notice_id": "n1"}
    live_company = {"source": "live", "uid": "123456789", "name": "Example AG"}
    archive_company = {"source": "archive", "register_id": "123456789", "title": "Example AG, Bern"}

    live = PersonEvent.model_validate(base | {"language": "de", "company": live_company})
    archive = PersonEvent.model_validate(base | {"language": None, "company": archive_company})

    assert live.company == LiveCompany(uid="123456789", name="Example AG")
    assert archive.company == ArchiveCompany(register_id="123456789", title="Example AG, Bern")
    assert (live.source, archive.source) == ("live", "archive")
