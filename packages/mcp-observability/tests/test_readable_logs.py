import io
import json
import logging
import re
from collections.abc import Iterator
from typing import override

import pytest
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LogFormat
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel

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


def _configure_on_terminal(
    monkeypatch: pytest.MonkeyPatch,
    settings: LoggingSettings = _PRETTY,
    *,
    colour: bool = False,
    redaction: SecretRedaction | None = None,
) -> _Terminal:
    """stderr as a terminal, set in the test itself: pytest restores its own capture between a
    fixture and the test. Without colour, unless asked, so a line reads as plain text."""
    stream = _Terminal()
    monkeypatch.setattr("sys.stderr", stream)
    if not colour:
        monkeypatch.setenv("NO_COLOR", "1")
    configure_logging(settings, own_loggers=("tests",), redaction=redaction)
    return stream


class TestReadableLine:
    def test_a_line_shows_time_level_logger_message_and_extras(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        _log.info("Sold an item", extra={"item_count": 3, "shop": "kiosk"})

        assert re.fullmatch(
            r"\d\d:\d\d:\d\d\.\d{3} INFO  tests\.readable Sold an item  item_count=3  shop=kiosk\n",
            terminal.getvalue(),
        )

    def test_a_registered_value_is_redacted_as_in_the_json_line(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        registered = "kiosk-value-0123456789"
        terminal = _configure_on_terminal(
            monkeypatch, redaction=SecretRedaction(secrets=(registered,))
        )

        _log.info("Called with %s", registered, extra={"note": registered})

        written = terminal.getvalue()
        assert registered not in written
        assert "Called with [Redacted]  note=[Redacted]" in written

    def test_control_characters_are_shown_escaped_on_one_line(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        _log.info("Looked up %s", "a\nb", extra={"order_id": "7\x1b[2J"})

        (line,) = terminal.getvalue().splitlines()
        assert line.endswith(r"Looked up a\nb  order_id=7\x1b[2J")
        assert _ANSI not in line

    def test_a_field_name_with_control_characters_is_shown_escaped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        _log.info("Looked up", extra={"a\nb\x1b[2J": "7"})

        (line,) = terminal.getvalue().splitlines()
        assert line.endswith(r"Looked up  a\nb\x1b[2J=7")
        assert _ANSI not in line

    @pytest.mark.parametrize("unprintable", ["\x9b", "\u202e", "\u2028"])
    def test_a_character_that_does_not_print_is_shown_escaped(
        self, monkeypatch: pytest.MonkeyPatch, unprintable: str
    ) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        _log.info("Looked up %s", f"a{unprintable}b", extra={"order_id": f"7{unprintable}"})

        written = terminal.getvalue()
        escaped = repr(unprintable)[1:-1]
        assert unprintable not in written
        assert written.endswith(f"Looked up a{escaped}b  order_id=7{escaped}\n")

    def test_an_exception_shows_its_stack_below_its_line_without_its_message(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        try:
            raise ValueError("bad input")
        except ValueError:
            _log.exception("Sale failed")

        first, *stack = terminal.getvalue().splitlines()
        assert first.endswith("ERROR tests.readable Sale failed  error_type=ValueError")
        assert stack[0] == "Traceback (most recent call last):"
        assert stack[-1] == "ValueError"

    def test_a_disclosed_exception_shows_its_message_too(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = LoggingSettings(
            log_level=LogLevel.DEBUG,
            log_format=LogFormat.PRETTY,
            error_details_policy=ErrorDetailsPolicy.DISCLOSE,
        )
        terminal = _configure_on_terminal(monkeypatch, settings)

        try:
            raise ValueError("bad input")
        except ValueError:
            _log.debug("Sale failed", exc_info=True)

        assert terminal.getvalue().splitlines()[-1] == "ValueError: bad input"


class TestWhenItApplies:
    def test_a_terminal_gets_colour(self, monkeypatch: pytest.MonkeyPatch) -> None:
        terminal = _configure_on_terminal(monkeypatch, colour=True)

        _log.warning("Low stock")

        assert _ANSI in terminal.getvalue()

    def test_a_terminal_with_no_color_set_gets_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        terminal = _configure_on_terminal(monkeypatch)

        _log.warning("Low stock")

        assert _ANSI not in terminal.getvalue()

    def test_a_stream_that_cannot_tell_whether_it_is_a_terminal_gets_json(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Unsure(io.StringIO):
            @override
            def isatty(self) -> bool:
                raise OSError("closed")

        stream = _Unsure()
        monkeypatch.setattr("sys.stderr", stream)
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.info("Sold an item")

        assert json.loads(stream.getvalue())["msg"] == "Sold an item"

    def test_output_that_is_not_a_terminal_stays_json(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(_PRETTY, own_loggers=("tests",))

        _log.info("Sold an item")

        assert json.loads(capsys.readouterr().err)["msg"] == "Sold an item"

    def test_json_on_a_terminal_stays_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        terminal = _configure_on_terminal(monkeypatch, LoggingSettings(log_format=LogFormat.JSON))

        _log.info("Sold an item")

        assert json.loads(terminal.getvalue())["msg"] == "Sold an item"
