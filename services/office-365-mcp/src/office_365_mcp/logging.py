import logging
import re
from typing import override
from urllib.parse import parse_qs, unquote, urlsplit

from mcp_configs import LoggingSettings, LogLevel
from mcp_observability import DEFAULT_SECRET_PATTERNS, SecretRedaction
from mcp_observability import configure_logging as configure_pino_logging

from office_365_mcp.config import DatabaseConfig, EntraConfig


def _either_spelling(name: str) -> str:
    return "".join(
        f"(?i:{re.escape(letter)}|%{ord(letter.lower()):02x}|%{ord(letter.upper()):02x})"
        for letter in name
    )


def _alternatives(names: tuple[str, ...]) -> str:
    return "|".join(_either_spelling(name) for name in names)


_NAME_CHARACTER = r"(?:[A-Za-z0-9_.\[\]+-]|%(?!26|3[DdFf])[0-9A-Fa-f]{2})"
_SENSITIVE_NAME_PARTS = _alternatives(("token", "key", "secret", "password", "auth"))
_SENSITIVE_WHOLE_NAMES = _alternatives(("code", "state", "login_hint", "login-hint", "loginhint"))
_SENSITIVE_QUERY_NAME = (
    rf"(?:(?={_NAME_CHARACTER}*?(?:{_SENSITIVE_NAME_PARTS}))(?>{_NAME_CHARACTER}+)"
    + rf"|{_SENSITIVE_WHOLE_NAMES})"
)
_SENSITIVE_QUERY_PATTERNS = (
    re.compile(rf'[?&#;]{_SENSITIVE_QUERY_NAME}(?:=|%3[Dd])(?P<secret>[^\s&#"]+)'),
    re.compile(
        rf'(?:%3[Ff]|%26){_SENSITIVE_QUERY_NAME}(?:=|%3[Dd])(?P<secret>(?:(?!%26)[^\s&#"])+)'
    ),
)
_LIBRARY_LOG_LEVELS = {
    "azure.core.pipeline.policies.http_logging_policy": LogLevel.WARNING,
    "hpack": LogLevel.WARNING,
    "sse_starlette": LogLevel.WARNING,
}


class _UniqueMcpToolCallLines(logging.Filter):
    @override
    def filter(self, record: logging.LogRecord) -> bool:
        kind: object = getattr(record, "kind", None)
        return kind != "tool"


def configure_logging(
    settings: LoggingSettings, *, entra_config: EntraConfig, database_config: DatabaseConfig
) -> None:
    url = urlsplit(str(database_config.url or ""))
    database_passwords = (
        *([database_config.password] if database_config.password else []),
        *([unquote(url.password)] if url.password else []),
        *parse_qs(url.query).get("password", []),
    )
    secrets = (entra_config.client_secret.get_secret_value(), *database_passwords)
    library_log_levels = {**_LIBRARY_LOG_LEVELS, **settings.library_log_levels}
    configure_pino_logging(
        settings.model_copy(update={"library_log_levels": library_log_levels}),
        own_loggers=("office_365_mcp",),
        redaction=SecretRedaction(
            secrets=secrets, patterns=(*DEFAULT_SECRET_PATTERNS, *_SENSITIVE_QUERY_PATTERNS)
        ),
    )
    unique_mcp = logging.getLogger("unique_mcp")
    if not any(isinstance(existing, _UniqueMcpToolCallLines) for existing in unique_mcp.filters):
        unique_mcp.addFilter(_UniqueMcpToolCallLines())
