"""Fetch an IP address only from an explicitly approved HTTPS origin."""

import asyncio
import logging
import ssl
from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx

from app.config import Settings

IP_LOOKUP_DEADLINE = 2.0
MAX_IP_RESPONSE_BYTES = 128
UNKNOWN_IP = "Unknown"

logger = logging.getLogger(__name__)


def _https_url(value: str) -> httpx.URL:
    parsed = urlsplit(value)
    url = httpx.URL(value)
    if (
        url.scheme != "https"
        or not parsed.hostname
        or not url.host
        or parsed.username is not None
        or any(char in value for char in "?#\\")
        or (url.port is not None and not 1 <= url.port <= 65535)
    ):
        raise ValueError("Expected an HTTPS URL without credentials, query or fragment")
    return url


@dataclass(frozen=True)
class PublicIpService:
    """Validated endpoint and certificate trust configuration."""

    endpoint: httpx.URL
    tls: ssl.SSLContext

    @classmethod
    def from_settings(cls, settings: Settings) -> "PublicIpService | None":
        if not settings.public_ip_service_url:
            return None
        try:
            endpoint = _https_url(settings.public_ip_service_url)
            origin = _https_url(settings.public_ip_service_allowed_origin)
            if origin.path != "/" or (endpoint.host, endpoint.port) != (
                origin.host,
                origin.port,
            ):
                raise ValueError("Endpoint must match the approved origin")
        except (httpx.InvalidURL, ValueError):
            logger.warning("Public IP lookup disabled: invalid or unapproved endpoint")
            return None

        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            if settings.public_ip_service_ca_file:
                context.load_verify_locations(cafile=settings.public_ip_service_ca_file)
            else:
                context.load_default_certs()
        except (OSError, ValueError):
            logger.warning(
                "Public IP lookup disabled: could not load certificate trust"
            )
            return None
        return cls(endpoint, context)

    async def lookup(self, *, transport: httpx.AsyncBaseTransport | None = None) -> str:
        """Return a canonical IP address or the public fallback."""
        try:
            async with (
                asyncio.timeout(IP_LOOKUP_DEADLINE),
                httpx.AsyncClient(
                    verify=self.tls,
                    trust_env=False,
                    follow_redirects=False,
                    transport=transport,
                    timeout=IP_LOOKUP_DEADLINE,
                ) as client,
                client.stream(
                    "GET",
                    self.endpoint,
                    headers={"Accept": "text/plain", "Accept-Encoding": "identity"},
                ) as response,
            ):
                response.raise_for_status()
                encoding = response.headers.get("content-encoding", "identity")
                if encoding.lower() != "identity":
                    raise ValueError("Expected an uncompressed IP response")
                length = response.headers.get("content-length")
                if length is not None and int(length) > MAX_IP_RESPONSE_BYTES:
                    raise ValueError("IP response exceeded the byte limit")
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > MAX_IP_RESPONSE_BYTES:
                        raise ValueError("IP response exceeded the byte limit")
                    body.extend(chunk)
                text = body.decode("ascii").strip()
                if "%" in text:
                    raise ValueError(
                        "Expected an IP address without a scope identifier"
                    )
                return str(ip_address(text))
        except (httpx.HTTPError, TimeoutError, ValueError):
            logger.debug("Public IP lookup failed; using fallback")
            return UNKNOWN_IP
