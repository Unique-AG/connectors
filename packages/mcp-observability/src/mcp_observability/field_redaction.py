"""Values redacted by the name they are logged under, before the line is built.

The first of two layers. This one sees the structure: an `extra` key, an ASGI header pair, a
`key=value` in text or a query parameter. The second, `SecretRedactor`, redacts known secrets and
secret-shaped text wherever they are: in each string before this layer, and again in the finished
line. A secret with an innocent name, an unknown value and no recognisable shape gets through both.

In text, an unquoted value ends at whitespace, `,` and `;`. `Cookie: a=1; b=2` keeps `b=2`, and
`Authorization: Digest username="u", response="r"` keeps its later parameters, unless their own
names are sensitive. Every value of a URL's query or fragment is redacted, whatever its name.
"""

import re
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Mapping
from collections.abc import Sequence
from typing import cast
from urllib.parse import unquote_plus

from mcp_observability.redaction import REDACTED

# Past the depth this walks, and in place of a container that contains itself.
_TRUNCATED = "[Truncated]"
# In place of a value whose own `str` raised.
_UNPRINTABLE = "[Unprintable]"

# Matched as substrings of the name with case and separators dropped, so `entra_client_secret`,
# `X-Api-Key` and `graph_access_token` are covered, at the cost of a false positive like
# `token_count`. Trap: `auth` is not a marker. It matches `author`, and a Teams message has one.
_SENSITIVE_MARKERS = (
    "apikey",
    "assertion",
    "authorization",
    "cookie",
    "credential",
    "loginhint",
    "passwd",
    "password",
    "privatekey",
    "secret",
    "token",
)
_NOT_ALPHANUMERIC = re.compile(r"[^a-z0-9]")

# Matched against the percent-decoded name of a parameter outside a URL's query, such as one after
# a `;`. `code`, the OAuth authorization code, must be the whole name, so `postcode` is kept. `key`
# must be the whole name or a credential's key, such as `api_key` or `subscription-key`, so
# `keyword` and `sort_key` are kept. `auth` alone is not a marker: it matches `author`.
_SENSITIVE_QUERY_NAME = re.compile(
    r"(?is).*(?:token|secret|password|passwd|credential|assertion|oauth|authorization).*"
    r"|.*auth[_-]?(?:code|key)|code|login[_-]?hint"
    r"|key|.*(?:api|access|private|subscription|client|signing)[_-]?key"
)
# A query or fragment starts at these, and each parameter after the first follows an `&`.
_URL_PARAMETERS_START = frozenset({"?", "#", "%3F", "%3f"})
_URL_PARAMETER_SEPARATORS = frozenset({"&", "%26"})
_QUERY_NAME = re.compile(
    r"(?P<delimiter>[?&#;]|%3[Ff]|%26)"
    r"(?P<name>(?:[A-Za-z0-9_.\[\]+-]|%(?!26|3[DdFf])[0-9A-Fa-f]{2})+)(?:=|%3[Dd])"
)
_QUERY_VALUE_END = re.compile(r"[&#\s\"]|$")
_ENCODED_QUERY_VALUE_END = re.compile(r"[&#\s\"]|%26|$")

# `key: 'value'`, `"key": "value"`, `\"key\": \"value\"` (JSON inside a string), and an unquoted
# `key=value` or `Key: value`, whose value runs to the next space or separator. Not `key = value`,
# which is code, such as a source line in a stack trace. In `Authorization: Bearer <token>` the
# value is the token: redacting the scheme alone would leave the token, and no pattern would then
# recognise it. A `[Redacted]` the known values left is one value, not `[Redacted` and a `]`. A
# sensitive value that opens a `{` or `[` is redacted up to the bracket that closes it.
_KEYED_VALUE = re.compile(
    r"""(?:\\?(?P<quote>['"])(?P<quoted_key>[^'"\\\n]{1,64})\\?(?P=quote)"""
    r"""|(?<![A-Za-z0-9_.-])(?P<key>[A-Za-z_][A-Za-z0-9_.-]*))(?P<separator>\s*[:=]\s*)"""
    r"""(?:'(?P<single>(?:[^'\\]|\\.)*)'|"(?P<double>(?:[^"\\]|\\.)*)"""
    r""""|\\"(?P<escaped>(?:[^"\\]|\\[^"\\]|\\\\(?:[^"\\]|\\.))*)\\\""""
    r"""|(?:(?i:bearer|basic|digest|negotiate)\s+)?(?P<bare>\[Redacted\]|[^\s&,;'"\\)\]}>]+))"""
)
_NESTED_TEXT_DEPTH = 3
_MAX_DEPTH = 10


class FieldRedactor:
    """Redacts the fields of a line before it is built, as new data: the caller still holds what it
    passed in `extra`, and may still send it.

    Every string goes through `known_values` first, which replaces the known secrets and secret
    shapes in the original text. A known secret is therefore matched whole before a name here can
    replace part of it and leave the rest unrecognisable, such as a PEM key after its
    `private_key=`.
    """

    def __init__(self, known_values: Callable[[str], str]) -> None:
        self._known_values: Callable[[str], str] = known_values

    def fields(self, fields: Mapping[str, object]) -> dict[str, object]:
        """`fields` with the value of every sensitive name replaced and every string redacted."""
        return {
            name: REDACTED if _is_sensitive(name) else self._value(value, 1, frozenset())
            for name, value in fields.items()
        }

    def text(self, text: str) -> str:
        """`text` with the known values, then every sensitive `key=value` and query value,
        replaced."""
        return _censor_query_values(_censor_keyed_values(self._known_values(text), 0))

    def _value(self, value: object, depth: int, seen: frozenset[int]) -> object:
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, bytes):
            return self.text(value.decode("utf-8", errors="replace"))
        if isinstance(value, Mapping | list | tuple | set | frozenset):
            identity = id(cast(object, value))
            if depth >= _MAX_DEPTH or identity in seen:
                return _TRUNCATED
            inside = seen | {identity}
            if isinstance(value, Mapping):
                entries = cast(Mapping[object, object], value)
                return {
                    _key(key): REDACTED
                    if _is_sensitive(key)
                    else self._value(item, depth + 1, inside)
                    for key, item in entries.items()
                }
            members = cast(Iterable[object], value)
            return [self._member(member, depth + 1, inside) for member in members]
        text = _rendered(value)
        return _UNPRINTABLE if text is None else self.text(text)

    def _member(self, member: object, depth: int, seen: frozenset[int]) -> object:
        """An ASGI scope's `headers` is a list of `(name, value)` byte pairs, not a mapping.
        Without pairing them, the name is seen and the value is written."""
        if isinstance(member, list | tuple):
            pair = cast(Sequence[object], member)
            if len(pair) == 2 and _is_sensitive(pair[0]):
                return [self._value(pair[0], depth + 1, seen), REDACTED]
        return self._value(cast(object, member), depth, seen)


def _is_sensitive(name: object) -> bool:
    """A name that cannot be read is treated as sensitive: it is what decides whether the value
    is written at all."""
    text = _rendered(name)
    if text is None:
        return True
    normalised = _NOT_ALPHANUMERIC.sub("", text.lower())
    return any(marker in normalised for marker in _SENSITIVE_MARKERS)


def _key(key: object) -> str:
    text = _rendered(key)
    return _UNPRINTABLE if text is None else text


def _rendered(value: object) -> str | None:
    """`value` as text, or None when its own `str` raised: a library's `__str__` must not turn
    one log line into a failed one."""
    try:
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    except Exception:  # noqa: BLE001 - any `__str__` may raise
        return None


def _censor_keyed_values(text: str, depth: int) -> str:
    kept: list[str] = []
    copied_up_to = 0
    scan_from = 0
    while (found := _KEYED_VALUE.search(text, scan_from)) is not None:
        scan_from = found.end()
        group = next(
            name for name in ("single", "double", "escaped", "bare") if found[name] is not None
        )
        assignment = "=" in found["separator"] and found["separator"] != "="
        if not found[group] or (group == "bare" and assignment):
            continue
        value_start, value_end = found.start(group), found.end(group)
        if _is_sensitive(found["quoted_key"] or found["key"]):
            if group == "bare" and found[group][0] in "{[":
                value_end = scan_from = _container_end(text, value_start)
            censored = REDACTED
        elif depth >= _NESTED_TEXT_DEPTH:
            continue
        else:
            censored = _censor_keyed_values(found[group], depth + 1)
        kept.extend((text[copied_up_to:value_start], censored))
        copied_up_to = value_end
    kept.append(text[copied_up_to:])
    return "".join(kept)


def _container_end(text: str, start: int) -> int:
    """The end of the `{...}` or `[...]` that opens at `start`, or of `text` if it never closes.
    A quote delimits a string when as many backslashes precede it as precede the first quote, so
    JSON escaped inside a string is read like JSON, and a bracket in a string is not counted."""
    depth = 0
    in_string = False
    delimiter_backslashes: int | None = None
    for index in range(start, len(text)):
        character = text[index]
        if character == '"':
            backslashes = _backslashes_before(text, index)
            if delimiter_backslashes is None:
                delimiter_backslashes = backslashes
            if backslashes == delimiter_backslashes:
                in_string = not in_string
        elif not in_string and character in "{[":
            depth += 1
        elif not in_string and character in "}]":
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


def _backslashes_before(text: str, index: int) -> int:
    start = index
    while start > 0 and text[start - 1] == "\\":
        start -= 1
    return index - start


def _censor_query_values(text: str) -> str:
    kept: list[str] = []
    copied_up_to = 0
    scan_from = 0
    url_parameter_at = -1
    while (found := _QUERY_NAME.search(text, scan_from)) is not None:
        value_start = scan_from = found.end()
        delimiter = found["delimiter"]
        ends = _QUERY_VALUE_END if delimiter[0] != "%" else _ENCODED_QUERY_VALUE_END
        value_end = ends.search(text, value_start)
        assert value_end is not None, "the end of the text always ends a value"
        in_url = delimiter in _URL_PARAMETERS_START or (
            delimiter in _URL_PARAMETER_SEPARATORS and found.start() == url_parameter_at
        )
        if in_url:
            url_parameter_at = value_end.start()
        elif _SENSITIVE_QUERY_NAME.fullmatch(unquote_plus(found["name"])) is None:
            continue
        if value_end.start() == value_start:
            continue
        kept.extend((text[copied_up_to:value_start], REDACTED))
        copied_up_to = scan_from = value_end.start()
    kept.append(text[copied_up_to:])
    return "".join(kept)
