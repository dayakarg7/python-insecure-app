"""FastAPI entry point for the greeting application."""

from html import escape
from typing import Annotated

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse

from app.config import MAX_NAME_LENGTH, Settings, load_settings
from app.public_ip import UNKNOWN_IP, PublicIpService
from app.server_logging import safe_server_logging


def create_app(
    settings: Settings | None = None,
    *,
    ip_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create an app with independent settings and an optional test transport."""
    settings = settings if settings is not None else load_settings()
    ip_service = PublicIpService.from_settings(settings)
    application = FastAPI(
        title="Try Hack Me",
        description="An anonymous greeting and optional public IP display.",
        version="0.0.1337",
        debug=settings.debug,
        lifespan=safe_server_logging,
    )

    @application.exception_handler(RequestValidationError)
    async def validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Keep the validation error shape without echoing rejected input.
        detail = [
            {key: error[key] for key in ("loc", "msg", "type")}
            for error in exc.errors()
        ]
        return JSONResponse({"detail": detail}, status_code=422)

    @application.get("/", response_class=HTMLResponse)
    async def try_hack_me(
        name: Annotated[str, Query(max_length=MAX_NAME_LENGTH)] = "",
    ) -> HTMLResponse:
        """Greet the visitor and show the verified upstream IP, if available."""
        public_ip = (
            await ip_service.lookup(transport=ip_transport)
            if ip_service
            else UNKNOWN_IP
        )
        greeting = escape(name or settings.default_greeting_name)
        return HTMLResponse(
            f"<h1>Hello, {greeting}!</h1>"
            f"<h2>Public IP: <code>{escape(public_ip)}</code></h2>"
        )

    return application


app = create_app()
