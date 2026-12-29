"""Keep runtime logs useful without including inbound or outbound request data."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from copy import copy
from http import HTTPMethod

from fastapi import FastAPI

_HTTP_REQUEST_LINE = '%s - "%s %s HTTP/%s" %d'
_HTTP_VERSIONS = {"1.0", "1.1", "2", "2.0", "3", "3.0"}


def _access_filter(
    routes: frozenset[str],
) -> Callable[[logging.LogRecord], logging.LogRecord | bool]:
    def sanitize(record: logging.LogRecord) -> logging.LogRecord | bool:
        args = record.args
        if (
            record.msg != _HTTP_REQUEST_LINE
            or not isinstance(args, tuple)
            or len(args) != 5
            or record.exc_info
            or record.stack_info
        ):
            return False

        _, method, target, version, status = args
        if (
            not isinstance(target, str)
            or not isinstance(version, str)
            or version not in _HTTP_VERSIONS
            or not isinstance(status, int)
            or not 100 <= status <= 599
        ):
            return False

        path = target.partition("?")[0]
        # Leave Uvicorn's five formatter fields intact, but not the raw values.
        safe = copy(record)
        safe.args = (
            "-",
            method if isinstance(method, str) and method in HTTPMethod else "OTHER",
            path if path in routes else "/(unmatched)",
            version,
            status,
        )
        return safe

    return sanitize


@asynccontextmanager
async def safe_server_logging(application: FastAPI) -> AsyncIterator[None]:
    """Protect framework loggers for the lifetime of this app instance."""
    paths = frozenset(
        path for route in application.routes if (path := getattr(route, "path", None))
    )
    filters = (
        (logging.getLogger("uvicorn.access"), _access_filter(paths)),
        # Uvicorn emits WebSocket request lines through the diagnostic logger.
        (
            logging.getLogger("uvicorn.error"),
            lambda record: (
                isinstance(record.msg, str) and "websocket" not in record.msg.casefold()
            ),
        ),
        # HTTPX includes the URL at INFO; the lookup logs a separate safe failure.
        (logging.getLogger("httpx"), lambda _record: False),
    )
    for logger, log_filter in filters:
        logger.addFilter(log_filter)
    try:
        yield
    finally:
        for logger, log_filter in filters:
            logger.removeFilter(log_filter)
