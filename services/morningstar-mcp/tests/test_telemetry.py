import logging

from mcp_configs import LoggingSettings
import pytest
from sqlalchemy import create_engine
from sqlalchemy import text

from morningstar_mcp.telemetry import init_telemetry


def test_the_mcp_client_logs_only_its_exceptions_whatever_its_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    init_telemetry(LoggingSettings.model_validate({"library_log_levels": {"mcp": "DEBUG"}}))
    client_logger = logging.getLogger("mcp.client.streamable_http")

    with caplog.at_level(logging.DEBUG, logger="mcp.client.streamable_http"):
        client_logger.debug("Sending client message: fund ARGUMENT-SENTINEL")
        client_logger.error("Unexpected content type: CONTENT-TYPE-SENTINEL")
        try:
            raise ValueError("unparsable")
        except ValueError:
            client_logger.exception("Error parsing JSON response")

    assert "ARGUMENT-SENTINEL" not in caplog.text
    assert "CONTENT-TYPE-SENTINEL" not in caplog.text
    assert "Error parsing JSON response" in caplog.text


def test_the_rows_a_query_returns_stay_out_of_the_log_whatever_its_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    init_telemetry(LoggingSettings.model_validate({"library_log_levels": {"sqlalchemy": "DEBUG"}}))
    engine = create_engine("sqlite://")

    with caplog.at_level(logging.DEBUG, logger="sqlalchemy.engine"), engine.connect() as connection:
        rows = connection.execute(text("SELECT 'CODE' || '-SENTINEL' AS code")).all()

    assert rows == [("CODE-SENTINEL",)]
    assert "SELECT 'CODE'" in caplog.text
    assert "CODE-SENTINEL" not in caplog.text
