"""Exercise the greeting contract without launching a network listener."""

import asyncio
import logging
import ssl
from collections.abc import AsyncIterator
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import public_ip
from app.config import MAX_NAME_LENGTH, Settings, load_settings
from app.main import app, create_app

ORIGIN = "https://ip.example.test"
IP_URL = f"{ORIGIN}/ip"
IP_SETTINGS = Settings(
    public_ip_service_url=IP_URL,
    public_ip_service_allowed_origin=ORIGIN,
)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, *chunks: bytes) -> None:
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def expect_greeting(response: httpx.Response, name: str, address: str) -> None:
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == (
        f"<h1>Hello, {name}!</h1><h2>Public IP: <code>{address}</code></h2>"
    )


@pytest.mark.parametrize(
    ("query", "address", "expected_name"),
    [
        ({}, "192.0.2.1", "Guest"),
        ({"name": ""}, "2001:db8::2", "Guest"),
        ({"name": "Bob"}, "192.0.2.1", "Bob"),
        ({"name": "Zoë O'Neil & Co."}, "192.0.2.1", "Zoë O&#x27;Neil &amp; Co."),
    ],
)
def test_greeting_and_valid_ip(query, address, expected_name):
    def upstream(request: httpx.Request) -> httpx.Response:
        assert request.url == IP_URL
        assert request.method == "GET"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, stream=Chunks(address.encode(), b"\n"))

    with TestClient(
        create_app(IP_SETTINGS, ip_transport=httpx.MockTransport(upstream))
    ) as client:
        expect_greeting(client.get("/", params=query), expected_name, address)


def test_defaults_are_private_and_independent(monkeypatch, tmp_path):
    for name in (
        "DEFAULT_GREETING_NAME",
        "DEBUG",
        "PUBLIC_IP_SERVICE_URL",
        "PUBLIC_IP_SERVICE_ALLOWED_ORIGIN",
        "PUBLIC_IP_SERVICE_CA_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    default_app = create_app(load_settings(env_file))
    assert default_app.debug is False
    env_file.write_text("DEFAULT_GREETING_NAME=First\n", encoding="utf-8")
    first_app = create_app(load_settings(env_file))
    monkeypatch.setenv("DEFAULT_GREETING_NAME", "Second")
    second_app = create_app(load_settings(env_file))

    for instance, expected in (
        (default_app, "Guest"),
        (first_app, "First"),
        (second_app, "Second"),
    ):
        with TestClient(instance) as client:
            expect_greeting(client.get("/"), expected, "Unknown")
            expect_greeting(client.get("/", params={"name": ""}), expected, "Unknown")


def test_optional_query_schema_and_name_bound():
    # The exported app is the real ASGI entry point; schema does not call upstream.
    with TestClient(app) as client:
        parameters = client.get("/openapi.json").json()["paths"]["/"]["get"][
            "parameters"
        ]
    assert len(parameters) == 1
    parameter = parameters[0]
    assert parameter["name"] == "name"
    assert parameter["in"] == "query"
    assert parameter["required"] is False
    assert parameter["schema"]["type"] == "string"
    assert parameter["schema"]["maxLength"] == MAX_NAME_LENGTH

    with TestClient(create_app(Settings())) as client:
        name = "a" * MAX_NAME_LENGTH
        expect_greeting(client.get("/", params={"name": name}), name, "Unknown")
        too_long = name + "b"
        response = client.get("/", params={"name": too_long})
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["query", "name"]
        assert too_long not in response.text


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("", ORIGIN),
        (IP_URL, ""),
        ("http://ip.example.test/ip", ORIGIN),
        (IP_URL, "https://other.example.test"),
        (f"{ORIGIN}:8443/ip", ORIGIN),
        (IP_URL, f"{ORIGIN}/not-an-origin"),
    ],
)
def test_disabled_or_unapproved_upstream_does_not_connect(url, origin):
    settings = replace(
        IP_SETTINGS,
        public_ip_service_url=url,
        public_ip_service_allowed_origin=origin,
    )

    def upstream(_request: httpx.Request) -> httpx.Response:
        pytest.fail("Unexpected upstream request")

    with TestClient(
        create_app(settings, ip_transport=httpx.MockTransport(upstream))
    ) as client:
        expect_greeting(client.get("/"), "Guest", "Unknown")


def test_https_requires_certificate_and_hostname_verification():
    service = public_ip.PublicIpService.from_settings(
        replace(IP_SETTINGS, public_ip_service_url=f"{ORIGIN}:443/ip")
    )
    assert service is not None
    assert service.tls.verify_mode == ssl.CERT_REQUIRED
    assert service.tls.check_hostname


def test_bad_ca_disables_lookup_and_logs_no_path(tmp_path, caplog):
    ca_file = tmp_path / "unavailable-ca.pem"
    config = replace(IP_SETTINGS, public_ip_service_ca_file=str(ca_file))
    assert public_ip.PublicIpService.from_settings(config) is None
    assert "could not load certificate trust" in caplog.text
    assert str(ca_file) not in caplog.text


@pytest.mark.parametrize(
    "failure", ["http", "connect", "timeout", "redirect", "not_ip", "compressed"]
)
def test_lookup_failures_fall_back_without_redirect_or_raw_output(failure, caplog):
    calls = []

    def upstream(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        if failure == "http":
            return httpx.Response(503, stream=Chunks(b"unavailable upstream detail"))
        if failure == "connect":
            raise httpx.ConnectError("unavailable upstream detail")
        if failure == "timeout":
            raise httpx.ReadTimeout("unavailable upstream detail")
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": f"{ORIGIN}/other"})
        if failure == "compressed":
            return httpx.Response(
                200, headers={"Content-Encoding": "gzip"}, stream=Chunks(b"192.0.2.1")
            )
        return httpx.Response(200, stream=Chunks(b"unavailable upstream detail"))

    caplog.set_level(logging.DEBUG, logger=public_ip.__name__)
    with TestClient(
        create_app(IP_SETTINGS, ip_transport=httpx.MockTransport(upstream))
    ) as client:
        response = client.get("/")
        expect_greeting(response, "Guest", "Unknown")
        assert "unavailable upstream detail" not in response.text
        assert "Traceback" not in response.text
    assert calls == [IP_URL]
    assert "using fallback" in caplog.text
    assert "unavailable upstream detail" not in caplog.text


@pytest.mark.parametrize("overflow", [False, True])
def test_stream_uses_exact_byte_limit_and_closes_on_rejection(overflow):
    first = b"192.0.2.1"
    padding = b" " * (public_ip.MAX_IP_RESPONSE_BYTES - len(first))
    stream = Chunks(first, padding, b" " if overflow else b"")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
    with TestClient(create_app(IP_SETTINGS, ip_transport=transport)) as client:
        address = "Unknown" if overflow else "192.0.2.1"
        expect_greeting(client.get("/"), "Guest", address)
    assert stream.closed


def test_declared_oversize_is_rejected_before_streaming():
    class Unreadable(httpx.AsyncByteStream):
        def __aiter__(self) -> AsyncIterator[bytes]:
            pytest.fail("The oversized response body must not be read")

    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            headers={"Content-Length": str(public_ip.MAX_IP_RESPONSE_BYTES + 1)},
            stream=Unreadable(),
        )
    )
    with TestClient(create_app(IP_SETTINGS, ip_transport=transport)) as client:
        expect_greeting(client.get("/"), "Guest", "Unknown")


def test_total_deadline_does_not_block_other_requests():
    assert public_ip.IP_LOOKUP_DEADLINE == 2.0

    async def exercise() -> None:
        lookup_started = asyncio.Event()
        cancellation_seen = asyncio.Event()
        calls = 0

        class SlowBody(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield b"192."
                lookup_started.set()
                try:
                    await asyncio.sleep(5)
                finally:
                    cancellation_seen.set()
                yield b"0.2.1"

        async def upstream(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(200, stream=SlowBody())
            return httpx.Response(200, stream=Chunks(b"192.0.2.2"))

        application = create_app(
            IP_SETTINGS, ip_transport=httpx.MockTransport(upstream)
        )
        async with (
            asyncio.timeout(2.5),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://testserver",
            ) as client,
        ):
            loop = asyncio.get_running_loop()
            started = loop.time()
            slow = asyncio.create_task(client.get("/"))
            try:
                await lookup_started.wait()
                fast = await client.get("/", params={"name": "Bob"})
                expect_greeting(fast, "Bob", "192.0.2.2")
                assert not slow.done()
            finally:
                expect_greeting(await slow, "Guest", "Unknown")
            assert cancellation_seen.is_set()
            assert loop.time() - started >= public_ip.IP_LOOKUP_DEADLINE

    asyncio.run(exercise())
