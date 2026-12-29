"""Check the pinned server log contract using benign in-process log records."""

import logging

import httpx
from fastapi.testclient import TestClient
from uvicorn.logging import AccessFormatter

from app.config import Settings
from app.main import create_app

ACCESS_FORMAT = '%s - "%s %s HTTP/%s" %d'
LOGGERS = ("uvicorn.access", "uvicorn.error", "httpx")


def test_access_logs_preserve_formatter_fields_without_request_values(caplog):
    for name in LOGGERS:
        caplog.set_level(logging.INFO, logger=name)
    access = logging.getLogger("uvicorn.access")
    diagnostics = logging.getLogger("uvicorn.error")
    with TestClient(create_app(Settings())):
        access.info(
            ACCESS_FORMAT, "192.0.2.1:1000", "GET", "/?name=Greeter", "1.1", 200
        )
        access.info(ACCESS_FORMAT, "192.0.2.1:1000", "GET", "/not-a-route", "1.1", 404)
        access.info("unrecognized access shape: %s", "Greeter")
        diagnostics.info('%s - "WebSocket %s" 403', "192.0.2.1:1000", "/?name=Greeter")
        diagnostics.info("Application startup complete.")

    formatter = AccessFormatter(
        fmt="%(client_addr)s %(request_line)s %(status_code)s", use_colors=False
    )
    assert [
        formatter.format(record)
        for record in caplog.records
        if record.name == access.name
    ] == ["- GET / HTTP/1.1 200 OK", "- GET /(unmatched) HTTP/1.1 404 Not Found"]
    assert "Application startup complete." in caplog.text
    for marker in ("192.0.2.1", "Greeter", "not-a-route", "unrecognized access shape"):
        assert marker not in caplog.text


def test_outbound_url_is_not_logged_and_nested_filters_restore(caplog):
    caplog.set_level(logging.INFO, logger="httpx")
    loggers = [logging.getLogger(name) for name in LOGGERS]
    original = [tuple(logger.filters) for logger in loggers]
    origin = "https://ip.example.test"
    url = f"{origin}/fixture-upstream"
    requests = []

    def upstream(request: httpx.Request) -> httpx.Response:
        requests.append(request.url)
        return httpx.Response(503)

    application = create_app(
        Settings(public_ip_service_url=url, public_ip_service_allowed_origin=origin),
        ip_transport=httpx.MockTransport(upstream),
    )
    with TestClient(application) as client:
        outer = [tuple(logger.filters) for logger in loggers]
        assert all(
            len(current) == len(previous) + 1
            for current, previous in zip(outer, original, strict=True)
        )
        with TestClient(create_app(Settings())):
            assert all(
                len(logger.filters) == len(previous) + 1
                for logger, previous in zip(loggers, outer, strict=True)
            )
        assert [tuple(logger.filters) for logger in loggers] == outer

        response = client.get("/")
        assert response.status_code == 200
        assert "Unknown" in response.text
        assert requests == [url]
        assert not [record for record in caplog.records if record.name == "httpx"]
    assert [tuple(logger.filters) for logger in loggers] == original
