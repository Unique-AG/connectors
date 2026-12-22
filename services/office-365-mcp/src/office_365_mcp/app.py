import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from mcp_configs import LoggingSettings, RateLimitSettings
from mcp_observability import (
    McpCallMetricsMiddleware,
    RateLimitMiddleware,
    RedactToolCallSecretsMiddleware,
    SecretRedaction,
    ToolCallObservabilityMiddleware,
    access_token_subject,
    configure_observability,
    mount_ops_routes,
    observability_http_middleware,
)
from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware
from opentelemetry.metrics import NoOpMeterProvider
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse

from office_365_mcp.auth import build_auth, build_oauth_storage
from office_365_mcp.cardinality import BoundedRequestMiddleware
from office_365_mcp.config import AppConfig, DatabaseConfig, EntraConfig, SurfaceConfig
from office_365_mcp.graph_client import (
    GRAPH_STATUSES,
    GraphSettings,
    create_graph_transport,
    start_operation_series,
)
from office_365_mcp.graph_operations import GraphOperationMiddleware, start_tool_outcomes
from office_365_mcp.server import (
    SpendAnsweredState,
    admin_consent_url,
    ready_response,
    request_state_security,
    surface_manifest,
)
from office_365_mcp.server_icons import SERVER_ICONS
from office_365_mcp.shared.seam import GraphAdviceMiddleware
from office_365_mcp.tools import graph_advice, register_tools, resolve
from office_365_mcp.tracing import TraceContextCaptureMiddleware, TraceContextRestoreMiddleware

__all__ = ["create_app"]

logger = logging.getLogger(__name__)


def create_app(
    config: AppConfig | None = None,
    database_config: DatabaseConfig | None = None,
    entra_config: EntraConfig | None = None,
    surface_config: SurfaceConfig | None = None,
    rate_limit: RateLimitSettings | None = None,
    logging_settings: LoggingSettings | None = None,
) -> Starlette:
    """Compose the app. Every long-lived object is built once and injected."""
    config = config or AppConfig()
    database_config = database_config or DatabaseConfig()
    entra_config = entra_config or EntraConfig()  # pyright: ignore[reportCallIssue]
    surface_config = surface_config or SurfaceConfig()

    # Here rather than in `main.py`: everything below depends on a tracer provider, and tests call
    # `create_app()` too. Tracing stays off unless an `OTEL_*` variable turns it on, so tests stay
    # untraced.
    configure_observability(
        service_name="office-365-mcp",
        service_version=config.version,
        own_loggers=("office_365_mcp",),
        logging=logging_settings or LoggingSettings(),
        redaction=SecretRedaction(
            secrets=(entra_config.client_secret.get_secret_value(), *database_config.passwords())
        ),
    )

    # Resolved once: the scopes sign-in asks for and the modules that get registered come from the
    # same resolution, and a permission not requested at sign-in cannot be redeemed by a later call.
    selection = resolve(presets=surface_config.tools_preset, enabled=surface_config.tools_enabled)

    oauth_storage = build_oauth_storage(entra_config, database_config)
    auth = build_auth(
        entra_config,
        base_url=config.issuer,
        client_storage=oauth_storage,
        graph_scopes=selection.graph_scopes,
    )
    # Built here, not inside `graph_client/`, which can be told its timeout budget but is never
    # configured (rule 2 in `tests/test_layering.py`).
    graph_transport = create_graph_transport(
        GraphSettings(
            request_timeout_seconds=config.graph_request_timeout_seconds,
            connect_timeout_seconds=config.graph_connect_timeout_seconds,
            max_retries=config.graph_max_retries,
        )
    )

    @asynccontextmanager
    async def lifespan(server: FastMCP) -> AsyncGenerator[None]:
        # In the lifespan, not above: the manifest reads the registered tools' own prose, readable
        # only once they are registered and awaitable only here.
        logger.info(await surface_manifest(server, selection, version=config.version))
        try:
            yield
        finally:
            await auth.close_obo_credentials()
            # Neither `graph_transport` nor `oauth_storage` is closed. `graph_transport.aclose()`
            # is a no-op: the SDK's `AsyncGraphTransport` defines no `aclose` and inherits httpx's,
            # whose body is `pass` (microsoft/kiota-python#494, open). Both pools end with the
            # process.

    mcp = FastMCP(
        "Office 365 MCP",
        version=config.version,
        icons=SERVER_ICONS,
        auth=auth,
        mask_error_details=True,
        request_state_security=request_state_security(),
        # Earlier in this list is further out. The pieces of `observability_mcp_middleware()`,
        # placed by hand: the call metrics go inside the advice, so they count a failure as it
        # happened, not as the advice words it. They go outside the rate limiter, so they count its
        # refusals, and the Graph counters go inside it (`test_error_mapping.py`).
        #
        # Outermost: the caller's access token redacted from every line, and one line per tool
        # call. Then the advice one, so a client reads the polished refusal. The tool-call line
        # logs that refusal, and the Graph error stays in its cause chain.
        middleware=[
            RedactToolCallSecretsMiddleware(),
            ToolCallObservabilityMiddleware(),
            GraphAdviceMiddleware(graph_advice(selection)),
            SpendAnsweredState(),
            TraceContextRestoreMiddleware(),
            McpCallMetricsMiddleware(),
            *(
                [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
                if rate_limit is not None
                else []
            ),
            GraphOperationMiddleware(),
        ],
        lifespan=lifespan,
    )
    register_tools(mcp, graph_transport, selection)
    start_operation_series(selection.tools, statuses=GRAPH_STATUSES)
    start_tool_outcomes(selection.tools)

    mount_ops_routes(mcp)

    @mcp.custom_route("/ready", methods=["GET"])
    async def ready(_request: Request) -> JSONResponse:
        return await ready_response(oauth_storage)

    @mcp.custom_route("/manifest", methods=["GET"])
    async def manifest(_request: Request) -> PlainTextResponse:
        """Unauthenticated on purpose, and it leaks nothing: the same scope list is already in the
        authorize URL every user's browser is sent to."""
        return PlainTextResponse(await surface_manifest(mcp, selection, version=config.version))

    @mcp.custom_route("/admin/consent", methods=["GET"])
    async def admin_consent(_request: Request) -> RedirectResponse:
        """Unauthenticated on purpose, with a fixed target and no request input: the client id and
        scope list are already in the authorize URL every user's browser is sent to."""
        return RedirectResponse(
            admin_consent_url(
                tenant_id=entra_config.tenant_id,
                client_id=entra_config.client_id,
                selection=selection,
                redirect_uri=str(config.admin_consent_redirect_uri),
            )
        )

    # Outside-in and load-bearing: `OpenTelemetryMiddleware` must have made the request's server
    # span current before `TraceContextCaptureMiddleware` records the context, or every MCP span is
    # parented to the request's parent instead of the request. See `tracing.py`.
    return mcp.http_app(
        middleware=[
            # First: the request id, the bearer token redacted from every line, and the HTTP
            # metrics, so a request that never reaches the app is still identifiable in the logs.
            *observability_http_middleware(),
            # Then, so nothing below can turn a client-chosen path into a span name or attribute,
            # while the lines above keep the path the client really asked for. See `cardinality.py`.
            Middleware(BoundedRequestMiddleware),
            # Spans only: the HTTP metrics above already time every request.
            Middleware(OpenTelemetryMiddleware, meter_provider=NoOpMeterProvider()),
            Middleware(TraceContextCaptureMiddleware),
        ],
        session_idle_timeout=config.session_idle_timeout_seconds,
    )
