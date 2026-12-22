import json
import logging
from collections.abc import Iterator
from typing import cast

import pytest
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel

from mcp_observability import SecretRedaction
from mcp_observability import configure_observability

_log = logging.getLogger("tests.defaults")


@pytest.fixture(autouse=True)
def root_handlers() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    root.handlers = []
    yield
    root.handlers, root.level = handlers, level


def test_configure_observability_logs_at_the_level_and_with_the_redaction_given(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_observability(
        service_name="mcp-observability",
        own_loggers=("tests",),
        logging=LoggingSettings(log_level=LogLevel.WARNING),
        redaction=SecretRedaction(secrets=("kyckr-api-key-0123456789",)),
    )

    _log.info("hidden")
    _log.warning("Called with %s", "kyckr-api-key-0123456789")

    (line,) = [
        cast(dict[str, object], json.loads(line)) for line in capsys.readouterr().err.splitlines()
    ]
    assert line["msg"] == "Called with [Redacted]"
