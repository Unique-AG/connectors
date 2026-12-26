from typing import Annotated

from pydantic import Field

SpaceId = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9_-]+$",
        max_length=128,
        description="The space's id, from list_spaces.",
    ),
]
ChatId = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9_-]+$",
        max_length=128,
        description="The chat_id a space's reply gave.",
    ),
]
MessageId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$", max_length=128)]
