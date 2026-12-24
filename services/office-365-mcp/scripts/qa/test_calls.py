import httpx
import pytest

from scripts.qa.calls import (
    QUERY,
    CaptureIncomplete,
    LoggedCall,
    Loki,
    parse_line,
    parse_streams,
    subjects_between,
)
from scripts.qa.grade import UNKNOWN

LINE = (
    "\x1b[2m2026-12-04T10:00:00Z\x1b[0m [info] Tool call completed "
    'tool=outlook_list_mail subject=ab12cd duration_ms=812 argument_names=["received_after", "unread_only"]'
)
FAILED = 'Tool call failed tool="outlook_read_mail" subject="ab12cd" argument_names=[]'


class TestParseLine:
    def test_reads_tool_subject_and_argument_names(self) -> None:
        assert parse_line(7, LINE) == LoggedCall(
            7, "ab12cd", "outlook_list_mail", ("received_after", "unread_only"), failed=False
        )

    def test_marks_a_failed_call(self) -> None:
        parsed = parse_line(1, FAILED)

        assert parsed is not None
        assert (parsed.tool, parsed.failed, parsed.argument_names) == (
            "outlook_read_mail",
            True,
            (),
        )

    def test_skips_a_line_without_a_tool(self) -> None:
        assert parse_line(1, "Tool call completed subject=ab12cd") is None

    def test_a_logged_call_has_no_argument_values(self) -> None:
        call = LoggedCall(1, "s", "outlook_list_mail", ("unread_only",), failed=False).as_call()

        assert call.arguments == {"unread_only": UNKNOWN}


def test_streams_are_merged_in_time_order() -> None:
    payload = {
        "data": {
            "result": [
                {"values": [["30", FAILED]]},
                {"values": [["10", LINE], ["20", "no tool here"]]},
            ]
        }
    }

    assert [call.at_ns for call in parse_streams(payload)] == [10, 30]


def test_subjects_between_keeps_the_window_only() -> None:
    calls = [LoggedCall(at, f"s{at}", "t", (), failed=False) for at in (5, 10, 15)]

    assert subjects_between(calls, 6, 15) == {"s10", "s15"}


def test_loki_asks_for_the_window_in_time_order() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": {"result": [{"values": [["10", LINE]]}]}})

    client = httpx.Client(base_url="https://loki.test", transport=httpx.MockTransport(answer))

    calls = Loki(client=client).calls(1, 99)

    assert [call.tool for call in calls] == ["outlook_list_mail"]
    params = seen[0].url.params
    assert (params["query"], params["start"], params["end"], params["direction"]) == (
        QUERY,
        "1",
        "99",
        "forward",
    )


def test_a_cancelled_call_counts_as_failed() -> None:
    parsed = parse_line(1, FAILED.replace("failed", "cancelled"))

    assert parsed is not None and parsed.failed


def test_a_full_log_page_is_an_incomplete_capture() -> None:
    values = [[str(at), LINE] for at in range(1000)]

    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"result": [{"values": values}]}})

    client = httpx.Client(base_url="https://loki.test", transport=httpx.MockTransport(answer))

    with pytest.raises(CaptureIncomplete):
        Loki(client=client).calls(1, 99)
