from typing import Annotated, ClassVar, Self

from mcp_configs import shared_config
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator
from pydantic import SecretStr
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

from referrals_mcp.shared import has_duplicates


class CreditPack(BaseModel):
    """Credits sold together, at a price in the currency's smallest unit: 5000 is CHF 50."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    credits: int = Field(ge=1)
    amount: int = Field(ge=50)


class CreditSettings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = shared_config("CREDITS_")

    enabled: bool = False
    # The key of every account and of every self-registered client's secret. Unlike the token
    # signing key it is never rotated: with another one, every client starts over.
    account_key: SecretStr | None = Field(default=None, min_length=32)
    # What a call of each tool costs. One not named is free, and works without credits, so a
    # client that ran out still collects what it paid for.
    tool_costs: dict[str, Annotated[int, Field(ge=0)]] = Field(
        default_factory=lambda: {"research_network": 100, "research_lead": 25, "search_web": 5}
    )
    # What a client registered by hand in MCP_AUTH_CLIENTS starts with, once.
    starting_credits: int = Field(default=5000, ge=0)
    # What a client that signs itself up starts with: enough to try it without paying. Anyone may
    # sign up, as often as they like, so 0 makes them buy credits first.
    sign_up_credits: int = Field(default=1_000_000, ge=0)
    # Whether anyone may sign up on the credits page.
    self_registration: bool = True
    # How many researches a client that signed itself up runs at once.
    self_registered_max_running_jobs: int = Field(default=2, ge=1)
    # One with cents: the page shows an amount divided by 100.
    currency: str = Field(default="chf", pattern=r"^[a-z]{3}$")
    packs: list[CreditPack] = Field(
        default_factory=lambda: [
            CreditPack(credits=1000, amount=1000),
            CreditPack(credits=5000, amount=5000),
            CreditPack(credits=20_000, amount=20_000),
        ],
        min_length=1,
    )
    # The balance the page suggests to top up automatically under.
    recharge_below: int = Field(default=500, ge=1)
    # Stops a client that calls in a loop from charging its card without end.
    max_recharges_per_day: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def _keyed(self) -> Self:
        if self.enabled and self.account_key is None:
            raise ValueError("CREDITS_ENABLED needs CREDITS_ACCOUNT_KEY")
        return self

    @model_validator(mode="after")
    def _distinct_packs(self) -> Self:
        if has_duplicates(str(pack.credits) for pack in self.packs):
            raise ValueError("CREDITS_PACKS names a number of credits more than once")
        return self
