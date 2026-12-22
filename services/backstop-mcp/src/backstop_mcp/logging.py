"""Logging and tracing via `mcp_observability`, with this deployment's secrets and pseudonym key."""

import hashlib
import hmac

from mcp_configs import LoggingSettings
from mcp_observability import (
    SecretRedaction,
    configure_identifiable_values,
    configure_observability,
)
from sqlalchemy import make_url

# Versioned so the pseudonym key can be rotated without rotating the encryption key.
_PSEUDONYM_LABEL = b"backstop-mcp/log-pseudonyms/v1"


def configure_telemetry(
    settings: LoggingSettings, *, version: str, encryption_key: bytes, database_url: str
) -> None:
    """Before anything logs. The encryption key and the password of `database_url` are redacted
    from every line, and identifying values are keyed with a secret derived from the encryption
    key. Tracing is off unless an OTEL_* variable turns it on."""
    database_password = make_url(database_url).password
    secrets = (encryption_key.decode(), *([database_password] if database_password else []))
    configure_observability(
        service_name="backstop-mcp",
        service_version=version,
        own_loggers=("backstop_mcp",),
        logging=settings,
        redaction=SecretRedaction(secrets=secrets),
    )
    configure_identifiable_values(settings, secret=_pseudonym_secret(encryption_key))


def _pseudonym_secret(encryption_key: bytes) -> bytes:
    """A key for pseudonyms alone, derived from the encryption key and never the key itself."""
    return hmac.new(encryption_key, _PSEUDONYM_LABEL, hashlib.sha256).digest()
