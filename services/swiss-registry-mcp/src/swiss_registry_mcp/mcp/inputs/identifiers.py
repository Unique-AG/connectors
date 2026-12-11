import re
from typing import Annotated

from pydantic import AfterValidator
from pydantic import Field

from swiss_registry_mcp.upstream import Language

_UID_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)


def _uid(given: str) -> str:
    digits = [int(digit) for digit in re.sub(r"[^0-9]", "", given)]
    check = -sum(weight * digit for weight, digit in zip(_UID_WEIGHTS, digits, strict=False)) % 11
    if check != digits[8]:
        raise ValueError(f"{given} fails the UID check digit, so it is mistyped")
    text = "".join(map(str, digits))
    return f"CHE-{text[:3]}.{text[3:6]}.{text[6:]}"


def _chid(given: str) -> str:
    digits = re.sub(r"[^0-9]", "", given)
    return f"CH-{digits[:3]}-{digits[3:10]}-{digits[10]}"


Uid = Annotated[
    str,
    Field(
        description="The company's UID, such as CHE-123.456.789, CHE123456789 or 123456789.",
        pattern=r"^\s*(?:[Cc][Hh][Ee][-. ]?)?[0-9]{3}[. ]?[0-9]{3}[. ]?[0-9]{3}\s*$",
    ),
    AfterValidator(_uid),
]
ChId = Annotated[
    str,
    Field(
        description="The company's CH-ID, such as CH-123-4567890-1 or CH12345678901.",
        pattern=r"^\s*[Cc][Hh]-?[0-9]{3}-?[0-9]{7}-?[0-9]\s*$",
    ),
    AfterValidator(_chid),
]
OutputLanguage = Annotated[
    Language, Field(description="The language of legal form names: de, fr, it or en.")
]
