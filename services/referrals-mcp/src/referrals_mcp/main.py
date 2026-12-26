# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from functools import partial
import logging

from cryptography.fernet import Fernet
import httpx2
from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import ServerSettings
from mcp_configs.hosts import LOCAL_HOSTS
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction

from referrals_mcp.contexts import CreditSettings
from referrals_mcp.contexts import handle_key
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import WebSearchSettings
from referrals_mcp.mcp import AuthMode
from referrals_mcp.mcp import AuthSettings
from referrals_mcp.mcp import ClientAuthSettings
from referrals_mcp.mcp import create_server
from referrals_mcp.mcp import CreditServing
from referrals_mcp.mcp import run_server
from referrals_mcp.mcp import StaticClientAuthProvider
from referrals_mcp.persistence import open_persistence
from referrals_mcp.persistence import PersistenceSettings
from referrals_mcp.upstream import StripeSettings
from referrals_mcp.upstream import UpstreamSettings

_LOGGER = logging.getLogger(__name__)


def main(transport: httpx2.AsyncBaseTransport | None = None) -> None:
    """`transport` stands in for unique-api, as `scripts/serve_mock.py` passes one."""
    server_settings = ServerSettings()
    jobs = from_environment(JobSettings)
    _check_keep_chats(server_settings, jobs)
    upstream = from_environment(UpstreamSettings)
    persistence = PersistenceSettings()
    # Read only in client mode, so a server on loopback starts without its variables.
    client = (
        from_environment(ClientAuthSettings) if AuthSettings().mode is AuthMode.CLIENT else None
    )
    charging = _credits(server_settings, client)
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="referrals-mcp",
        own_loggers=("referrals_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(
            secrets=_secrets(client, upstream, persistence, charging=charging)
        ),
    )
    if jobs.keep_chats:
        _LOGGER.warning("JOBS_KEEP_CHATS is on: every space chat stays in Unique")
    auth = (
        StaticClientAuthProvider(base_url=server_settings.base_url, settings=client)
        if client is not None
        else None
    )
    server = create_server(
        upstream,
        open_persistence=partial(open_persistence, persistence),
        jobs=jobs,
        network=from_environment(NetworkSettings),
        web_search=WebSearchSettings(),
        auth=auth,
        # Without sign-in the server is on loopback, and its job ids last as long as the process.
        handle_key=Fernet.generate_key()
        if client is None
        else handle_key(client.token_signing_key.get_secret_value()),
        client_caps={} if client is None else client.max_running_jobs(),
        charging=charging,
        transport=transport,
    )
    run_server(server, server_settings)


def _check_keep_chats(server: ServerSettings, jobs: JobSettings) -> None:
    """Kept chats name the people researched, so only a server that listens on loopback, one
    on a developer's machine, keeps them. Its MCP_BASE_URL may be a tunnel to a client.
    """
    if jobs.keep_chats and server.host not in LOCAL_HOSTS:
        raise RuntimeError(
            "JOBS_KEEP_CHATS keeps every space chat in Unique, so it only works on a server "
            f"that listens on loopback, not on HOST={server.host}."
        )


def _credits(server: ServerSettings, client: ClientAuthSettings | None) -> CreditServing | None:
    settings = CreditSettings()
    if not settings.enabled:
        return None
    if client is None:
        raise RuntimeError("CREDITS_ENABLED charges signed-in clients: set MCP_AUTH_MODE=client.")
    return CreditServing(
        settings=settings, stripe=from_environment(StripeSettings), base_url=server.base_url
    )


def _secrets(
    client: ClientAuthSettings | None,
    upstream: UpstreamSettings,
    persistence: PersistenceSettings,
    *,
    charging: CreditServing | None,
) -> tuple[str, ...]:
    """Every secret the deployment configures. Add each new one here."""
    secrets = [] if upstream.api_key is None else [upstream.api_key.get_secret_value()]
    secrets += persistence.passwords()
    if client is not None:
        secrets += [client.secret(registered) for registered in client.clients]
        secrets.append(client.token_signing_key.get_secret_value())
    if charging is not None and charging.settings.account_key is not None:
        secrets.append(charging.settings.account_key.get_secret_value())
        secrets.append(charging.stripe.secret_key.get_secret_value())
        secrets.append(charging.stripe.webhook_secret.get_secret_value())
    return tuple(secrets)


if __name__ == "__main__":
    main()
