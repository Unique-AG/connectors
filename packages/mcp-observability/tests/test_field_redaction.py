import json
import logging
import re
from collections.abc import Iterator
from typing import Never
from typing import cast
from typing import override

import pytest
from mcp_configs import ErrorDetailsPolicy
from mcp_configs import LoggingSettings
from mcp_configs import LogLevel

from mcp_observability import SecretRedaction
from mcp_observability import configure_logging

_HONEYTOKEN = "honeytoken-zq81"
_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.c2lnbmF0dXJlLXZhbHVl"
_log = logging.getLogger("tests.fields")
# Secret shapes off, so a test of the names cannot pass on the shapes alone.
_NAMES_ONLY = SecretRedaction(patterns=())


@pytest.fixture(autouse=True)
def root_handlers() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    root.handlers = []
    yield
    root.handlers, root.level = handlers, level


def _configure(
    redaction: SecretRedaction = _NAMES_ONLY,
    error_details_policy: ErrorDetailsPolicy = ErrorDetailsPolicy.REDACT,
    log_level: LogLevel = LogLevel.INFO,
) -> None:
    configure_logging(
        LoggingSettings(log_level=log_level, error_details_policy=error_details_policy),
        own_loggers=("tests",),
        redaction=redaction,
    )


def _logged(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    output = capsys.readouterr().err
    assert _HONEYTOKEN not in output
    (line,) = output.splitlines()
    return cast(dict[str, object], json.loads(line))


class TestByFieldName:
    def test_a_cookie_and_an_authorization_header_pair_are_redacted_and_an_author_is_kept(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure()

        _log.info(
            "Received a request",
            extra={
                "cookie": _HONEYTOKEN,
                "headers": [(b"authorization", _HONEYTOKEN.encode())],
                "author": "Carol Lee",
            },
        )

        line = _logged(capsys)
        assert line["cookie"] == "[Redacted]"
        assert line["headers"] == [["authorization", "[Redacted]"]]
        assert line["author"] == "Carol Lee"

    @pytest.mark.parametrize(
        "name",
        [
            "X-Api-Key",
            "client_secret",
            "graphAccessToken",
            "loginHint",
            "private_key",
            "Set-Cookie",
            "client_assertion",
            "db_password",
            "Proxy-Authorization",
            "credentials",
        ],
    )
    def test_a_sensitive_name_is_redacted_whatever_its_case_and_separators(
        self, capsys: pytest.CaptureFixture[str], name: str
    ) -> None:
        _configure()

        _log.info("Called upstream", extra={name: _HONEYTOKEN})

        assert _logged(capsys)[name] == "[Redacted]"

    def test_a_sensitive_name_inside_a_nested_field_is_redacted(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure()

        _log.info("Called upstream", extra={"request": {"headers": {"Cookie": _HONEYTOKEN}}})

        assert _logged(capsys)["request"] == {"headers": {"Cookie": "[Redacted]"}}

    def test_the_callers_extra_keeps_its_values(self, capsys: pytest.CaptureFixture[str]) -> None:
        _configure()
        headers = {"cookie": _HONEYTOKEN}

        _log.info("Called upstream", extra={"headers": headers})

        assert _logged(capsys)["headers"] == {"cookie": "[Redacted]"}
        assert headers == {"cookie": _HONEYTOKEN}

    def test_a_field_that_contains_itself_is_cut_off(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure()
        looped: dict[str, object] = {"till": 3}
        looped["self"] = looped

        _log.info("Logged a loop", extra={"looped": looped})

        assert _logged(capsys)["looped"] == {"till": 3, "self": "[Truncated]"}


class TestInText:
    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            (
                f'Upstream said {{"refresh_token": "{_HONEYTOKEN}"}}',
                'Upstream said {"refresh_token": "[Redacted]"}',
            ),
            (f"Settings password='{_HONEYTOKEN}'", "Settings password='[Redacted]'"),
            (
                f'Upstream said {{\\"x-api-key\\": \\"{_HONEYTOKEN}\\"}}',
                'Upstream said {\\"x-api-key\\": \\"[Redacted]\\"}',
            ),
            (
                f'Upstream said {{"secret": {{"a": "{_HONEYTOKEN}", "b": "}}"}}, "id": 7}}',
                'Upstream said {"secret": [Redacted], "id": 7}',
            ),
            (
                f'Upstream said {{"tokens": ["{_HONEYTOKEN}", "{_HONEYTOKEN}"]}}',
                'Upstream said {"tokens": [Redacted]}',
            ),
            (
                f'Upstream said {{\\"secret\\": {{\\"a\\": \\"{_HONEYTOKEN}\\"}}}}',
                'Upstream said {\\"secret\\": [Redacted]}',
            ),
            (
                f'Upstream said {{"secret": [{{"a": "{_HONEYTOKEN}"',
                'Upstream said {"secret": [Redacted]',
            ),
            (
                f"Upstream said credentials={{'a': '}}', 'b': '{_HONEYTOKEN}'}} then",
                "Upstream said credentials=[Redacted] then",
            ),
            (
                f'Upstream said token={{"a": "C:\\\\", "b": "{_HONEYTOKEN}"}} then',
                "Upstream said token=[Redacted] then",
            ),
            (
                f"""Upstream said credentials={{'note': "}}can't", 'b': '{_HONEYTOKEN}'}} then""",
                "Upstream said credentials=[Redacted] then",
            ),
            (
                f'Upstream said secret={{"a": 1, note: can\'t, "b": "{_HONEYTOKEN}"}} user=7',
                "Upstream said secret=[Redacted] user=7",
            ),
        ],
    )
    def test_the_value_of_a_sensitive_key_in_the_message_is_redacted(
        self, capsys: pytest.CaptureFixture[str], message: str, expected: str
    ) -> None:
        _configure()

        _log.info(message)

        assert _logged(capsys)["msg"] == expected

    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            (f"Sent cookie={_HONEYTOKEN} upstream", "Sent cookie=[Redacted] upstream"),
            (f"Sent credential={_HONEYTOKEN}, then", "Sent credential=[Redacted], then"),
            (f"Sent private_key={_HONEYTOKEN}", "Sent private_key=[Redacted]"),
            (f"Sent Cookie: {_HONEYTOKEN}", "Sent Cookie: [Redacted]"),
            (f"Sent a: cookie={_HONEYTOKEN}", "Sent a: cookie=[Redacted]"),
            (
                f"Sent Authorization: Bearer {_HONEYTOKEN}",
                "Sent Authorization: Bearer [Redacted]",
            ),
            (f"Sent authorization: basic {_HONEYTOKEN}", "Sent authorization: basic [Redacted]"),
            ("access_token = await get_token()", "access_token = await get_token()"),
        ],
    )
    def test_an_unquoted_value_of_a_sensitive_key_is_redacted_but_not_code(
        self, capsys: pytest.CaptureFixture[str], message: str, expected: str
    ) -> None:
        _configure()

        _log.info(message)

        assert _logged(capsys)["msg"] == expected

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            (
                f"/callback?code={_HONEYTOKEN}&state=s-1",
                "/callback?code=[Redacted]&state=[Redacted]",
            ),
            (
                f"/next%3Fcode%3D{_HONEYTOKEN}%26state%3Ds-1",
                "/next%3Fcode%3D[Redacted]%26state%3D[Redacted]",
            ),
            (
                f"/files?sig={_HONEYTOKEN}&s=2&jwt=3",
                "/files?sig=[Redacted]&s=[Redacted]&jwt=[Redacted]",
            ),
            (
                f"/done#access_token={_HONEYTOKEN}&state=s-1",
                "/done#access_token=[Redacted]&state=[Redacted]",
            ),
            ("/search?q=&page=2", "/search?q=&page=[Redacted]"),
            (
                f"/users?$filter=mail%20eq%20'{_HONEYTOKEN}'&$top=5",
                "/users?$filter=[Redacted]&$top=[Redacted]",
            ),
            (f"/files?debug&sig={_HONEYTOKEN}", "/files?debug&sig=[Redacted]"),
            (f"/files?a=1&&sig={_HONEYTOKEN}", "/files?a=[Redacted]&&sig=[Redacted]"),
            (f"/files?a=1&amp;sig={_HONEYTOKEN}", "/files?a=[Redacted]&amp;sig=[Redacted]"),
            (f"/files?a~b@c=1&sig={_HONEYTOKEN}", "/files?a~b@c=[Redacted]&sig=[Redacted]"),
            (
                f"/authorize?login_hint={_HONEYTOKEN}&prompt=none",
                "/authorize?login_hint=[Redacted]&prompt=[Redacted]",
            ),
            (f"/token?client_assertion={_HONEYTOKEN}", "/token?client_assertion=[Redacted]"),
            (f"/rates?subscription-key={_HONEYTOKEN}", "/rates?subscription-key=[Redacted]"),
            (f"/rates?key={_HONEYTOKEN}", "/rates?key=[Redacted]"),
            ("/stores?postcode=8001", "/stores?postcode=[Redacted]"),
            (f"/next?to=%2Fsign-in%3Fstate%3D{_HONEYTOKEN}", "/next?to=[Redacted]"),
            (
                f"next=%2Fsign-in%3Fstate%3D{_HONEYTOKEN}%26page%3D2",
                "next=%2Fsign-in%3Fstate%3D[Redacted]%26page%3D[Redacted]",
            ),
        ],
    )
    def test_every_value_of_a_url_query_or_fragment_is_redacted_and_its_names_are_kept(
        self, capsys: pytest.CaptureFixture[str], url: str, expected: str
    ) -> None:
        _configure()

        _log.info("Served %s", url, extra={"path": url})

        line = _logged(capsys)
        assert line["msg"] == f"Served {expected}"
        assert line["path"] == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (f"Sent a=1;code={_HONEYTOKEN}", "Sent a=1;code=[Redacted]"),
            (f"Sent a=1;oauth_verifier={_HONEYTOKEN}", "Sent a=1;oauth_verifier=[Redacted]"),
            (f"Sent a=1;auth_code={_HONEYTOKEN}", "Sent a=1;auth_code=[Redacted]"),
            (f"Sent a=1;api_key={_HONEYTOKEN}", "Sent a=1;api_key=[Redacted]"),
            (f"Sent a=1;state={_HONEYTOKEN}", "Sent a=1;state=[Redacted]"),
            ("Sent a=1;estate=north", "Sent a=1;estate=north"),
            ("Sent a=1;postcode=8001", "Sent a=1;postcode=8001"),
            ("Sent a=1;author=Carol", "Sent a=1;author=Carol"),
            ("Sent a=1;authority=login", "Sent a=1;authority=login"),
            ("Sent a=1;keyword=report", "Sent a=1;keyword=report"),
            (f"Sent a=1;auth={_HONEYTOKEN}", "Sent a=1;auth=[Redacted]"),
            (f"Sent a=1;x_auth={_HONEYTOKEN}", "Sent a=1;x_auth=[Redacted]"),
            (f"Sent a=1;login_hint={_HONEYTOKEN}", "Sent a=1;login_hint=[Redacted]"),
            (f"Sent a=1;client_assertion={_HONEYTOKEN}", "Sent a=1;client_assertion=[Redacted]"),
            (f"Sent a=1;subscription-key={_HONEYTOKEN}", "Sent a=1;subscription-key=[Redacted]"),
            (f"Sent a=1;key={_HONEYTOKEN}", "Sent a=1;key=[Redacted]"),
            (f"Sent a=1;token={_HONEYTOKEN};b=2", "Sent a=1;token=[Redacted];b=2"),
            (
                f"Sent a=1;token%26suffix={_HONEYTOKEN};b=2",
                "Sent a=1;token%26suffix=[Redacted];b=2",
            ),
            (
                f"Sent a=1;state=opaque%26code%3Dprefix;{_HONEYTOKEN}",
                "Sent a=1;state=[Redacted]",
            ),
            (f"Sent a;code=ab%26token%3D;{_HONEYTOKEN} end", "Sent a;code=[Redacted] end"),
            (f"code={_HONEYTOKEN}&state=s-1", "code=[Redacted]&state=[Redacted]"),
            (f"Sent code={_HONEYTOKEN}&state=s-1", "Sent code=[Redacted]&state=[Redacted]"),
            ("Sent postcode=8001&city=Zurich", "Sent postcode=8001&city=Zurich"),
            ("Upstream exited with code=1", "Upstream exited with code=1"),
            (
                f'Sent body="code={_HONEYTOKEN}&state=s-1"',
                'Sent body="code=[Redacted]&state=[Redacted]"',
            ),
        ],
    )
    def test_a_parameter_outside_a_url_query_is_redacted_by_its_name(
        self, capsys: pytest.CaptureFixture[str], text: str, expected: str
    ) -> None:
        _configure()

        _log.info(text)

        assert _logged(capsys)["msg"] == expected

    def test_a_sensitive_key_in_the_disclosed_error_is_redacted(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure(error_details_policy=ErrorDetailsPolicy.DISCLOSE, log_level=LogLevel.DEBUG)

        try:
            raise ValueError(f'rejected {{"client_secret": "{_HONEYTOKEN}"}}')
        except ValueError:
            _log.debug("Upstream refused the sign-in", exc_info=True)

        error = _logged(capsys)["err"]
        assert isinstance(error, dict)
        assert error["message"] == 'rejected {"client_secret": "[Redacted]"}'


class TestOwnFields:
    def test_an_extra_named_like_an_own_field_keeps_its_value_under_another_name(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure()

        _log.info("Served", extra={"level": "debug", "context": "checkout"})

        line = _logged(capsys)
        assert line["level"] == 30
        assert line["context"] == "tests.fields"
        assert line["extra_level"] == "debug"
        assert line["extra_context"] == "checkout"


class TestSecretShapesByDefault:
    def test_a_jwt_is_redacted_without_any_redaction_given(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        configure_logging(LoggingSettings(), own_loggers=("tests",))

        _log.info("Forwarded %s", _JWT)

        assert _logged(capsys)["msg"] == "Forwarded [Redacted]"

    def test_a_jwt_is_redacted_next_to_the_known_secrets(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure(SecretRedaction(secrets=("kyckr-api-key-0123456789",)))

        _log.info("Forwarded %s", _JWT)

        assert _logged(capsys)["msg"] == "Forwarded [Redacted]"

    def test_no_patterns_keeps_secret_shaped_text(self, capsys: pytest.CaptureFixture[str]) -> None:
        _configure(SecretRedaction(patterns=()))

        _log.info("Forwarded %s", _JWT)

        assert _logged(capsys)["msg"] == f"Forwarded {_JWT}"


class TestKnownSecretsBeforeNames:
    """A registered secret is matched whole before a name can replace part of it."""

    @pytest.mark.parametrize(
        ("secret", "message", "left_over"),
        [
            (
                "-----BEGIN PRIVATE KEY-----\nMIIBVQIBADANhoneytokenBgkqhkiG9w0BAQEFAASC\n"
                "-----END PRIVATE KEY-----",
                "Loaded private_key=-----BEGIN PRIVATE KEY-----\nMIIBVQIBADANhoneytokenBgkqhkiG9w0"
                "BAQEFAASC\n-----END PRIVATE KEY-----",
                "MIIBVQIBADAN",
            ),
            (
                "theme=dark; sid=opaque-session-4821",
                "Sent Cookie: theme=dark; sid=opaque-session-4821",
                "opaque-session-4821",
            ),
            (
                "sessionid=opaque-session-value; csrftoken=opaque-csrf-value",
                "Sent sessionid=opaque-session-value; csrftoken=opaque-csrf-value",
                "opaque-session-value",
            ),
        ],
    )
    @pytest.mark.parametrize("patterns", [(), None], ids=["names only", "with shapes"])
    def test_no_part_of_a_registered_secret_is_left_after_a_name_redacts_its_start(
        self,
        capsys: pytest.CaptureFixture[str],
        secret: str,
        message: str,
        left_over: str,
        patterns: tuple[re.Pattern[str], ...] | None,
    ) -> None:
        redaction = (
            SecretRedaction(secrets=(secret,))
            if patterns is None
            else SecretRedaction(secrets=(secret,), patterns=patterns)
        )
        _configure(redaction)

        _log.info(message)
        _log.info("Loaded", extra={"settings": {"raw": message}})

        output = capsys.readouterr().err
        assert left_over not in output
        assert "[Redacted]" in output

    def test_a_pem_key_after_a_sensitive_name_is_matched_whole_by_its_shape(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _configure(SecretRedaction())

        _log.info(
            "Loaded private_key=-----BEGIN PRIVATE KEY-----\nMIIBVQIBADANhoneytoken\n"
            "-----END PRIVATE KEY-----"
        )

        assert "MIIBVQIBADAN" not in capsys.readouterr().err


class _UnlistableFields(dict[str, str]):
    """An `extra` value whose `items()` raises, so the line cannot be built at all."""

    @override
    def items(self) -> Never:
        raise RuntimeError("cannot list")


def test_a_line_that_cannot_be_built_keeps_its_message_redacted_by_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _configure()

    _log.info(f"Sent credential={_HONEYTOKEN}", extra={"fields": _UnlistableFields(a="1")})

    line = _logged(capsys)
    assert line["msg"] == "Log line replaced: formatting failed"
    assert line["original_msg"] == "Sent credential=[Redacted]"
