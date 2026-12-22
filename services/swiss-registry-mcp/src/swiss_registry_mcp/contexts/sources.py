from typing import Annotated
from uuid import UUID

from pydantic import Field

ZEFIX_SOURCE = (
    "Source: Zefix (Swiss Federal Office of Justice). The data has no legal effect; "
    "the certified register extract is binding."
)
SHAB_SOURCE = (
    "Source: SHAB, Swiss Official Gazette of Commerce (amtsblattportal.ch). "
    "Not an official publication; the signed publication is binding."
)

Source = Annotated[
    str, Field(description="Where the data comes from and what it is worth legally.")
]
PdfUrl = Annotated[
    str,
    Field(description="The notice's signed PDF on amtsblattportal.ch, the form that is binding."),
]


def shab_pdf_url(publication_id: UUID) -> str:
    return f"https://amtsblattportal.ch/api/v1/publications/{publication_id}/pdf"
