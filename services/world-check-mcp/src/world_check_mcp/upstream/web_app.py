import json
from typing import ClassVar
from urllib.parse import quote  # noqa: TID251 - httpx2.URL keeps "/#?" in a fragment

from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import ConfigDict


class WebApp(BaseModel):
    """Pages of the World-Check One web app. They open only for a user signed in to it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    url: AnyHttpUrl

    def case_page(self, case_system_id: str) -> str:
        return self._page(f"case/{case_system_id}/view/summary")

    def matches_page(self, case_system_id: str) -> str:
        return self._page(f"case/{case_system_id}/view/worldcheck")

    def audit_page(self, case_system_id: str) -> str:
        return self._page(f"case/{case_system_id}/view/audit")

    def record_page(self, reference_id: str) -> str:
        return self._page(f"quickid/{reference_id}")

    def _page(self, route: str) -> str:
        """The app routes on the URL fragment, which holds the route as encoded JSON. A "/" left
        unencoded in it splits the route apart.
        """
        location = json.dumps({"location": f"?locale=en-US#/fsp/{route}"}, separators=(",", ":"))
        return f"{str(self.url).rstrip('/')}/#/accelus/fsp/{quote(location, safe='')}"
