"""Application settings from the environment and optional local .env."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_GREETING_NAME = "Guest"
MAX_NAME_LENGTH = 128
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class Settings:
    """Nonsecret application settings."""

    default_greeting_name: str = DEFAULT_GREETING_NAME
    debug: bool = False
    public_ip_service_url: str = ""
    public_ip_service_allowed_origin: str = ""
    public_ip_service_ca_file: str = ""


def load_settings(env_file: Path = ENV_FILE) -> Settings:
    """Read only app settings; explicit environment variables take precedence."""
    local = dotenv_values(env_file, interpolate=False)

    def get(name: str) -> str:
        return os.environ.get(name, local.get(name) or "").strip()

    greeting = get("DEFAULT_GREETING_NAME")
    if not greeting or len(greeting) > MAX_NAME_LENGTH:
        greeting = DEFAULT_GREETING_NAME

    return Settings(
        default_greeting_name=greeting,
        debug=get("DEBUG").lower() in {"true", "1", "yes", "y"},
        public_ip_service_url=get("PUBLIC_IP_SERVICE_URL"),
        public_ip_service_allowed_origin=get("PUBLIC_IP_SERVICE_ALLOWED_ORIGIN"),
        public_ip_service_ca_file=get("PUBLIC_IP_SERVICE_CA_FILE"),
    )
