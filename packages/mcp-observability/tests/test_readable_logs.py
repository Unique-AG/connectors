import io
import logging
import re
from collections.abc import Iterator
from typing import override

import pytest
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LogFormat
from mcp_configs import LoggingSettings

from mcp_observability import SecretRedaction
from mcp_observability import configure_logging

_log = logging.getLogger("tests.readable")
_PRETTY = LoggingSettings(log_format=LogFormat.PRETTY)
_ANSI = "\x1b["


class _Terminal(io.StringIO):
    @override
    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def root_handlers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("NO_COLOR", raising=False)
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    root.handlers = []
    yield
    root.handlers, root.level = handlers, level


def _written(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().err


class TestReadableLine:
    def test_a_line_shows_time_level_logger_message_and_extras(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.info("Sold an item", extra={"item_count": 3, "shop": "kiosk"})

        assert re.fullmatch(
            r"\d\d:\d\d:\d\d\.\d{3} INFO  tests\.readable Sold an item  item_count=3  shop=kiosk\n",
            _written(capsys),
        )

    def test_a_secret_is_redacted_as_in_the_json_line(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        secret = "kiosk-api-key-0123456789"
        configure_logging(
            _PRETTY, own_loggers=("tests",), redaction=SecretRedaction(secrets=(secret,))
        )

        _log.info("Called with %s", secret, extra={"api_key": "opaque", "note": secret})

        written = _written(capsys)
        assert secret not in written
        assert "opaque" not in written
        assert "Called with [Redacted]" in written

    def test_an_exception_shows_its_stack_below_its_line_without_its_message(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(_PRETTY, own_loggers=("tests",))

        try:
            raise ValueError("bad input")
        except ValueError:
            _log.exception("Sale failed")

        first, *stack = _written(capsys).splitlines()
        assert first.endswith("ERROR tests.readable Sale failed  error_type=ValueError")
        assert stack[0] == "Traceback (most recent call last):"
        assert stack[-1] == "ValueError"

    def test_a_disclosed_exception_shows_its_message_too(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = LoggingSettings(
            log_format=LogFormat.PRETTY, error_details_policy=ErrorDetailsPolicy.DISCLOSE
        )
        configure_logging(settings, own_loggers=("tests",))

        try:
            raise ValueError("bad input")
        except ValueError:
            _log.exception("Sale failed")

        assert _written(capsys).splitlines()[-1] == "ValueError: bad input"


class TestColour:
    def test_a_terminal_gets_colour(self, monkeypatch: pytest.MonkeyPatch) -> None:
        terminal = _Terminal()
        monkeypatch.setattr("sys.stderr", terminal)
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.warning("Low stock")

        assert _ANSI in terminal.getvalue()

    def test_a_terminal_with_no_color_set_gets_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        terminal = _Terminal()
        monkeypatch.setattr("sys.stderr", terminal)
        monkeypatch.setenv("NO_COLOR", "1")
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.warning("Low stock")

        assert _ANSI not in terminal.getvalue()

    def test_a_stream_that_is_not_a_terminal_gets_none(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.warning("Low stock")

        assert _ANSI not in _written(capsys)


def test_json_stays_the_default(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(LoggingSettings(), own_loggers=("tests",))

    _log.info("Sold an item")

    assert _written(capsys).startswith('{"level": 30')
