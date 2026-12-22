from pathlib import Path

import pytest
from pydantic import AnyHttpUrl, SecretStr, ValidationError
from pydantic_settings import SettingsError

from mcp_configs import (
    DiagnosticsDataPolicy,
    ElicitationSettings,
    ErrorDetailsPolicy,
    LogFormat,
    LoggingSettings,
    LogLevel,
    RateLimitSettings,
    RedisSettings,
    RetrySettings,
    ServerSettings,
    TraceExporter,
    TracingSettings,
    ZitadelSettings,
    from_environment,
)

SIGNING_KEY = "k" * 32


@pytest.mark.parametrize(
    ("environment", "endpoint"),
    [
        (
            {"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://c:4318/v1/traces"},
            "http://c:4318/v1/traces",
        ),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318/"}, "http://c:4318/v1/traces"),
        (
            {
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://traces:4318/t",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318",
            },
            "http://traces:4318/t",
        ),
        ({}, None),
    ],
    ids=["traces endpoint as given", "base endpoint with the traces path", "traces first", "none"],
)
def test_tracing_resolves_the_traces_endpoint_as_the_spec_does(
    monkeypatch: pytest.MonkeyPatch, environment: dict[str, str], endpoint: str | None
) -> None:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    assert TracingSettings().traces_endpoint == endpoint


def test_tracing_reads_an_endpoint_from_the_env_file() -> None:
    Path(".env").write_text("OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318\n")

    settings = TracingSettings()

    assert settings.exporter is TraceExporter.OTLP
    assert settings.traces_endpoint == "http://collector:4318/v1/traces"


@pytest.mark.parametrize("host", ["::1", "localhost"])
def test_server_settings_let_a_loopback_base_url_be_reached_by_any_loopback_name(
    host: str,
) -> None:
    settings = ServerSettings(host=host)

    assert set(settings.allowed_hosts) == {"localhost", "127.0.0.1", "[::1]"}


def test_tracing_is_off_unless_the_environment_turns_it_on() -> None:
    assert TracingSettings().exporter is TraceExporter.NONE


@pytest.mark.parametrize(
    ("environment", "exporter"),
    [
        ({"OTEL_TRACES_EXPORTER": "console"}, TraceExporter.CONSOLE),
        ({"OTEL_TRACES_EXPORTER": "none", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://c"}, None),
        ({"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://collector"}, TraceExporter.OTLP),
        ({"ENABLE_OPENTELEMETRY": "true"}, TraceExporter.OTLP),
        ({"ENABLE_OPENTELEMETRY": "true", "OTEL_SPAN_PROCESSOR": "console"}, TraceExporter.CONSOLE),
        ({"ENABLE_OPENTELEMETRY": "false", "OTEL_SPAN_PROCESSOR": "console"}, None),
    ],
)
def test_tracing_reads_the_standard_names_then_the_node_services_ones(
    monkeypatch: pytest.MonkeyPatch, environment: dict[str, str], exporter: TraceExporter | None
) -> None:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    assert TracingSettings().exporter is (exporter or TraceExporter.NONE)


def test_logging_defaults_to_info_and_conceals_diagnostics() -> None:
    settings = LoggingSettings()

    assert settings.log_level is LogLevel.INFO
    assert settings.library_log_levels == {}
    assert settings.unsafe_library_log_levels == {}
    assert settings.diagnostics_data_policy is DiagnosticsDataPolicy.CONCEAL
    assert not settings.discloses_diagnostics
    assert settings.error_details_policy is ErrorDetailsPolicy.REDACT
    assert not settings.discloses_error_details
    assert settings.log_format is LogFormat.JSON


def test_logging_reads_the_lowercase_level_the_charts_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("LOGS_DIAGNOSTICS_DATA_POLICY", "disclose")

    settings = LoggingSettings()

    assert settings.log_level is LogLevel.DEBUG
    assert settings.discloses_diagnostics


def test_logging_reads_the_diagnostics_policy_in_any_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOGS_DIAGNOSTICS_DATA_POLICY", "DISCLOSE")

    assert LoggingSettings().discloses_diagnostics


def test_logging_rejects_an_unknown_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "verbose")

    with pytest.raises(ValidationError):
        LoggingSettings()


def test_logging_reads_library_levels_as_json_in_any_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIBRARY_LOG_LEVELS", '{"httpx": "info", "sqlalchemy.engine": "WARNING"}')

    assert LoggingSettings().library_log_levels == {
        "httpx": LogLevel.INFO,
        "sqlalchemy.engine": LogLevel.WARNING,
    }


def test_logging_reads_unsafe_library_levels_as_json_in_any_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UNSAFE_LIBRARY_LOG_LEVELS", '{"sse_starlette": "debug"}')

    assert LoggingSettings().unsafe_library_log_levels == {"sse_starlette": LogLevel.DEBUG}


def test_logging_rejects_library_levels_that_are_not_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIBRARY_LOG_LEVELS", "httpx=INFO")

    with pytest.raises(SettingsError):
        LoggingSettings()


@pytest.mark.parametrize("levels", ['{"httpx": "verbose"}', '["httpx"]'])
def test_logging_rejects_library_levels_that_are_not_an_object_of_levels(
    monkeypatch: pytest.MonkeyPatch, levels: str
) -> None:
    monkeypatch.setenv("LIBRARY_LOG_LEVELS", levels)

    with pytest.raises(ValidationError):
        LoggingSettings()


def test_logging_reads_the_error_details_policy_in_any_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ERROR_DETAILS_POLICY", "Disclose")

    settings = LoggingSettings()

    assert settings.discloses_error_details
    assert not settings.discloses_diagnostics


def test_logging_rejects_an_unknown_error_details_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ERROR_DETAILS_POLICY", "conceal")

    with pytest.raises(ValidationError):
        LoggingSettings()


def test_retry_defaults_to_five_attempts_30_seconds_apart_on_429_and_503() -> None:
    settings = RetrySettings()

    assert (settings.max_attempts, settings.max_wait_seconds) == (5, 30)
    assert settings.statuses == frozenset({429, 503})


def test_retry_takes_another_prefix_for_a_second_upstream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BILLING_RETRY_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("UPSTREAM_RETRY_MAX_ATTEMPTS", "9")

    assert RetrySettings(_env_prefix="BILLING_RETRY_").max_attempts == 2  # pyright: ignore[reportCallIssue]


def test_redis_reads_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    url = from_environment(RedisSettings).url

    assert url.get_secret_value() == "redis://localhost:6379/0"


def test_redis_requires_a_url() -> None:
    with pytest.raises(ValidationError):
        from_environment(RedisSettings)


def test_redis_ignores_a_url_without_its_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("URL", "redis://elsewhere:6379/0")

    with pytest.raises(ValidationError):
        from_environment(RedisSettings)


def test_elicitation_waits_two_minutes_and_seals_per_process_by_default() -> None:
    settings = ElicitationSettings()

    assert settings.timeout_before_cancel_seconds == 120
    assert settings.request_state_keys == []


def test_elicitation_reads_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS", "45")

    assert ElicitationSettings().timeout_before_cancel_seconds == 45


def test_elicitation_reads_the_request_state_keys_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELICITATION_REQUEST_STATE_KEYS", f'["{"n" * 32}", "{"o" * 32}"]')

    settings = ElicitationSettings()

    assert [key.get_secret_value() for key in settings.request_state_keys] == ["n" * 32, "o" * 32]


def test_elicitation_rejects_a_request_state_key_under_32_characters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELICITATION_REQUEST_STATE_KEYS", '["short"]')

    with pytest.raises(ValidationError):
        ElicitationSettings()


def test_zitadel_derives_the_issuer_and_reads_the_org(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZITADEL_BASE_URL", "https://auth.example.com/")
    monkeypatch.setenv("ZITADEL_CLIENT_ID", "client")
    monkeypatch.setenv("ZITADEL_JWT_SIGNING_KEY", SIGNING_KEY)
    monkeypatch.setenv("ZITADEL_ORG_ID", "42")

    settings = from_environment(ZitadelSettings)

    assert settings.issuer == "https://auth.example.com"
    assert settings.config_url == "https://auth.example.com/.well-known/openid-configuration"
    assert settings.client_secret is None
    assert settings.org_id == "42"


def test_zitadel_requires_https_outside_localhost() -> None:
    with pytest.raises(ValidationError, match="must use https"):
        ZitadelSettings(
            base_url="http://auth.example.com",  # pyright: ignore[reportArgumentType]
            client_id="client",
            jwt_signing_key=SecretStr(SIGNING_KEY),
        )


def test_zitadel_allows_http_on_localhost() -> None:
    settings = ZitadelSettings(
        base_url="http://localhost:8080",  # pyright: ignore[reportArgumentType]
        client_id="client",
        jwt_signing_key=SecretStr(SIGNING_KEY),
    )

    assert settings.issuer == "http://localhost:8080"


def test_zitadel_rejects_a_short_signing_key() -> None:
    with pytest.raises(ValidationError):
        ZitadelSettings(
            base_url="https://auth.example.com",  # pyright: ignore[reportArgumentType]
            client_id="client",
            jwt_signing_key=SecretStr("short"),
        )


def test_server_settings_default_to_a_local_origin_and_the_inspector() -> None:
    settings = ServerSettings()

    assert settings.base_url == "http://127.0.0.1:8000"
    assert settings.allowed_hosts == ["localhost", "127.0.0.1", "[::1]"]
    assert settings.allowed_origins == ["http://localhost:6274"]
    assert settings.binds_to_loopback


def test_server_settings_allow_only_the_public_host_when_deployed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_BASE_URL", "https://weather.example.com")

    settings = ServerSettings()

    assert settings.allowed_hosts == ["weather.example.com"]
    assert settings.allowed_origins == []
    assert not settings.binds_to_loopback


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_server_settings_know_a_loopback_host(host: str) -> None:
    assert ServerSettings(host=host).binds_to_loopback


def test_server_settings_are_not_loopback_behind_a_tunnel_on_a_remote_base_url() -> None:
    settings = ServerSettings(host="127.0.0.1", mcp_base_url=AnyHttpUrl("https://tunnel.example"))

    assert not settings.binds_to_loopback


def test_server_settings_stay_loopback_on_a_loopback_base_url_with_a_port() -> None:
    settings = ServerSettings(host="127.0.0.1", mcp_base_url=AnyHttpUrl("http://127.0.0.1:9000"))

    assert settings.binds_to_loopback


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("https://weather.example.com/mcp", "bare origin"),
        ("http://weather.example.com", "requires HTTPS"),
    ],
)
def test_server_settings_reject_a_base_url_that_is_not_a_public_https_origin(
    url: str, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ServerSettings(mcp_base_url=AnyHttpUrl(url))


def test_rate_limit_defaults_to_60_tool_calls_a_minute() -> None:
    settings = RateLimitSettings()

    assert (settings.tool_calls_per_window, settings.window_seconds) == (60, 60)


def test_rate_limit_reads_the_limit_and_window_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW", "120")
    monkeypatch.setenv("MCP_RATE_LIMIT_WINDOW_SECONDS", "30")

    settings = RateLimitSettings()

    assert (settings.tool_calls_per_window, settings.window_seconds) == (120, 30)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW", "0"),
        ("MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW", "-1"),
        ("MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW", "sixty"),
        ("MCP_RATE_LIMIT_WINDOW_SECONDS", "0"),
    ],
)
def test_rate_limit_rejects_a_value_that_cannot_limit(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        RateLimitSettings()


def test_logging_reads_the_log_format_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_FORMAT", "Pretty")

    assert LoggingSettings().log_format is LogFormat.PRETTY
