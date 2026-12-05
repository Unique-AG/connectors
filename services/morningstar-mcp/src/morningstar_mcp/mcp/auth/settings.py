# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from typing import ClassVar

from mcp_configs import shared_config
from pydantic import Field
from pydantic_settings import SettingsConfigDict

from morningstar_mcp.mcp.auth.redirects import RedirectAllowlistSettings


class AuthSettings(RedirectAllowlistSettings):
    """With the redirect allowlist: MCP_AUTH_ALLOWED_REDIRECT_HOSTS replaces the hosted clients'
    callback hosts, MCP_AUTH_EXTRA_REDIRECT_HOSTS adds to them.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    # A username is refused for the rest of the window once this many sign-ins failed in it.
    max_failed_sign_ins: int = Field(default=10, ge=1)
    failed_sign_in_window_minutes: int = Field(default=15, ge=1)
    # Keep each user's password, encrypted, to fetch their next Morningstar token without them.
    # Off, only the token is kept: the MCP's own token ends just before it, and the user signs
    # in again about once an hour. A password kept while it was on is no longer used.
    store_password: bool = False
    # Only with store_password: without it, the access token lasts as long as the upstream token
    # and no refresh token is issued.
    access_token_minutes: int = Field(default=15, ge=1)
    refresh_token_days: int = Field(default=30, ge=1)
