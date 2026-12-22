import re

from swiss_registry_mcp.contexts.persons.board_role import is_board_role
from swiss_registry_mcp.contexts.persons.models import Change
from swiss_registry_mcp.contexts.persons.models import PersonEntry
from swiss_registry_mcp.upstream import NoticeLanguage

_CAPITAL = "A-ZÀ-ÖØ-Þ"
_TOKEN = rf"[{_CAPITAL}](?:[\w-]*|['’][{_CAPITAL}][\w-]*)\.?"
_PARTICLE = r"(?:de|du|des|da|di|del|della|dos|do|van|von|der|den|ter|ten|le|la|el|al|dal|ép\.)"
_NAME = rf"(?:{_PARTICLE} )*{_TOKEN}(?: (?:{_PARTICLE} )*{_TOKEN})+"
_ORIGIN_MARK = r"(?:de |du |des |d['’]|ressortissante? |citoyenne? |von |da |cittadin[oa] )"
_ENDS_FIELD = r"(?= avec | con | pour |,|;|$)"
_ABBREVIATION = re.compile(r"\b(?:Dr|Prof|St|Ste|lic|avv|resp|ép|No|Nr|Publ|Pubbl|art|al|let|c/o)$")
_ORIGIN_PREFIX = re.compile(r"^(?:des |du |de la |de l['’]|de |d['’]|da |di |von )", re.IGNORECASE)
_COMPANY = re.compile(r"\b(?:SA|(?<!\()AG(?!\))|Sàrl|SARL|Sagl|GmbH|Ltd|Holding)\b|CHE-")
_COMMA_FORM = re.compile(
    r"^([^,]+), (?!(?:à|au|in|de|du|d['’]|et) )([^,]+), ([^,]+), (?:in|à|a) ([^,]+)(?:, (.*))?$"
)

_ENTRY = re.compile(
    rf"^(?P<name>{_NAME})(?:, décédée?)?"
    rf"(?:, (?:de et à (?P<same>[^,;]+?){_ENDS_FIELD}"
    rf"|(?P<origin>{_ORIGIN_MARK}[^,;]+?), (?:à|au|aux|in) (?P<residence>[^,;]+?){_ENDS_FIELD}"
    rf"|(?:à|au|aux|in) (?P<home>[^,;]+?){_ENDS_FIELD}))?"
    r"(?:, [A-Z]{3}(?=,|;| |$))?"
    r"(?P<tail>[ ,].*)?$"
)
_AND = r"(?:,\s+et\s+|(?<!\bde)\s+et\s+)(?:à\s+)?(?:l['’]\w+ )?"
_BOUNDARY = re.compile(
    rf"(?:{_AND}|,\s+)(?={_NAME}, {_ORIGIN_MARK})|{_AND}(?={_NAME}(?:, à |,|\s+[a-zé]|$))"
    rf"|,\s+(?={_NAME} et {_NAME}, )|,\s+(?=(?!(?:de|du|des) ){_NAME}, à )"
)
_LIST_SEPARATOR = re.compile(r",\s+(?:et\s+)?(?:de\s+|d['’])?|\s+et\s+(?:de\s+|d['’])?")
_TRAILING_NAME = re.compile(rf"(?:^|(?<=\s)){_NAME}$")

_LOST_FUNCTION = (
    r"(?:associ|gérant|administrat|présiden|vice-|secrétaire|membre|direct|liquidat|délégu"
    r"|fondé|titulaire|signat|représentant|trésorier|caissier|comptable|mandataire"
    r"|soci[oa]|gerente|amministrat|president|vice|segretari|membro|diretto|delegat|titolare"
    r"|firmatari)"
)
_NO_LONGER = re.compile(
    rf"^(?P<who>.+?)(?:, décédée?,)? (?:n['’]est plus|ne sont plus|non è più|non sono più) "
    rf"(?P<role>{_LOST_FUNCTION}[^;.]*)"
)
_STRUCK = re.compile(
    r"^(?:La |Les |Le |l['’])?(?P<kind>signature|procuration|pouvoir|firma|procura|poter)\w*"
    r"(?: [^.;:]{0,40}?)? (?:de|d['’]|di) (?P<who>.+?) "
    r"(?:est|sont|è|sono) (?:radiée?s?|éteinte?s?|supprimée?s?|cancellat[ae]|estint[ae])$"
)
_GRANT = re.compile(
    r"^(?P<subject>(?:Signature|Procuration|Firma|Procura)[^.;:]*?) "
    r"(?:est|a été|ont été|sont|è|è stata|sono state) (?:conférée?s?|conferit[ae]) (?:à|a) "
    r"(?:l['’]associée? |l['’]administrateur )?(?P<rest>.+)$"
)
_COMPOSED = re.compile(r"(?:composée|formée|composta|formata) (?:de|da) (?P<rest>.+)$")
_NOW = re.compile(
    rf"^(?:(?i:l['’]|le |la )?[a-zé]+(?:-[a-zé]+)? )?(?P<who>{_NAME}) "
    r"est (?:maintenant|désormais) "
    r"(?:(?:domicilié(?:e)? )?à (?P<residence>[^,;.]+)|(?P<role>[^,;.]+))$"
)
_GAINED_FUNCTION = (
    r"(?:nommée?|membres?|administrat\w+|gérant\w*|direct\w+|président\w*|secrétaire|trésorier"
    r"|liquidat\w+|associée?s?)"
)
_APPOINTED = re.compile(
    rf"^(?P<rest>{_NAME}, (?:{_ORIGIN_MARK}|de et à ).+?),? (?:est|sont) "
    rf"(?P<role>{_GAINED_FUNCTION}\b[^.;]*)$"
)
_SIGNATURE_OF = re.compile(
    rf"^(?P<subject>(?:Signature|Procuration)\b(?:(?! est | sont | a été )[^.;:])*?) (?:de|d['’]) "
    rf"(?P<rest>{_NAME}, {_ORIGIN_MARK}.+)$"
)
_NAMED = re.compile(
    r"(?:^|, et |\b(?:associée?(?:[- ]gérante?)?|gérante?|administrat(?:eur|rice)|directeur"
    rf"|directrice|liquidateur) )(?P<name>{_NAME})(?:, | (?=signe désormais))"
    r"(?P<role>(?:(?:gérante?|administrat(?:eur|rice)|directeur|directrice), )?"
    r"(?:jusqu['’]ici|nommée?|reste(?:nt)?|continue(?:nt)?|signe(?:nt)?|maintenant"
    rf"|lequel continue)\b.*?)(?=, et {_NAME}, |$)"
)
_STILL = re.compile(
    rf"(?P<name>{_NAME})(?:, qui|, lequel|, laquelle)? n['’]est plus {_LOST_FUNCTION}[^,;.]*?"
    r"[,;]? (?:mais )?(?:(?:il|elle) )?(?P<kept>(?:reste|signe désormais|continue|est maintenant"
    r"|est désormais|est nommée?|est élue?)\b[^.;]*)"
)
_APPOINTED_LATER = re.compile(
    rf"(?:^|\. )(?:[Ll]['’]associée?(?:-gérante?)? )?(?P<name>{_NAME})(?:, [^.;]+?)?,? "
    r"est (?:nommée?|élue?) (?P<role>[^.;]*)"
)
_RELOCATED = re.compile(
    rf"(?:^|, et |\. )(?P<name>{_NAME}), (?:désormais|maintenant) (?:à|d['’]|de )[^,;.]+"
)
_CONTINUES = re.compile(rf"(?:^|\. )(?P<name>{_NAME}) continue à signer\b")
_THOSE_OF = re.compile(rf"\bceux de (?P<name>{_NAME}) (?:sont|est) radiés")
_SUBROLE = re.compile(r"(?:vice-)?présidente?\b", re.IGNORECASE)
_RENAMED = re.compile(
    rf"(?:^|\. )(?:(?:La|Le) [a-zé]+(?: (?:du|de la) [a-zé]+)? )?(?:{_NAME}) se nomme désormais "
    rf"(?P<name>{_NAME})\b"
)
_ELECTED = re.compile(
    rf"(?:^|, et |\. )(?P<name>{_NAME}), (?:administrat\w+|gérant\w*|directeur|directrice), "
    r"est (?:élue?|nommée?) (?P<role>[^,;.]+)"
)
_EXERCISE = re.compile(rf"(?:^|\. )(?P<name>{_NAME}), [^,;.]+, exerce désormais\b[^.;]*")
_NO_SIGNATURE = re.compile(
    rf"(?:^|\. )(?P<name>{_NAME})(?: [a-zé][^,;.]*)?, n['’]exerce plus la signature"
)
_PARTS_OF = re.compile(r"^.*?\bparts? (?:sociales? )?de CHF [\d' ]+ de ")
_ALSO_LEFT = re.compile(rf"(?:, et | et )(?P<name>{_NAME}), (?:qui|lesquels) ne sont plus\b")
_LIQUIDATED_BY = re.compile(r"en liquidation, par (?P<rest>.+)$")
_LEADING = re.compile(
    r"^(?:l['’]|les? |la )?(?:associ[ée]e?s?|gérant\w*|administrat\w+)"
    r"(?:[ -](?:gérant\w*|président\w*|secrétaire|délégué\w*))* "
)
_APPOINTED_PAIR = re.compile(rf"^(?P<name>{_NAME})(?:, dont [^,]+,)? est nommée? (?P<role>[^.;]+)$")
_HOLDS = re.compile(
    rf"^(?P<name>{_NAME}) (?:détient désormais|est (?:désormais|maintenant) titulaire)\b"
)
_TRANSFER = re.compile(
    rf"\b(?:cède|cèdent|cédées?|cession|transférées?|acquises?)\b[^.;]*? à (?P<rest>{_NAME}\b.*)$"
)

_NOUN = (
    r"(?:gérant|administrateur|administratrice|directeur|directrice|liquidateur|liquidatrice"
    r"|associé|associée|membre|titulaire|président|présidente|secrétaire|fondé|gerent[ei]"
    r"|amministrator[ei]|direttor[ei]|liquidator[ei]|soci[oae]|titolare|president[ei])"
)
_ENTERED_LABELS = (
    rf"Nouv(?:el|eau|eaux|elle|elles) {_NOUN}(?:e|s|es)?[^:.;]*|Nuov[oi] {_NOUN}"
    r"|Gérant(?:e)?s?|Administrat(?:eurs?|rice)|Direction|Titulaire"
    r"|Associé(?:e)?s?(?:-?gérant(?:e)?s?)?(?: avec [^:.;]+)?|Liquidat(?:eur|rice)s?"
    r"|Procurations?(?: [^:.;]+)?|Signatures?(?: [^:.;]+)?|Comité"
    r"|(?:Nouvelles? )?[Pp]ersonnes? inscrites?(?: m\w+fiées?)?"
    r"|Gerent[ei]|Amministratori|Titolare|Soci"
    r"|(?P<board>Administration|Amministrazione)"
)
_LEFT_LABELS = (
    r"Personnes? radiées?|Personnes? et signatures? radiées?|Gérants? radiés?"
    r"|Administrateurs? radiés?|Persone dimissionarie(?: e firme cancellate)?"
)
_LABELS: list[tuple[Change, re.Pattern[str]]] = [
    ("left", re.compile(rf"^(?:{_LEFT_LABELS}) ?: (?P<body>.+)$")),
    ("entered", re.compile(rf"^(?P<label>{_ENTERED_LABELS}) ?: (?P<body>.+)$")),
]
_APPOINTED_AS = re.compile(rf"^(?:Nouv\w+|Nuov[oi]) (?P<role>{_NOUN}[\w-]*)", re.IGNORECASE)

# The rules above take time quadratic in a sentence's length; a longer one stays unparsed.
MAX_SENTENCE = 8000

_SIGNATURE_ONLY = re.compile(
    r"^(?:(?:tous |toutes |les )?(?:deux|trois) |chacune? |ensemble )?"
    r"(?:avec signature|con firma)\b",
    re.IGNORECASE,
)


def prose_entries(text: str, language: NoticeLanguage | None) -> list[PersonEntry]:
    """The people a French or Italian notice names in running prose rather than under a heading.
    The rules match French and Italian wording only, so an unknown `language` needs no detection.
    """
    if language == "de":
        return []
    unique: dict[tuple[Change, str, str, str | None, str | None], PersonEntry] = {}
    for sentence in _sentences(text):
        if len(sentence) > MAX_SENTENCE:
            continue
        for entry in _sentence_entries(sentence):
            name = (entry.change, entry.last_name, entry.first_name)
            unique.setdefault((*name, entry.origin, entry.residence), entry)
    placed = {key[:3] for key in unique if key[3] or key[4]}
    # A repeat of a name without origin or residence is one of the placed entries of that name.
    return [entry for key, entry in unique.items() if key[3] or key[4] or key[:3] not in placed]


def _sentences(text: str) -> list[str]:
    sentences: list[str] = []
    depth = start = 0
    for i, char in enumerate(text):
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
            sentences.append(text[start:i].strip())
            start = i + 1
    return [*sentences, text[start:].strip()]


def _sentence_entries(sentence: str) -> list[PersonEntry]:
    entries: list[PersonEntry] = []
    no_longer = _NO_LONGER.match(sentence)
    if no_longer:
        if _SUBROLE.fullmatch(no_longer["role"].strip()) and "radi" not in sentence:
            entries += [
                entry.model_copy(update={"on_board": True})
                for entry in _named_in(no_longer["who"], "", "entered")
            ]
        else:
            entries += _named_in(no_longer["who"], no_longer["role"], "left")
    if match := _STRUCK.match(sentence):
        entries += _named_in(match["who"], match["kind"].lower(), "left")
    if match := _GRANT.match(sentence):
        entries += _listed(match["rest"], "entered", default_role=match["subject"].lower())
    if match := _COMPOSED.search(sentence):
        entries += _listed(match["rest"], "entered")
    for change, pattern in _LABELS:
        if match := pattern.match(sentence):
            entries += _listed(
                match["body"],
                change,
                board_label=bool(match.groupdict().get("board")),
                heading_role=_heading_role(match.groupdict().get("label")),
            )
    if match := _SIGNATURE_OF.match(sentence):
        entries += _listed(match["rest"], "entered", default_role=match["subject"].lower())
    if match := _APPOINTED.match(sentence):
        entries += _listed(match["rest"], "entered", default_role=match["role"])
    if not (no_longer and "jusqu" in no_longer["who"]):
        entries += [
            _entry(match["name"], role=match["role"], change="entered")
            for match in _NAMED.finditer(sentence)
        ]
    entries += [
        _entry(m["name"], role=m["role"], change="entered") for m in _ELECTED.finditer(sentence)
    ]
    entries += [_entry(m["name"], role="", change="entered") for m in _EXERCISE.finditer(sentence)]
    entries += [
        _entry(m["name"], change="left")
        for pattern in (_NO_SIGNATURE, _THOSE_OF)
        for m in pattern.finditer(sentence)
    ]
    entries += [
        _entry(m["name"], role=m["role"] if "role" in m.groupdict() else "", change="entered")
        for pattern in (_APPOINTED_LATER, _RELOCATED, _CONTINUES)
        for m in pattern.finditer(sentence)
    ]
    entries += [_entry(m["name"], change="left") for m in _ALSO_LEFT.finditer(sentence)]
    entries += [
        _entry(m["name"], role=_kept_role(m["kept"]), change="entered")
        for m in _STILL.finditer(sentence)
    ]
    if match := _RENAMED.search(sentence):
        entries.append(_entry(match["name"], change="entered"))
    if match := _LIQUIDATED_BY.search(sentence):
        entries += _listed(match["rest"], "entered", default_role="liquidateur")
    if match := _HOLDS.match(sentence):
        entries.append(_entry(match["name"], change="entered"))
    if match := _TRANSFER.search(sentence):
        entries += _listed(match["rest"], "entered")
    if match := _NOW.match(sentence):
        entries.append(
            _entry(
                match["who"],
                residence=match["residence"],
                role=match["role"] or "",
                change="entered",
            )
        )
    if match := _APPOINTED_PAIR.match(sentence):
        entries += _appointed_pair(match["name"], match["role"])
    stayed = {(e.last_name, e.first_name) for e in entries if e.change == "entered"}
    return [
        e for e in entries if e.change == "entered" or (e.last_name, e.first_name) not in stayed
    ]


def _kept_role(kept: str) -> str:
    return "" if kept.startswith("est ") else kept


def _named_in(who: str, role: str, change: Change) -> list[PersonEntry]:
    names = (
        _TRAILING_NAME.search(part.strip())
        for part in _LIST_SEPARATOR.split(_PARTS_OF.sub("", who))
    )
    return [_entry(name.group(), role=role, change=change) for name in names if name]


def _heading_role(label: str | None) -> str:
    found = _APPOINTED_AS.match(label or "")
    return found["role"].lower() if found else ""


def _listed(
    body: str,
    change: Change,
    *,
    default_role: str = "",
    board_label: bool = False,
    heading_role: str = "",
) -> list[PersonEntry]:
    entries: list[PersonEntry] = []
    for piece in (_LEADING.sub("", part.strip()) for part in body.split(";")):
        if _COMMA_FORM.match(piece):
            continue
        for part in _BOUNDARY.split(piece):
            match = _ENTRY.match(part.strip())
            if match is not None and not _COMPANY.search(part):
                role = (match["tail"] or "").lstrip(" ,") or default_role
                signature_only = _SIGNATURE_ONLY.match(role) is not None
                entry = _from_match(
                    match,
                    f"{heading_role}, {role}"
                    if heading_role and signature_only
                    else role or heading_role,
                    change,
                )
                if board_label and signature_only:
                    entry = entry.model_copy(update={"on_board": True})
                entries.append(entry)
    return entries


def _appointed_pair(name: str, role: str) -> list[PersonEntry]:
    first, *others = re.split(rf"\s+et\s+(?={_NAME} [a-zé])", role)
    entries = [_entry(name, role=first, change="entered")]
    for other in others:
        if match := _ENTRY.match(other):
            entries.append(_from_match(match, (match["tail"] or "").strip(), "entered"))
    return entries


def _from_match(match: re.Match[str], role: str, change: Change) -> PersonEntry:
    origin = match["same"] or match["origin"]
    return _entry(
        match["name"],
        origin=_ORIGIN_PREFIX.sub("", origin) if origin else None,
        residence=match["same"] or match["residence"] or match["home"],
        role=role,
        change=change,
    )


def _entry(
    name: str,
    *,
    origin: str | None = None,
    residence: str | None = None,
    role: str = "",
    change: Change,
) -> PersonEntry:
    tokens = name.split()
    surname_end, uncertain = _surname_end(tokens)
    return PersonEntry(
        last_name=" ".join(tokens[:surname_end]),
        first_name=" ".join(tokens[surname_end:]),
        origin=origin,
        residence=residence,
        role=role.strip(),
        on_board=is_board_role(role),
        change=change,
        name_split_uncertain=uncertain,
    )


def _surname_end(tokens: list[str]) -> tuple[int, bool]:
    first_candidate = min(1 + _is_particle(tokens[0]), len(tokens) - 1)
    inner_particles = [i for i, t in enumerate(tokens[1:], 1) if t == t.lower() and _is_particle(t)]
    if inner_particles:
        return min(inner_particles[-1] + 2, len(tokens) - 1), False
    if len(tokens) - first_candidate == 1:
        return first_candidate, False
    return first_candidate, True


def _is_particle(token: str) -> bool:
    return re.fullmatch(_PARTICLE, token, re.IGNORECASE) is not None
