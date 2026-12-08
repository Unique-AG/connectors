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
from typing import NamedTuple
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
# a `;` or in a form body. `code` and `state`, the OAuth authorization code and its CSRF value,
# must be the whole name, so `postcode` and `estate` are kept. `key` must be the whole name or a
# credential's key, such as `api_key` or `subscription-key`, so `keyword` and `sort_key` are kept.
# `auth` must stand between separators, as in `x_auth` or `auth-code`, since it is the start of
# `author` and `authority`.
_SENSITIVE_QUERY_NAME = re.compile(
    r"(?is).*(?:token|secret|password|passwd|credential|assertion|oauth|authorization).*"
    r"|(?:.*[_-])?auth(?:[_-].*)?|.*auth(?:code|key)|code|state|login[_-]?hint"
    r"|key|.*(?:api|access|private|subscription|client|signing)[_-]?key"
)


class _NamedQuerySyntax(NamedTuple):
    names: re.Pattern[str]
    value_ends: re.Pattern[str]


# Two passes, because `%26` means two things. In a raw query it is an `&` inside a name, as in
# `token%26suffix=…`, whose name is `token&suffix`. In a query that is itself encoded, such as a
# `next=` URL, it separates two parameters. One pattern that took either reading would miss the
# other.
# A form body's first parameter has no delimiter: it starts the text or follows a space or a quote,
# and is taken only when an `&` follows its value, so `exit code=1` in prose is kept.
_RAW_QUERY = _NamedQuerySyntax(
    re.compile(
        r"(?P<delimiter>[?&#;]|^|(?<=[\s'\"]))"
        r"(?P<name>(?:[A-Za-z0-9_.\[\]+-]|%(?!3[DdFf])[0-9A-Fa-f]{2})+)(?:=|%3[Dd])"
    ),
    re.compile(r"[&#;\s\"]|$"),
)
_ENCODED_QUERY = _NamedQuerySyntax(
    re.compile(
        r"(?P<delimiter>%3[Ff]|%26)"
        r"(?P<name>(?:[A-Za-z0-9_.\[\]+-]|%(?!26|3[DdFf])[0-9A-Fa-f]{2})+)(?:=|%3[Dd])"
    ),
    re.compile(r"[&#\s\"]|%26|$"),
)

# A URL's query or fragment, after a `?` or `#` that follows a non-space, up to a space, a double
# quote, a backslash, `<`, `>`, the next `#`, or a single quote that closes a quoted URL, as before
# a `,`. A single quote elsewhere stays in, as in OData's `$filter=name eq 'a'`. Every value in it
# is redacted, whatever its name, as monorepo's request-query serializer does, so its names may be
# anything, `$filter` included.
_URL_QUERY = re.compile(r"(?<=\S)[?#](?P<query>(?:[^\s\"'\\<>#]|'(?![,\]}\s]|$))+)")
_URL_PARAMETER_SEPARATOR = re.compile(r"([&;])")
_URL_EQUALS = re.compile(r"=")
# The same, percent-encoded inside another value, such as a `next=` URL. It ends at the `&` that
# ends that value.
_ENCODED_URL_QUERY = re.compile(
    r"(?<=\S)%3[Ff](?P<query>(?:[^\s\"'\\<>#&%]|'(?![,\]}\s]|$)|%(?!23)[0-9A-Fa-f]{2})+)"
)
_ENCODED_URL_PARAMETER_SEPARATOR = re.compile(r"(%26)")
_ENCODED_URL_EQUALS = re.compile(r"%3[Dd]")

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
    Each string's opening quote, `"` or `'`, sets its delimiter and how many backslashes escape
    it: none in JSON, one in JSON escaped inside a string. A bracket in a string is not counted,
    nor is the other quote, as in `"can't"`. A quote opens a string only where one can start, so
    the apostrophe of an unquoted `can't` does not."""
    depth = 0
    string: tuple[str, int] | None = None
    for index in range(start, len(text)):
        character = text[index]
        if character in "\"'":
            backslashes = _backslashes_before(text, index)
            if string is None:
                if _starts_string(text, index - backslashes, start):
                    string = (character, backslashes)
                continue
            quote, level = string
            # An escaped quote has `2 * level + 1` backslashes more than a delimiting one.
            if character == quote and (backslashes - level) % (2 * (level + 1)) == 0:
                string = None
        elif string is None and character in "{[":
            depth += 1
        elif string is None and character in "}]":
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


def _starts_string(text: str, quote_start: int, container_start: int) -> bool:
    before = quote_start - 1
    while before > container_start and text[before].isspace():
        before -= 1
    return text[before] in "{[(,:="


def _backslashes_before(text: str, index: int) -> int:
    start = index
    while start > 0 and text[start - 1] == "\\":
        start -= 1
    return index - start


def _censor_query_values(text: str) -> str:
    """Every value of a URL's query or fragment, then a value elsewhere whose name is sensitive."""
    in_urls = _censor_url_queries(text, _URL_QUERY, _URL_PARAMETER_SEPARATOR, _URL_EQUALS)
    in_urls = _censor_url_queries(
        in_urls, _ENCODED_URL_QUERY, _ENCODED_URL_PARAMETER_SEPARATOR, _ENCODED_URL_EQUALS
    )
    return _censor_named_query_values(in_urls)


def _censor_url_queries(
    text: str, queries: re.Pattern[str], separator: re.Pattern[str], equals: re.Pattern[str]
) -> str:
    def censored(found: re.Match[str]) -> str:
        head = found[0][: found.start("query") - found.start()]
        parameters = separator.split(found["query"])
        return head + "".join(_censored_parameter(parameter, equals) for parameter in parameters)

    return queries.sub(censored, text)


def _censored_parameter(parameter: str, equals: re.Pattern[str]) -> str:
    """`name=value` as `name=[Redacted]`. A separator, a name alone and an empty value are kept."""
    found = equals.search(parameter)
    if found is None or found.end() == len(parameter):
        return parameter
    return parameter[: found.end()] + REDACTED


def _censor_named_query_values(text: str) -> str:
    """Both readings' values are found in the same text and replaced together. Replacing one
    reading's first could remove the name the other reading needs, as `%26code%3D` inside a raw
    value."""
    spans = sorted(
        [*_named_value_spans(text, _RAW_QUERY), *_named_value_spans(text, _ENCODED_QUERY)]
    )
    kept: list[str] = []
    copied_up_to = 0
    for start, end in spans:
        if end <= copied_up_to:
            continue
        if start > copied_up_to or not kept:
            kept.extend((text[copied_up_to:start], REDACTED))
        copied_up_to = end
    kept.append(text[copied_up_to:])
    return "".join(kept)


def _named_value_spans(text: str, syntax: _NamedQuerySyntax) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    scan_from = 0
    while (found := syntax.names.search(text, scan_from)) is not None:
        value_start = scan_from = found.end()
        if _SENSITIVE_QUERY_NAME.fullmatch(unquote_plus(found["name"])) is None:
            continue
        value_end = syntax.value_ends.search(text, value_start)
        assert value_end is not None, "the end of the text always ends a value"
        opens_form = not found["delimiter"]
        if value_end.start() == value_start or (
            opens_form and not text.startswith("&", value_end.start())
        ):
            continue
        spans.append((value_start, value_end.start()))
        scan_from = value_end.start()
    return spans
