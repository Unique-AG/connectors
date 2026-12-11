"""Pino-JSON logs on stderr, which Loki parses under the `pino-json` label, or with
`LOG_FORMAT=pretty` one readable line per record on a local terminal."""

import copy
import json
import logging
import os
import re
import sys
import traceback
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Sequence
from datetime import datetime
from functools import partial
from types import TracebackType
from typing import cast
from typing import override

from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LogFormat
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel
from opentelemetry import trace

from mcp_observability.correlation import CORRELATION_FIELDS
from mcp_observability.correlation import correlation_fields
from mcp_observability.failed_fields import FAILED_FIELDS_SHOWN
from mcp_observability.failed_fields import failed_fields
from mcp_observability.field_redaction import FieldRedactor
from mcp_observability.ops import OPS_PATHS
from mcp_observability.redaction import SecretRedaction
from mcp_observability.redaction import SecretRedactor
from mcp_observability.redaction import failed_line
from mcp_observability.stacktrace import scrub_stacktrace

# The level each logger that writes payloads, and every child logger under it, stays at or above.
# A child, such as `sse_starlette.sse`, is usually the one that writes. Each floor sits above the
# level the payload is written at, with headroom for an INFO payload line a new version may add.
_PAYLOAD_LOGGER_FLOORS: dict[str, LogLevel] = {
    # DEBUG: each event body, which is the tool result, and each ping.
    "sse_starlette": LogLevel.WARNING,
    # DEBUG: each HTTP/2 header it encodes or decodes, the request path included.
    "hpack": LogLevel.WARNING,
    # DEBUG: each connection and request trace event.
    "httpcore": LogLevel.WARNING,
    # INFO: each request line, with its URL and query string.
    "httpx": LogLevel.WARNING,
    "httpx2": LogLevel.WARNING,
    # INFO, or the level a caller passes as `http_logging_level`: each request URL and header.
    "azure.core.pipeline.policies.http_logging_policy": LogLevel.WARNING,
}
# Held at WARNING, not `LOG_LEVEL`, so a setting that lets payloads through shows at any level.
_settings_log = logging.getLogger("mcp_observability.settings")

_ACCESS_PATH = re.compile(
    r'(?:^|[\s"])(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS)\s+([^?\s"]+)', re.IGNORECASE
)
_ACCESS_LOGGERS = ("uvicorn.access", "uvicorn.asgi")
# Loki's pino-json pipeline reads the number in `level`; `log_level` is the same level for people.
_PINO_LEVEL = {
    logging.DEBUG: (20, "debug"),
    logging.INFO: (30, "info"),
    logging.WARNING: (40, "warn"),
    logging.ERROR: (50, "error"),
    logging.CRITICAL: (60, "fatal"),
}
# What every record carries, so the rest is what the call passed in `extra`. uvicorn passes
# `color_message`, an ANSI copy of the message for its own formatter, which would print it twice.
_NOT_EXTRA = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "color_message",
}
_RESET = "\x1b[0m"
_DIM = "\x1b[2m"
_LEVEL_COLOUR = {
    "debug": "\x1b[34m",
    "info": "\x1b[32m",
    "warn": "\x1b[33m",
    "error": "\x1b[31m",
    "fatal": "\x1b[1;31m",
}
# Shown in their own place on a readable line, or, for `correlation_id`, a copy of another id.
_READABLE_OWN = frozenset({"level", "log_level", "time", "msg", "context", "err", "correlation_id"})


def configure_logging(
    settings: LoggingSettings,
    *,
    own_loggers: Sequence[str],
    redaction: SecretRedaction | None = None,
) -> None:
    """Send every log record to stderr as Pino JSON, with the trace and span of the call, and
    without exception text but on a DEBUG line with `ERROR_DETAILS_POLICY=disclose`.
    `LOG_FORMAT=pretty` writes the line readably instead when stderr is a terminal, without
    `correlation_id` and with an exception's stack on the lines below. Safe to call more than
    once: the last call's `redaction` replaces the earlier one.

    The secrets and patterns of `redaction` are replaced with `[Redacted]` in every line.

    `own_loggers` (the MCP's package, such as `("backstop_mcp",)`) and this package log at
    `LOG_LEVEL`; a library at its `LIBRARY_LOG_LEVELS` entry, else INFO. A logger that writes
    payloads stays at WARNING or higher unless `UNSAFE_LIBRARY_LOG_LEVELS` names it, and a library
    line below INFO keeps its template but not its values. The app must run uvicorn with
    `log_config=None`, or uvicorn puts its own lines on plain-text handlers.
    """
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    output = next(
        (handler for handler in root.handlers if isinstance(handler.formatter, PinoJsonFormatter)),
        None,
    )
    if output is None:
        output = logging.StreamHandler(sys.stderr)
        root.addHandler(output)
    redaction = redaction or SecretRedaction()
    redactor = SecretRedactor(redaction.secrets, redaction.patterns)
    output.setFormatter(
        ReadableFormatter(redactor, colour="NO_COLOR" not in os.environ)
        if settings.log_format is LogFormat.PRETTY and _on_terminal(output)
        else PinoJsonFormatter(redactor)
    )
    output.setLevel(logging.NOTSET)
    for stale in [kept for kept in output.filters if isinstance(kept, _ErrorDetails)]:
        output.removeFilter(stale)
    output.addFilter(_ErrorDetails(settings.error_details_policy))

    _reclaim("fastmcp")
    for name in (*own_loggers, "mcp_observability"):
        logging.getLogger(name).setLevel(settings.log_level)
    _settings_log.setLevel(logging.WARNING)
    _set_library_levels(settings)
    _LibraryValuesBelowInfo.install(
        keep=(*own_loggers, "mcp_observability", *settings.unsafe_library_log_levels)
    )

    # Python warnings otherwise reach stderr as plain text the log pipeline cannot parse.
    logging.captureWarnings(True)
    add_filter_once("fastmcp.server.mixins.mcp_operations", _FastMcpArgumentDump)
    for name in _ACCESS_LOGGERS:
        add_filter_once(name, _QuietOpsRoutes)


class PinoJsonFormatter(logging.Formatter):
    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        super().__init__()
        self._redactor: SecretRedactor = redactor or SecretRedactor()
        self._fields: FieldRedactor = FieldRedactor(self._redactor.redact_text)

    @override
    def format(self, record: logging.LogRecord) -> str:
        """Never raises: `logging` would print the record's message and arguments to stderr."""
        source = partial(self._failure_source, record)
        try:
            line = json.dumps(self._payload(record), default=str, ensure_ascii=False)
        except Exception as error:  # noqa: BLE001 - any failure must still produce a safe line
            return failed_line(
                "formatting",
                error,
                source=source,
                original_msg=lambda: self._fields.text(_record_msg(record)),
            )
        return self._redactor.redact_line(line, source=source)

    def _failure_source(self, record: logging.LogRecord) -> dict[str, object]:
        """The fields of the line that replaces one that failed, redacted like any line, since
        `http_request_id` is the client's `x-request-id`."""
        return self._fields.fields(_failure_source(record))

    def _payload(self, record: logging.LogRecord) -> dict[str, object]:
        level, log_level = _PINO_LEVEL.get(record.levelno, _PINO_LEVEL[logging.INFO])
        own: dict[str, object] = {
            "level": level,
            "log_level": log_level,
            "time": int(record.created * 1000),
            "msg": self._fields.text(record.getMessage()),
            "context": record.name,
            **_trace_fields(),
            # `http_request_id` is the client's `x-request-id`, which can hold anything.
            **self._fields.fields(correlation_fields()),
        }
        extra = {
            key: value
            for key, value in cast(dict[str, object], record.__dict__).items()
            if key not in _NOT_EXTRA and not key.startswith("_")
        }
        if record.exc_info and record.exc_info[0] is not None and "err" not in extra:
            extra = {**extra, "err": _error(*record.exc_info)}
        # An `extra` named like one of ours, such as `level`, would replace the number the log
        # pipeline reads, so it is kept under another name.
        return {
            **own,
            **{
                f"extra_{key}" if key in own or key in CORRELATION_FIELDS else key: value
                for key, value in self._fields.fields(extra).items()
            },
        }


class ReadableFormatter(PinoJsonFormatter):
    """One readable line per record, read back from the finished JSON line, so it shows only what
    the JSON line would, redacted the same way."""

    def __init__(self, redactor: SecretRedactor | None = None, *, colour: bool = False) -> None:
        super().__init__(redactor)
        self._colour: bool = colour

    @override
    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        try:
            return self._readable(cast(dict[str, object], json.loads(line)))
        except Exception:  # noqa: BLE001 - the JSON line is already safe to write
            return line

    def _readable(self, fields: dict[str, object]) -> str:
        time = datetime.fromtimestamp(cast(int, fields["time"]) / 1000).strftime("%H:%M:%S.%f")
        level = str(fields["log_level"])
        rest = "  ".join(
            f"{_visible(key)}="
            f"{_visible(value if isinstance(value, str) else json.dumps(value, default=str))}"
            for key, value in fields.items()
            if key not in _READABLE_OWN
        )
        label = self._paint(f"{level.upper():<5}", _LEVEL_COLOUR.get(level, ""))
        context = self._paint(_visible(str(fields["context"])), _DIM)
        head = f"{time[:-3]} {label} {context} {_visible(str(fields['msg']))}"
        text = f"{head}  {self._paint(rest, _DIM)}" if rest else head
        error = fields.get("err")
        if isinstance(error, dict):
            details = cast(dict[str, object], error)
            stack = details.get("stack") or f"{details.get('name')}: {details.get('message')}"
            lines = str(stack).rstrip().splitlines()
            text = "\n".join([text, *(_visible(line) for line in lines)])
        return text

    def _paint(self, text: str, colour: str) -> str:
        return f"{colour}{text}{_RESET}" if self._colour and colour else text


def _visible(text: str) -> str:
    """`text` with each character that does not print written as its escape, such as `\\n`,
    `\\x9b` or `\\u202e`: the JSON line keeps them escaped, and decoded they would split the line,
    reorder it or drive the terminal."""
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)


def _on_terminal(handler: logging.Handler) -> bool:
    """Whether `handler` writes to a terminal. Captured or piped output, such as a test's or a
    pod's, stays JSON whatever `LOG_FORMAT` says."""
    isatty = getattr(getattr(handler, "stream", None), "isatty", None)
    try:
        return callable(isatty) and bool(isatty())
    except Exception:  # noqa: BLE001 - a stream that cannot tell gets JSON
        return False


class _ErrorDetails(logging.Filter):
    """Names the error on a record and drops its stack below ERROR and its messages at ERROR. Only
    a DEBUG record keeps both, and only when disclosed: an upstream's error text can name a client.
    Returns a copy, so another handler still sees the record as logged."""

    def __init__(self, policy: ErrorDetailsPolicy) -> None:
        super().__init__()
        self._policy: ErrorDetailsPolicy = policy

    @override
    def filter(self, record: logging.LogRecord) -> logging.LogRecord:
        error = record.exc_info[1] if record.exc_info else None
        if error is None:
            return record
        cleaned = copy.copy(record)
        cleaned.error_type = type(error).__qualname__
        if not hasattr(record, "failed_fields") and (fields := failed_fields([error])):
            cleaned.failed_fields = fields[:FAILED_FIELDS_SHOWN]
            cleaned.failed_field_count = len(fields)
        if record.levelno <= logging.DEBUG and self._policy is ErrorDetailsPolicy.DISCLOSE:
            return cleaned
        if record.levelno < logging.ERROR:
            cleaned.exc_info = None
            cleaned.exc_text = None
        elif not hasattr(record, "err"):
            # The formatter writes its own `err`, message included, only when there is none.
            cleaned.err = {
                "name": type(error).__name__,
                "stack": scrub_stacktrace("".join(traceback.format_exception(error))),
            }
        return cleaned


class _FastMcpArgumentDump(logging.Filter):
    """FastMCP's DEBUG line for a tool call or prompt prints its argument dict."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.msg
        if not isinstance(message, str):
            return True
        return (
            "Handler called: call_tool" not in message
            and "Handler called: get_prompt" not in message
        )


class _QuietOpsRoutes(logging.Filter):
    @override
    def filter(self, record: logging.LogRecord) -> bool:
        match = _ACCESS_PATH.search(record.getMessage())
        return match is None or (match.group(1).rstrip("/") or "/") not in OPS_PATHS


def _reclaim(name: str) -> None:
    """`fastmcp` installs its own stderr handler with `propagate=False` at import time."""
    reclaimed = logging.getLogger(name)
    for handler in list(reclaimed.handlers):
        reclaimed.removeHandler(handler)
    reclaimed.propagate = True
    reclaimed.setLevel(logging.NOTSET)


def _set_library_levels(settings: LoggingSettings) -> None:
    """Sets the library levels of `settings`. A second call resets only the payload loggers and
    their children: any other logger an earlier call named and this one does not keeps its level."""
    # A child an earlier call set, such as `sse_starlette.sse`, would otherwise keep its level.
    for name in [name for name in logging.root.manager.loggerDict if _floor(name) is not None]:
        logging.getLogger(name).setLevel(logging.NOTSET)
    for name, floor in _PAYLOAD_LOGGER_FLOORS.items():
        logging.getLogger(name).setLevel(floor)
    for name, level in settings.library_log_levels.items():
        floor = _floor(name)
        if floor is None or _level(level) >= _level(floor):
            logging.getLogger(name).setLevel(level)
        else:
            logging.getLogger(name).setLevel(floor)
            _settings_log.warning(
                "Kept a payload logger at its floor: only UNSAFE_LIBRARY_LOG_LEVELS sets it lower",
                extra={"library_logger": name, "requested_level": level, "floor": floor},
            )
    named = settings.library_log_levels.keys() | settings.unsafe_library_log_levels.keys()
    for name, level in settings.unsafe_library_log_levels.items():
        logging.getLogger(name).setLevel(level)
        # A payload logger under `name` keeps its own floor otherwise, so `{"azure": "DEBUG"}`
        # would not reach `azure.core.pipeline.policies.http_logging_policy`.
        for root in _PAYLOAD_LOGGER_FLOORS:
            if root != name and root not in named and _under(root, (name,)):
                logging.getLogger(root).setLevel(logging.NOTSET)
        _settings_log.warning(
            "Set a library logger from UNSAFE_LIBRARY_LOG_LEVELS: its lines may hold payloads",
            extra={"library_logger": name, "library_level": level},
        )


class _LibraryValuesBelowInfo:
    """A record factory that drops the arguments of a library's record below INFO, so a %-style
    call such as `chunk: %s` keeps its template but not the payload that filled it. It runs before
    any handler, so no handler, filter or formatter ever sees those values. It covers only %-style
    arguments: an f-string has the payload in its message already, and `extra` is copied onto the
    record after the factory runs, so both still reach the line. The floors keep payloads out."""

    def __init__(self, build: Callable[..., logging.LogRecord], keep: tuple[str, ...]) -> None:
        self._build: Callable[..., logging.LogRecord] = build
        self._keep: tuple[str, ...] = keep

    @classmethod
    def install(cls, keep: tuple[str, ...]) -> None:
        """Wraps the factory found, unless it is one of ours, which an earlier call installed."""
        current = logging.getLogRecordFactory()
        build = current._build if isinstance(current, cls) else current
        logging.setLogRecordFactory(cls(build, keep))

    def __call__(self, *args: object, **kwargs: object) -> logging.LogRecord:
        record = self._build(*args, **kwargs)
        # `logging.makeLogRecord` builds a record with no level or name, then fills them in.
        level = cast(int | None, record.levelno)
        if level is not None and level < logging.INFO and not _under(record.name, self._keep):
            message = cast(object, record.msg)
            record.args = None
            if not isinstance(message, str):
                record.msg = type(message).__name__
        return record


def _under(name: str, roots: Iterable[str]) -> bool:
    return any(name == root or name.startswith(f"{root}.") for root in roots)


def _floor(name: str) -> LogLevel | None:
    """The floor of the payload logger `name` is or is under, if any."""
    return next(
        (floor for root, floor in _PAYLOAD_LOGGER_FLOORS.items() if _under(name, (root,))), None
    )


def _level(level: LogLevel) -> int:
    return logging.getLevelNamesMapping()[level]


def add_filter_once(logger_name: str, filter_type: type[logging.Filter]) -> None:
    target = logging.getLogger(logger_name)
    if not any(isinstance(existing, filter_type) for existing in target.filters):
        target.addFilter(filter_type())


def _record_msg(record: logging.LogRecord) -> str:
    """The message as logged, or its template when its arguments are what broke formatting."""
    try:
        return record.getMessage()
    except Exception:  # noqa: BLE001 - the template is still worth showing
        return str(record.msg)


def _failure_source(record: logging.LogRecord) -> dict[str, object]:
    """Where a log call that failed was made, for the line that replaces it. Only the logger, level,
    code location and trace ids: none of them holds a logged value."""
    level, _ = _PINO_LEVEL.get(record.levelno, _PINO_LEVEL[logging.INFO])
    return {
        "context": record.name,
        "original_level": level,
        "logged_from": f"{record.funcName} ({record.pathname}:{record.lineno})",
        **_trace_fields(),
        **correlation_fields(),
    }


def _trace_fields() -> dict[str, str | int]:
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return {}
    return {
        "trace_id": format(context.trace_id, "032x"),
        "span_id": format(context.span_id, "016x"),
        "trace_flags": int(context.trace_flags),
    }


def _error(
    kind: type[BaseException], error: BaseException | None, stack: TracebackType | None
) -> dict[str, str]:
    return {
        "name": kind.__name__,
        "message": str(error),
        "stack": "".join(traceback.format_exception(kind, error, stack)),
    }
