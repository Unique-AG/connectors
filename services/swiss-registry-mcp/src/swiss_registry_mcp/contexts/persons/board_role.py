import re

_BOARD = re.compile(
    r"Verwaltung|Präsident|Vizepräsident|Delegierte|^Mitglied|^membr[eo]$|Stiftungsrat"
    r"|conseil d['’]administration|administrat(?:eur|rice)|président(?:e)? du conseil"
    r"|conseil de fondation|membre du conseil|^membro"
    r"|consiglio d['’]amministrazione|amministrat(?:ore|rice)|presidente del consiglio"
    r"|consiglio di fondazione|^(?:vice-?)?présidente?$|^(?:vice-?)?presidente$",
    re.IGNORECASE,
)
_ROLE_PARTS = re.compile(r",| und | et | e ")
_MANAGEMENT = re.compile(
    r"Geschäftsleitung|Geschäftsführung|Direktion|direction|direzione", re.IGNORECASE
)


def is_board_role(role: str) -> bool:
    """A role with several functions sits on the board if any one of them does."""
    return any(
        _BOARD.search(part.strip()) and not _MANAGEMENT.search(part)
        for part in _ROLE_PARTS.split(role)
    )
