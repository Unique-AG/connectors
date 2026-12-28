from typing import Annotated

from pydantic import Field

TaskId = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9_-]+$",
        max_length=128,
        description="The task's id, from list_scheduled_tasks.",
    ),
]
Cron = Annotated[
    str,
    Field(
        pattern=r"^\s*[0-9A-Za-z*,/-]+(\s+[0-9A-Za-z*,/-]+){4}\s*$",
        max_length=100,
        description="When to run, in the user's local time: minute, hour, day of month, month, day "
        "of week. `0 9 * * 1-5` is every weekday at 9:00, `0 8 L * *` the last day of each month.",
    ),
]
Timezone = Annotated[
    str,
    Field(
        pattern=r"^(UTC|[A-Za-z_]+(/[A-Za-z0-9_+-]+)+)$",
        max_length=64,
        description="The user's time zone by its IANA name, e.g. `Europe/Zurich`. Ask when unsure.",
    ),
]
Prompt = Annotated[
    str,
    Field(
        min_length=1,
        max_length=100_000,
        description="What the space is told on each run, with everything it needs to know: it sees "
        "nothing of this conversation.",
    ),
]
TaskName = Annotated[
    str,
    Field(min_length=1, max_length=128, description="A short label, e.g. `Daily sales report`."),
]
