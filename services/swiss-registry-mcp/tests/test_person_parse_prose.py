from datetime import date

import pytest

from swiss_registry_mcp.contexts.persons import LiveCompany
from swiss_registry_mcp.contexts.persons import parse_person_entries
from swiss_registry_mcp.contexts.persons import parse_prose
from swiss_registry_mcp.contexts.persons import PersonEntry
from swiss_registry_mcp.contexts.persons.notices import ReadNotice
from swiss_registry_mcp.contexts.persons.passages import unparsed_passages
from swiss_registry_mcp.upstream import NoticeLanguage

HEAD_FR = "Exemple SA, à Lausanne, CHE-000.000.000 (FOSC du 01.01.2020, p. 0/1)."
HEAD_IT = "Esempio SA, in Lugano, CHE-000.000.000 (FUSC del 01.01.2020, p. 0/1)."


def read(text: str, language: NoticeLanguage | None) -> list[tuple[str, str, str]]:
    return [(e.change, e.last_name, e.first_name) for e in parse_person_entries(text, language)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Exemple Jean n'est plus administrateur; ses pouvoirs sont radiés.",
            [("left", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean et Modèle Anne Claire ne sont plus gérants; leurs pouvoirs sont radiés.",
            [("left", "Exemple", "Jean"), ("left", "Modèle", "Anne Claire")],
        ),
        ("La signature de Exemple Jean est radiée.", [("left", "Exemple", "Jean")]),
        ("La procuration de Exemple Jean est éteinte.", [("left", "Exemple", "Jean")]),
        (
            "Exemple Jean, décédé, n'est plus associé ni gérant; ses pouvoirs sont radiés.",
            [("left", "Exemple", "Jean")],
        ),
        (
            "Signature collective à deux a été conférée à Exemple Jean, de Lausanne, à Pully, "
            "FRA, directeur.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Nouveaux gérants: Exemple Jean, de et à Morges, avec signature individuelle, "
            "et Modèle Anne, de France, à Genève.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Nouvel administrateur avec signature individuelle: Exemple Jean, de Rolle, à Gland, "
            "président.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Personne radiée: Exemple Jean, administrateur, signature collective à deux.",
            [("left", "Exemple", "Jean")],
        ),
        (
            "Personnes inscrites modifiées: Exemple Jean, administrateur, signature individuelle, "
            "maintenant à Fribourg; Modèle Anne associée, 100 parts de CHF 100, gérante.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Titulaire: Exemple Jean, de Genève, à Carouge GE avec signature individuelle.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Associés: Exemple Jean, de France, à Genève, pour 40 parts de CHF 100, Modèle Anne, "
            "de et à Lausanne, pour 60 parts de CHF 100, et Autre Paul, de Rolle, à Nyon, pour "
            "10 parts de CHF 100.",
            [
                ("entered", "Exemple", "Jean"),
                ("entered", "Modèle", "Anne"),
                ("entered", "Autre", "Paul"),
            ],
        ),
        (
            "Exemple Jean, de Lausanne, à Pully, est nommé gérant avec signature individuelle.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean, de et à Lausanne, président, Modèle Anne, de Rolle, à Nyon, et Autre "
            "Paul, de Gland, à Gland, sont membres du comité.",
            [
                ("entered", "Exemple", "Jean"),
                ("entered", "Modèle", "Anne"),
                ("entered", "Autre", "Paul"),
            ],
        ),
        (
            "Signature collective à deux de Exemple Jean, de France, à Zürich, directeur.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean, nommé président des gérants, continue de signer individuellement.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "L'associé gérant Exemple Jean, signe désormais collectivement à deux.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean est nommé secrétaire et Modèle Anne trésorière.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        ("Exemple Jean est maintenant à Bassins.", [("entered", "Exemple", "Jean")]),
        (
            "Exemple Jean détient désormais 50 parts par suite de cession de 50 parts de CHF 100 "
            "à Modèle Anne, de et à Gland, nouvelle associée.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
    ],
)
def test_reads_french_prose(body: str, expected: list[tuple[str, str, str]]) -> None:
    assert read(f"{HEAD_FR} {body}", "fr") == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Esempio Marco non è più amministratore; i suoi poteri sono cancellati.",
            [("left", "Esempio", "Marco")],
        ),
        ("La firma di Esempio Marco è cancellata.", [("left", "Esempio", "Marco")]),
        (
            "Nuovo gerente: Esempio Marco, da Lugano, in Lugano, con firma individuale.",
            [("entered", "Esempio", "Marco")],
        ),
        (
            "Titolare: Esempio Marco, da Lugano, in Massagno con firma individuale.",
            [("entered", "Esempio", "Marco")],
        ),
    ],
)
def test_reads_italian_prose(body: str, expected: list[tuple[str, str, str]]) -> None:
    assert read(f"{HEAD_IT} {body}", "it") == expected


def test_the_italian_signature_clause_ends_the_residence() -> None:
    text = f"{HEAD_IT} Titolare: Esempio Marco, da Lugano, in Massagno con firma individuale."

    (entry,) = parse_person_entries(text, "it")

    assert (entry.residence, entry.role) == ("Massagno", "con firma individuale")


def test_two_people_of_one_name_in_one_notice_stay_two_and_a_bare_repeat_does_not_add_one() -> None:
    text = (
        "Nouveaux administrateurs: Exemple Jean, de Rolle, à Gland, et Exemple Jean, de Nyon, à "
        "Morges, avec signature collective à deux. Exemple Jean n'est plus président."
    )

    entries = parse_prose.prose_entries(text, "fr")

    assert [(e.origin, e.residence) for e in entries] == [("Rolle", "Gland"), ("Nyon", "Morges")]


def test_a_presidency_that_ended_keeps_the_seat_but_not_the_role() -> None:
    (entry,) = parse_person_entries(f"{HEAD_FR} Exemple Anne n'est plus présidente.", "fr")

    assert (entry.change, entry.role, entry.on_board) == ("entered", "", True)


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        (
            f"{HEAD_FR} Nouvel administrateur: Exemple Jean, de Rolle, à Gland, avec signature "
            "individuelle.",
            "fr",
            ("administrateur, avec signature individuelle", True),
        ),
        (
            f"{HEAD_FR} Nouveau gérant: Exemple Jean, de Rolle, à Gland, avec signature "
            "individuelle.",
            "fr",
            ("gérant, avec signature individuelle", False),
        ),
        (
            f"{HEAD_IT} Nuovo gerente: Esempio Marco, da Lugano, in Lugano, con firma individuale.",
            "it",
            ("gerente, con firma individuale", False),
        ),
        (
            f"{HEAD_FR} Nouvel administrateur: Exemple Jean, de Rolle, à Gland.",
            "fr",
            ("administrateur", True),
        ),
        (f"{HEAD_FR} Nouveau gérant: Exemple Jean, de Rolle, à Gland.", "fr", ("gérant", False)),
    ],
)
def test_an_appointment_heading_gives_the_role_a_signature_clause_leaves_out(
    text: str, language: NoticeLanguage, expected: tuple[str, bool]
) -> None:
    (entry,) = parse_person_entries(text, language)

    assert (entry.role, entry.on_board) == expected


def test_reads_the_origin_residence_and_role_of_a_prose_entry() -> None:
    text = (
        f"{HEAD_FR} Titulaire: Exemple Jean, de Genève, à Carouge GE avec signature individuelle."
    )

    assert parse_person_entries(text, "fr") == [
        PersonEntry(
            last_name="Exemple",
            first_name="Jean",
            origin="Genève",
            residence="Carouge GE",
            role="avec signature individuelle",
            on_board=False,
            change="entered",
        )
    ]


def board_flags(text: str, language: NoticeLanguage) -> list[tuple[str, bool]]:
    return [(e.last_name, e.on_board) for e in parse_person_entries(text, language)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Administration: Exemple Jean, de et à Genève, avec signature individuelle.",
            [("Exemple", True)],
        ),
        (
            "Administration: Exemple Jean, de Genève, à Lausanne, président, et Modèle Anne, "
            "de et à Genève, tous deux avec signature collective à deux.",
            [("Exemple", True), ("Modèle", True)],
        ),
        (
            "Administration: Exemple Jean, de et à Genève, directeur, avec signature individuelle.",
            [("Exemple", False)],
        ),
        (
            "Gérant: Exemple Jean, de et à Genève, avec signature individuelle.",
            [("Exemple", False)],
        ),
    ],
)
def test_reads_a_person_listed_under_administration_as_a_board_member(
    body: str, expected: list[tuple[str, bool]]
) -> None:
    assert board_flags(f"{HEAD_FR} {body}", "fr") == expected


def test_reads_a_person_listed_under_amministrazione_as_a_board_member() -> None:
    text = f"{HEAD_IT} Amministrazione: Esempio Marco, da Lugano, in Lugano, con firma individuale."

    assert board_flags(text, "it") == [("Esempio", True)]


def test_reads_the_shared_origin_and_residence_of_de_et_a() -> None:
    text = f"{HEAD_FR} Nouveau gérant: Exemple Jean, de et à Morges, avec signature individuelle."

    (entry,) = parse_person_entries(text, "fr")

    assert (entry.origin, entry.residence) == ("Morges", "Morges")


def test_marks_a_person_who_leaves_the_board() -> None:
    text = f"{HEAD_FR} Exemple Jean n'est plus administrateur. Modèle Anne n'est plus gérante."

    assert [(e.last_name, e.on_board) for e in parse_person_entries(text, "fr")] == [
        ("Exemple", True),
        ("Modèle", False),
    ]


def test_keeps_a_particle_with_the_surname() -> None:
    text = (
        f"{HEAD_FR} Exemple Jean n'est plus gérant. "
        "Signature individuelle est conférée à De Modèle Anne, de Rolle, à Nyon."
    )

    assert read(text, "fr") == [("left", "Exemple", "Jean"), ("entered", "De Modèle", "Anne")]


def test_reads_an_archive_notice_without_a_language() -> None:
    assert read(f"{HEAD_FR} Exemple Jean n'est plus administrateur.", None) == [
        ("left", "Exemple", "Jean")
    ]


def test_reads_a_person_once_when_a_heading_already_lists_them() -> None:
    text = (
        f"{HEAD_FR} Inscription ou modification de personne(s): Exemple, Jean, de Lausanne, "
        "à Pully, administrateur, avec signature individuelle. "
        "Signature collective à deux a été conférée à Modèle Anne, de Rolle, à Nyon."
    )

    assert read(text, "fr") == [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")]


def test_does_not_read_a_company_as_a_person() -> None:
    text = (
        f"{HEAD_FR} Personne(s) et signature(s) radiée(s): Fiduciaire Exemple SA "
        "(CHE-111.111.111), à Delémont, organe de révision. "
        "Nouvel organe de révision: Autre Fiduciaire SA (CHE-222.222.222), à Genève. "
        "Nouvelle adresse: Rue des Exemples 7, 1000 Lausanne."
    )

    assert read(text, "fr") == []


def test_reads_no_person_from_a_german_notice() -> None:
    text = "Exemple AG, in Zürich. Exemple Hans n'est plus administrateur."

    assert read(text, "de") == []


def flags(text: str) -> list[tuple[str, str, bool]]:
    return [
        (e.last_name, e.first_name, e.name_split_uncertain)
        for e in parse_person_entries(text, "fr")
    ]


@pytest.mark.parametrize(
    ("name", "last_name", "first_name"),
    [
        ("Exemple Modèle Jean Pierre", "Exemple", "Modèle Jean Pierre"),
        ("Exemple Modèle Jean-Pierre", "Exemple", "Modèle Jean-Pierre"),
        ("Exemple Da Modèle Jean", "Exemple", "Da Modèle Jean"),
        ("Da Exemple Modèle Jean", "Da Exemple", "Modèle Jean"),
    ],
)
def test_guesses_the_split_of_a_long_name_by_position(
    name: str, last_name: str, first_name: str
) -> None:
    text = f"{HEAD_FR} {name} n'est plus gérant; ses pouvoirs sont radiés."
    assert flags(text) == [(last_name, first_name, True)]


def test_does_not_flag_a_two_word_name() -> None:
    text = f"{HEAD_FR} Exemple Zzyx n'est plus gérant; ses pouvoirs sont radiés."
    assert flags(text) == [("Exemple", "Zzyx", False)]


def test_flags_a_long_name() -> None:
    text = f"{HEAD_FR} Exemple Zzyx Qqwv n'est plus gérant; ses pouvoirs sont radiés."
    assert flags(text) == [("Exemple", "Zzyx Qqwv", True)]


@pytest.mark.parametrize(
    "body",
    [
        "Exemple Jean, qui n'est plus président, reste seul gérant et continue à signer.",
        "Exemple Jean n'est plus associé-gérant président; il signe désormais collectivement.",
        "Exemple Jean, qui n'est plus président, est maintenant à Pully.",
        "Exemple Jean, gérant, nommé président, signe désormais collectivement à deux.",
    ],
)
def test_reads_a_person_whose_role_changes_as_entered(body: str) -> None:
    assert read(f"{HEAD_FR} {body}", "fr") == [("entered", "Exemple", "Jean")]


def test_reads_the_new_name_of_a_renamed_person() -> None:
    text = (
        f"{HEAD_FR} Exemple Jean se nomme désormais Modèle Anne et est maintenant associée gérante."
    )
    assert read(text, "fr") == [("entered", "Modèle", "Anne")]


def test_reads_a_second_person_who_is_no_longer_a_partner() -> None:
    text = (
        f"{HEAD_FR} Exemple Jean, qui n'est plus gérant et dont la signature est radiée, "
        "et Modèle Anne, qui ne sont plus associés, cèdent leurs parts à Autre Paul."
    )
    assert ("left", "Modèle", "Anne") in read(text, "fr")


def test_reads_a_surname_with_particles_in_a_list() -> None:
    text = (
        f"{HEAD_FR} Nouvelles personnes inscrites: Exemple de la Tour Anne, de Lausanne, à Pully."
    )
    assert read(text, "fr") == [("entered", "Exemple de la Tour", "Anne")]


def test_reads_a_partner_named_in_a_grant_and_a_liquidator_after_by() -> None:
    grant = (
        f"{HEAD_FR} Signature individuelle est conférée à l'associé Exemple Jean, "
        "lequel est nommé gérant."
    )
    assert read(grant, "fr") == [("entered", "Exemple", "Jean")]
    by = f"{HEAD_FR} Elle est en liquidation, par Exemple Jean, de Morges, à Pully, liquidateur."
    assert read(by, "fr") == [("entered", "Exemple", "Jean")]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Nouvelles personnes inscrites: Exemple Jean, de Lausanne, à Wohlen (AG), "
            "et Modèle Anne, de Pully, à Wohlen (AG).",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Liquidateurs : l'administrateur président Exemple Jean "
            "et l'administrateur Modèle Anne, lesquels continuent à signer collectivement.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Comité: Exemple Jean, de France, à Genève, président, et Modèle Anne, d'Italie, "
            "à Lausanne, secrétaire, lesquels signent individuellement.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Exemple Jean associé et gérant unique, n'exerce plus la signature sociale.",
            [("left", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean, administrateur, est élu président, et Modèle Anne, administratrice, "
            "est élue vice-présidente.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Les 20 parts de CHF 100 de Exemple Jean, qui n'est plus associé-gérant, sont cédées.",
            [("left", "Exemple", "Jean")],
        ),
        ("Exemple Jean est désormais titulaire de 130 parts.", [("entered", "Exemple", "Jean")]),
        (
            "Exemple Jean, de et à La Chaux-de-Fonds est liquidateur avec signature individuelle.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean, jusqu'ici président, et Modèle Anne, jusqu'ici secrétaire, ne sont plus "
            "membres du conseil d'administration; leurs pouvoirs sont radiés.",
            [("left", "Exemple", "Jean"), ("left", "Modèle", "Anne")],
        ),
        (
            "Signature collective à deux est conférée à Exemple de la Tour Anne, de et à Lausanne, "
            "directrice.",
            [("entered", "Exemple de la Tour", "Anne")],
        ),
    ],
)
def test_reads_more_french_prose_wordings(body: str, expected: list[tuple[str, str, str]]) -> None:
    assert read(f"{HEAD_FR} {body}", "fr") == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Exemple Anne n'est plus présidente.", [("entered", "Exemple", "Anne")]),
        (
            "Exemple Anne n'est plus présidente; ses pouvoirs sont radiés.",
            [("left", "Exemple", "Anne")],
        ),
        (
            "Signature collective à deux est conférée à Exemple Jean, à Pully, "
            "et Modèle Anne, à Lausanne, tous deux de France.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "L'associé-gérant Exemple Jean, de Lausanne, désormais à Singapour, titulaire de "
            "200 parts de CHF 100, est nommé président et continue à signer individuellement.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean, qui n'est plus président, mais reste administrateur, et Modèle Anne, "
            "désormais à Pully, continuent à signer collectivement à deux.",
            [("entered", "Exemple", "Jean"), ("entered", "Modèle", "Anne")],
        ),
        (
            "Exemple Jean continue à signer collectivement à deux avec un gérant.",
            [("entered", "Exemple", "Jean")],
        ),
        (
            "Exemple Jean n'est plus gérant; ses pouvoirs, de même que ceux de Modèle Anne "
            "sont radiés.",
            [("left", "Exemple", "Jean"), ("left", "Modèle", "Anne")],
        ),
    ],
)
def test_reads_french_role_changes_and_lists_without_origin(
    body: str, expected: list[tuple[str, str, str]]
) -> None:
    assert sorted(read(f"{HEAD_FR} {body}", "fr")) == sorted(expected)


def test_a_sentence_too_long_to_parse_stays_unparsed(monkeypatch: pytest.MonkeyPatch) -> None:
    dispatched: list[str] = []
    sentence_entries = parse_prose._sentence_entries  # noqa: SLF001 - spy on the dispatch

    def spy(sentence: str) -> list[PersonEntry]:
        dispatched.append(sentence)
        return sentence_entries(sentence)

    monkeypatch.setattr(parse_prose, "_sentence_entries", spy)
    names = "Exemple Jean " * 2000
    supported = "Muster Hans, de Adorf, à Bdorf, est nommé administrateur"
    oversized = f"Muster Hans, de Adorf, à Bdorf, est nommé administrateur et {names}"
    text = f"{HEAD_FR} {supported}. {oversized}, de Adorf, à Bdorf, est nommé administrateur."
    notice = ReadNotice(
        id="1",
        published=date(2020, 1, 1),
        company=LiveCompany(uid="CHE-000.000.000", name="Exemple SA"),
        text=text,
        events=[],
    )

    entries = parse_person_entries(text, "fr")

    assert supported in dispatched
    assert max(map(len, dispatched)) <= parse_prose.MAX_SENTENCE
    assert [(e.last_name, e.first_name) for e in entries] == [("Muster", "Hans")]
    assert [p.notice_id for p in unparsed_passages([notice], "Muster", "Hans")] == ["1"]
