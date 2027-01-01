"""Fictional news as the space's skill answers them: the final message, and the platform's marks
on its links.
"""

import json

from tests.skill_schemas import NEWS_ANSWER
from tests.skill_schemas import schema_errors

NEWS = (
    "**In short:** Example Widgets has a new investor.\n\n"
    "- **12 November 2026:** Sample Capital bought 20% of Example Widgets "
    "([Example Times](https://times.example/widgets)).\n"
    "- **Not found:** what Sample Capital paid."
)
NEWS_BLOCK: dict[str, object] = {
    "schema": "news-answer",
    "schema_version": 1,
    "status": "done",
    "person": {
        "id": "nc-ab12cd",
        "name": "Ada Example",
        "headline": "Founder, Example Widgets",
        "location": "Exampleville",
    },
    "since": "2026-10-01",
    "generated_at": "2026-12-15T10:00:00+01:00",
    "narrative": NEWS,
}


def news_answer(**fields: object) -> dict[str, object]:
    """A space message with the news alone, which the skill's schema accepts, `fields` in place
    of theirs.
    """
    block = {**NEWS_BLOCK, **fields}
    assert schema_errors(NEWS_ANSWER, block) == []
    return {"text": json.dumps(block), "completedAt": "2026-12-15T10:00:00.000Z"}
