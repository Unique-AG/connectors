from datetime import datetime

from pydantic import BaseModel
from pydantic import Field


class TransferLink(BaseModel):
    """A link that moves one file, for as long as it is valid."""

    url: str = Field(description="The link. In a browser it works on its own.")
    expires_at: datetime = Field(description="When the link stops working.")
    command: str = Field(
        description="The same from a shell. Replace LOCAL_FILE with the path on that machine."
    )
    max_bytes: int | None = Field(
        description="The largest file the link takes. Null for a download."
    )
