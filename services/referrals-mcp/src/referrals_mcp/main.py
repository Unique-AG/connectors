# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

import logging

from cryptography.fernet import Fernet
from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import ServerSettings
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction

from referrals_mcp.contexts import handle_key
from referrals_mcp.contexts import JobSettings
from referrals_mcp.contexts import NetworkSettings
from referrals_mcp.contexts import ReportSettings
from referrals_mcp.mcp import AuthMode
from referrals_mcp.mcp import AuthSettings
from referrals_mcp.mcp import ClientAuthSettings
from referrals_mcp.mcp import create_server
from referrals_mcp.mcp import run_server
from referrals_mcp.mcp import StaticClientAuthProvider
from referrals_mcp.upstream import UpstreamSettings

_LOGGER = logging.getLogger(__name__)


def main() -> None:
    server_settings = ServerSettings()
    jobs = from_environment(JobSettings)
    _check_keep_chats(server_settings, jobs)
    upstream = from_environment(UpstreamSettings)
    # Read only in client mode, so a server on loopback starts without its variables.
    client = (
        from_environment(ClientAuthSettings) if AuthSettings().mode is AuthMode.CLIENT else None
    )
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="referrals-mcp",
        own_loggers=("referrals_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(secrets=_secrets(client, upstream)),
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
        jobs=jobs,
        reports=from_environment(ReportSettings),
        network=from_environment(NetworkSettings),
        auth=auth,
        # Without sign-in the server is on loopback, and its job ids last as long as the process.
        handle_key=Fernet.generate_key()
        if client is None
        else handle_key(client.token_signing_key.get_secret_value()),
    )
    run_server(server, server_settings)


def _check_keep_chats(server: ServerSettings, jobs: JobSettings) -> None:
    """Kept chats name the people researched, so only a server on loopback keeps them."""
    if jobs.keep_chats and not server.binds_to_loopback:
        raise RuntimeError(
            "JOBS_KEEP_CHATS keeps every space chat in Unique, so it only works on a server on "
            f"loopback, not on HOST={server.host} with MCP_BASE_URL={server.base_url}."
        )


def _secrets(client: ClientAuthSettings | None, upstream: UpstreamSettings) -> tuple[str, ...]:
    """Every secret the deployment configures. Add each new one here."""
    secrets = [] if upstream.api_key is None else [upstream.api_key.get_secret_value()]
    if client is not None:
        secrets += [
            client.client_secret.get_secret_value(),
            client.token_signing_key.get_secret_value(),
        ]
    return tuple(secrets)


if __name__ == "__main__":
    main()
