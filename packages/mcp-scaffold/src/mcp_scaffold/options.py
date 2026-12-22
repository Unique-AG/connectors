"""What a new MCP asks for: its name, what it talks to, what it stores and how its users sign in.
Any other auth the `new-mcp` skill works out with the user once the MCP exists."""

import re
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, StringConstraints, field_validator, model_validator


class Upstream(StrEnum):
    """`openapi` is mcp-openapi's typed client over the vendor's spec. `custom` is a small HTTP
    client to start from, which the agent shapes to the upstream with the user."""

    OPENAPI = "openapi"
    CUSTOM = "custom"


class Persistence(StrEnum):
    POSTGRES = "postgres"
    REDIS = "redis"


class Auth(StrEnum):
    """`credentials`: each user signs in with their own username and secret for the upstream,
    which the MCP verifies with it, keeps encrypted in Postgres, and sends on that user's calls.
    `zitadel`: each user signs in with Zitadel through mcp-auth, and the MCP calls the upstream
    with its own credentials. The sign-ins are kept in Postgres with `--persistence postgres`, and
    otherwise in memory, which loses them on every restart."""

    CREDENTIALS = "credentials"
    ZITADEL = "zitadel"


class Options(BaseModel):
    name: str
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    # None when the MCP calls no system of its own, such as one that only works over its storage.
    upstream: Upstream | None = None
    # The vendor's OpenAPI spec, a path or an http(s) URL. Only an OpenAPI upstream has one.
    spec: str | None = None
    # Empty when the MCP stores nothing.
    persistence: frozenset[Persistence] = frozenset()
    # None when the MCP starts without sign-in.
    auth: Auth | None = None

    @field_validator("name")
    @classmethod
    def _kebab_case_ending_in_mcp(cls, name: str) -> str:
        """The `-mcp` suffix also keeps the package name from being a Python keyword."""
        if not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*-mcp", name):
            raise ValueError("must be kebab-case and end in -mcp, e.g. weather-mcp")
        if len(name) > _MAX_NAME_LENGTH:
            raise ValueError(
                f"must be at most {_MAX_NAME_LENGTH} characters, so every Kubernetes name the "
                "chart derives from it fits in 63"
            )
        return name

    @field_validator("description")
    @classmethod
    def _one_line(cls, description: str) -> str:
        """INSTRUCTIONS wraps a newline into a space, while pyproject.toml, Chart.yaml and
        AGENTS.md would keep it."""
        if re.search(r"[\x00-\x1f\x7f-\x9f]", description):
            raise ValueError("must be one line, without a control character such as a newline")
        return description

    @model_validator(mode="after")
    def _spec_only_for_openapi(self) -> Self:
        if (self.upstream is Upstream.OPENAPI) != (self.spec is not None):
            raise ValueError("--spec goes with --upstream openapi, and only it")
        return self

    @model_validator(mode="after")
    def _credentials_need_an_upstream_and_postgres(self) -> Self:
        if self.auth is Auth.CREDENTIALS and (
            self.upstream is None or Persistence.POSTGRES not in self.persistence
        ):
            raise ValueError(
                "--auth credentials needs an --upstream to check them with, and --persistence "
                "postgres to keep them in"
            )
        return self

    @property
    def package(self) -> str:
        return self.name.replace("-", "_")

    @property
    def title(self) -> str:
        return self.name.replace("-", " ").title().replace("Mcp", "MCP")

    @property
    def credentials(self) -> bool:
        return self.auth is Auth.CREDENTIALS

    @property
    def zitadel(self) -> bool:
        return self.auth is Auth.ZITADEL

    @property
    def opens_upstream(self) -> bool:
        return self.upstream is not None

    @property
    def opens_persistence(self) -> bool:
        return bool(self.persistence)

    @property
    def stores(self) -> list[Persistence]:
        """The persistence choices in a fixed order, so generated code does not depend on it."""
        return sorted(self.persistence)


# The longest name the chart derives is `<name>-kubernetes-application-alerts`, and 63
# characters is the most a Kubernetes name that is a DNS label holds.
_MAX_NAME_LENGTH = 63 - len("-kubernetes-application-alerts")
