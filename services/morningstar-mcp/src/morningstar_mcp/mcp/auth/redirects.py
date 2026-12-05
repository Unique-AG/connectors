"""Which callbacks a client may register. Registration is open, so the redirect URI is all that ties
an authorization code to a real client: without the allowlist, anyone could send a user to the
sign-in page and receive their code at a callback of their own.
"""

from collections.abc import Iterable
import re
from typing import Annotated, ClassVar, Self

import httpx2
from mcp_configs import shared_config
from pydantic import field_validator
from pydantic import model_validator
from pydantic_settings import BaseSettings
from pydantic_settings import NoDecode
from pydantic_settings import SettingsConfigDict

# Callback hosts of the hosted MCP clients. The chat host of a deployment differs per tenant, so it
# is added with MCP_AUTH_EXTRA_REDIRECT_HOSTS.
DEFAULT_ALLOWED_REDIRECT_HOSTS: tuple[str, ...] = (
    "claude.ai",
    "claude.com",
    "chatgpt.com",
    "cursor.com",
    "www.cursor.com",
    "vscode.dev",
    "insiders.vscode.dev",
    "grok.com",
    "www.perplexity.ai",
    "enterprise.perplexity.ai",
    "app.dust.tt",
    "dust.tt",
    "eu.dust.tt",
    "console.mistral.ai",
    "api.devin.ai",
    "teams.microsoft.com",
    "global.consent.azure-apim.net",
    "replit.com",
    "lovable.app",
    "lovable.dev",
    "api.v0.dev",
    "app.langdock.com",
    "cloud.arcade.dev",
    "oauth.n8n.cloud",
)
# Cursor registers its `cursor://` callback together with its loopback one, so the whole
# registration fails without this private-use scheme (RFC 8252 §7.1).
DEFAULT_ALLOWED_REDIRECT_SCHEMES: tuple[str, ...] = ("cursor",)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_WEB_SCHEMES = frozenset({"http", "https"})
_HTTPS_PORT = 443
# Schemes a browser runs or reads locally instead of handing to an app. Refused even when an
# operator lists them, since a redirect there is never a callback.
_UNSAFE_SCHEMES = frozenset({"javascript", "data", "file", "vbscript", "blob", "about"})
# What an operator may list: a host name alone, and a scheme name alone (RFC 3986 §3.1).
_HOST_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.?")
_SCHEME_NAME = re.compile(r"[a-z][a-z0-9+.-]*")


class RedirectAllowlistSettings(BaseSettings):
    """Left unset, `allowed_redirect_hosts` is the default list; set, it replaces it.
    `extra_redirect_hosts` is added to whichever list is in effect. Values are comma-separated.
    An empty value counts as unset, so neither list can be emptied.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_AUTH_")

    allowed_redirect_hosts: Annotated[tuple[str, ...], NoDecode] = DEFAULT_ALLOWED_REDIRECT_HOSTS
    allowed_redirect_schemes: Annotated[tuple[str, ...], NoDecode] = (
        DEFAULT_ALLOWED_REDIRECT_SCHEMES
    )
    extra_redirect_hosts: Annotated[tuple[str, ...], NoDecode] = ()

    @field_validator(
        "allowed_redirect_hosts", "allowed_redirect_schemes", "extra_redirect_hosts", mode="before"
    )
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value

    @field_validator("allowed_redirect_hosts", "extra_redirect_hosts")
    @classmethod
    def _host_names(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        """An entry with a scheme, port, path or wildcard would never match, so it is refused."""
        for host in hosts:
            if not _HOST_NAME.fullmatch(host.strip().lower()):
                raise ValueError(
                    f"{host!r} is not a host name: list each host alone, without a scheme, "
                    "port, path or wildcard"
                )
        return hosts

    @field_validator("allowed_redirect_schemes")
    @classmethod
    def _scheme_names(cls, schemes: tuple[str, ...]) -> tuple[str, ...]:
        for scheme in schemes:
            if not _SCHEME_NAME.fullmatch(scheme.strip().lower()):
                raise ValueError(f"{scheme!r} is not a scheme name, such as cursor")
        return schemes

    @model_validator(mode="after")
    def _add_extra_redirect_hosts(self) -> Self:
        if self.extra_redirect_hosts:
            self.allowed_redirect_hosts = _merge_hosts(
                self.allowed_redirect_hosts, self.extra_redirect_hosts
            )
        return self


class RedirectUriPolicy:
    """Accepts `http` or `https` on a loopback host with any port (RFC 8252 §7.3), `https` on an
    allowlisted host on port 443, and allowlisted private-use schemes. Refuses everything else,
    and any URI with a fragment (RFC 6749 §3.1.2) or userinfo.
    """

    def __init__(self, *, allowed_hosts: Iterable[str], allowed_schemes: Iterable[str]) -> None:
        self._allowed_hosts: frozenset[str] = frozenset(
            _normalize_host(host) for host in allowed_hosts if host
        )
        self._allowed_schemes: frozenset[str] = frozenset(
            scheme.strip().lower() for scheme in allowed_schemes if scheme
        )
        refused = self._allowed_schemes & (_WEB_SCHEMES | _UNSAFE_SCHEMES)
        if refused:
            raise ValueError(
                f"Redirect schemes {sorted(refused)} cannot be allowlisted; "
                "list https hosts instead"
            )

    def rejection_reason(self, redirect_uri: str) -> str | None:
        """Why `redirect_uri` is refused, or None when it is allowed."""
        try:
            url = httpx2.URL(redirect_uri)
        except httpx2.InvalidURL:
            return "is not a valid URL"
        scheme = url.scheme.lower()
        if scheme in _UNSAFE_SCHEMES:
            return f"uses the {scheme}: scheme"
        if "#" in redirect_uri:
            return "has a fragment"
        if url.userinfo:
            return "has userinfo"
        if scheme in _WEB_SCHEMES:
            return self._web_rejection_reason(url)
        if scheme in self._allowed_schemes:
            return None
        return f"uses the {scheme or '(no)'} scheme, which is not on the allowlist"

    def _web_rejection_reason(self, url: httpx2.URL) -> str | None:
        host = _ascii_host(url)
        if host in _LOOPBACK_HOSTS:
            return None
        if url.scheme.lower() == "http":
            return "uses http on a host other than localhost, 127.0.0.1 or [::1]"
        if host not in self._allowed_hosts:
            return f"has host {host or '(none)'}, which is not on the allowlist"
        if url.port not in (None, _HTTPS_PORT):
            return f"uses port {url.port}, which is not {_HTTPS_PORT}"
        return None


def callback_label(redirect_uri: str) -> str:
    """Where a code sent to `redirect_uri` ends up, in words the person signing in can check."""
    url = httpx2.URL(redirect_uri)
    scheme = url.scheme.lower()
    if scheme not in _WEB_SCHEMES:
        return f"the {scheme} app on this computer"
    host = _ascii_host(url)
    if host in _LOOPBACK_HOSTS:
        return "an app on this computer"
    return host


def _ascii_host(url: httpx2.URL) -> str:
    """The host as the allowlist lists it: an international name in its punycode form, which
    is also how a browser shows one whose letters could pass for another's.
    """
    return _normalize_host(url.raw_host.decode("ascii"))


def _normalize_host(host: str) -> str:
    return host.strip().lower().removesuffix(".")


def _merge_hosts(base: Iterable[str], extra: Iterable[str]) -> tuple[str, ...]:
    """`base` then `extra`, each host once, in its first spelling."""
    merged: dict[str, str] = {}
    for host in (*base, *extra):
        key = _normalize_host(host)
        if key and key not in merged:
            merged[key] = host.strip()
    return tuple(merged.values())
