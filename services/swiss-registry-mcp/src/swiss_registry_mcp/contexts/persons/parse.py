import re

from swiss_registry_mcp.contexts.persons.board_role import is_board_role
from swiss_registry_mcp.contexts.persons.models import Change
from swiss_registry_mcp.contexts.persons.models import PersonEntry
from swiss_registry_mcp.contexts.persons.parse_prose import prose_entries
from swiss_registry_mcp.upstream import NoticeLanguage

_HEADINGS: list[tuple[Change, re.Pattern[str]]] = [
    (
        "entered",
        re.compile(
            r"Eingetragene Personen(?: neu oder mutierend| Neu| Geändert)?:"
            r"|Inscription ou modification de personne\(s\):"
            r"|Personne\(s\) inscrite\(s\)(?: ou modifiée\(s\))?:"
            r"|Personnes? inscrites?(?: modifiées?)?:"
            r"|(?:Nuove )?[Pp]ersone iscritte(?: o modifiche)?:"
        ),
    ),
    (
        "left",
        re.compile(
            r"Ausgeschiedene Personen(?:,? (?:und )?erloschene Unterschriften)?:"
            r"|Eingetragene Personen Gelöscht:"
            r"|Personne\(s\) et signature\(s\) radiée\(s\):"
            r"|Personnes? radiées?:"
            r"|Persone dimissionarie(?: e firme cancellate)?:"
            r"|Persone e firme cancellate:"
        ),
    ),
]
_ABBREVIATION = re.compile(
    r"\b(?:Dr|Prof|St|lic|oec|iur|med|phil|rer|pol|dipl|Ing|sc|nat|techn|c/o|resp|avv|Dott|S|b|geb|verw|Nr)$",
    re.IGNORECASE,
)
_PERSON = re.compile(r"^([^,]+), ([^,]+), (.+?), (?:in|à|a) ([^,]+)(?:, (.*))?$")
_RENAME_NOTE = r"\[(?:bisher|précédemment|finora|prima):"
_RENAMED_FROM = re.compile(rf"{_RENAME_NOTE} ([^,\]]+), ([^,\]]+)[,\]]")
_RENAME_NOTES = re.compile(rf"\s*{_RENAME_NOTE}[^\]]*\]")
_ORIGIN_PREFIX = re.compile(r"^(?:(?:von|de|da)\b ?|d'|Heimat: )")
_TITLES = re.compile(
    r"^(?:(?:Prof|Dr|PD|lic|dipl|Ing)\."
    r"(?: ?(?:h\. ?c|med|iur|oec|phil|rer|pol|sc|nat|techn|dent|vet|theol|publ)\.)* )+"
)
_FIRM_ID = re.compile(r"\bCHE-\d{3}|\bCH-\d{3}")
# A firm, such as an auditor, is written `Name, in Seat, role`: no given name before the seat.
_SEAT = re.compile(r"^(?:in|à|a) ")


def parse_person_entries(text: str, language: NoticeLanguage | None) -> list[PersonEntry]:
    """The person lines under the headings of a notice, in the order the notice states them.
    `language` is None when unknown, as for an archive notice.
    """
    text = " ".join(text.split())
    return [*_heading_entries(text), *prose_entries(text, language)]


def _heading_entries(text: str) -> list[PersonEntry]:
    headings: list[tuple[int, int, Change]] = sorted(
        (match.start(), match.end(), change)
        for change, pattern in _HEADINGS
        for match in pattern.finditer(text)
    )
    return [
        entry
        for _, start, change in headings
        for raw in text[start : _section_end(text, start)].split(";")
        for entry in _entries(raw.strip(), change)
    ]


def _section_end(text: str, start: int) -> int:
    depth = 0
    for i in range(start, len(text)):
        char = text[i]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif (
            char == "."
            and depth == 0
            and text[i + 1 : i + 2] in {" ", ""}
            and not _ABBREVIATION.search(text[max(0, i - 6) : i])
        ):
            return i
    return len(text)


def _entries(raw: str, change: Change) -> list[PersonEntry]:
    match = _PERSON.match(raw)
    if match is None or _FIRM_ID.search(raw):
        return []
    last_name, first_name, origin, residence, role = match.groups(default="")
    if _SEAT.match(first_name):
        return []
    first_name = _TITLES.sub("", first_name)
    entries: list[PersonEntry] = []
    renamed = _RENAMED_FROM.search(role)
    if renamed is not None:
        old_last, old_first = (_TITLES.sub("", name.strip()) for name in renamed.groups())
        if (
            old_last[0].isupper()
            and old_first[0].isupper()
            and (old_last, old_first) != (last_name, first_name)
        ):
            entries.append(
                PersonEntry(
                    last_name=old_last,
                    first_name=old_first,
                    origin=None,
                    residence=None,
                    role="",
                    on_board=False,
                    change="left",
                )
            )
    role = _RENAME_NOTES.sub("", role).strip()
    entries.append(
        PersonEntry(
            last_name=last_name,
            first_name=first_name,
            origin=_ORIGIN_PREFIX.sub("", origin) or None,
            residence=residence.strip(),
            role=role,
            on_board=is_board_role(role),
            change=change,
        )
    )
    return entries
