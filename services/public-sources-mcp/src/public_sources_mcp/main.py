# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from mcp_configs import from_environment
from mcp_configs import LoggingSettings
from mcp_configs import ServerSettings
from mcp_observability import configure_observability
from mcp_observability import SecretRedaction

from public_sources_mcp.contexts import ReportSettings
from public_sources_mcp.mcp import AuthMode
from public_sources_mcp.mcp import AuthSettings
from public_sources_mcp.mcp import ClientAuthSettings
from public_sources_mcp.mcp import create_server
from public_sources_mcp.mcp import run_server
from public_sources_mcp.mcp import StaticClientAuthProvider
from public_sources_mcp.upstream import UpstreamSettings


def main() -> None:
    server_settings = ServerSettings()
    # Read only in client mode, so a server on loopback starts without its variables.
    client = (
        from_environment(ClientAuthSettings) if AuthSettings().mode is AuthMode.CLIENT else None
    )
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="public-sources-mcp",
        own_loggers=("public_sources_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(secrets=_secrets(client)),
    )
    auth = (
        StaticClientAuthProvider(base_url=server_settings.base_url, settings=client)
        if client is not None
        else None
    )
    server = create_server(
        from_environment(UpstreamSettings), from_environment(ReportSettings), auth=auth
    )
    run_server(server, server_settings)


def _secrets(client: ClientAuthSettings | None) -> tuple[str, ...]:
    """Every secret the deployment configures. Add each new one here."""
    if client is None:
        return ()
    return (client.client_secret.get_secret_value(), client.token_signing_key.get_secret_value())


if __name__ == "__main__":
    main()
