from datetime import time
from pathlib import Path
import tempfile
from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class CompanyFactsSettings(BaseSettings):
    """The nightly load of the SEC's companyfacts.zip into Postgres."""

    model_config: ClassVar[SettingsConfigDict] = shared_config("COMPANY_FACTS_")

    load_enabled: bool = True
    # Where the 1.3 GB download goes while it loads: the chart's emptyDir.
    download_dir: Path = Path(tempfile.gettempdir())
    # A companyfacts.zip already on disk, loaded in place of a download and kept. For
    # development, so a local server never downloads the file.
    zip_path: Path | None = None
    # The SEC recompiles the file nightly; a load runs on the first check after this time, New
    # York time, and at startup when the last load is older than that.
    load_after: time = time(3, 30)
    check_every_seconds: float = Field(default=600, gt=0)
    # A failed load is tried again after this long.
    retry_after_seconds: float = Field(default=3600, gt=0)
    # Poll the SEC's feed of the latest filings, so a company that filed financial statements
    # after the nightly file is answered from its live facts.
    same_day_enabled: bool = True
    # At least the minute the client keeps a page of the feed.
    same_day_poll_seconds: float = Field(default=600, ge=60)
