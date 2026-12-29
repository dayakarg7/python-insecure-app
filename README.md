# Python Insecure App

This app is a hardened version of the anonymous greeting demo. Do not serve the original teaching revision. The supported local runtime is CPython 3.13. Use this app on loopback only; this is not a public deployment guide.

## Local setup and launch

From the repository root on x86-64 GNU/Linux, use CPython 3.13, [`uv`](https://docs.astral.sh/uv/) 0.13.4, and [`just`](https://just.systems/). The lock was generated for CPython 3.13.16 and glibc 2.39. Install the reviewed runtime lock into a fresh virtual environment:

```sh
python3.13 -m venv .venv
. .venv/bin/activate
just install_common
python -m pip check
```

The install checks hashes and uses wheels only. It does not regenerate or upgrade the locks.

With debug and IP lookup off, start the app on loopback:

```sh
python -m fastapi run app/main.py --host 127.0.0.1 --port 1337
```

Open `http://127.0.0.1:1337/` for the default greeting. You can supply a name, for example `http://127.0.0.1:1337/?name=Taylor`. `GET /` is anonymous and returns HTML with the name rendered as text. Names over 128 characters return HTTP 422 without echoing the rejected value. `/openapi.json` describes the API.

## Configuration

For local use, set values in the process environment or in the repository-root `.env` file. The app reads `.env` values literally, without variable expansion. Process values take precedence, including explicit empty strings. Keep `DEBUG` off and do not commit `.env` files.

| Setting | Purpose |
| --- | --- |
| `DEFAULT_GREETING_NAME` | Public text used when `name` is omitted or empty. Empty values or values over 128 characters fall back to `Guest`. Never put a secret here. |
| `DEBUG` | Defaults off. Leave it off for the supported launch and checks. |
| `PUBLIC_IP_SERVICE_URL` | Optional HTTPS endpoint. It may have a path, but no credentials, query, or fragment. Leave it unset for local use. |
| `PUBLIC_IP_SERVICE_ALLOWED_ORIGIN` | Approved HTTPS scheme, host and port, with no path beyond `/`. It must match the endpoint's origin. |
| `PUBLIC_IP_SERVICE_CA_FILE` | Optional CA bundle used instead of the default trust store. TLS certificate and hostname checks remain enabled. |

Lookup is disabled by default. When enabled, it uses only operator configuration, ignores ambient proxies, and does not follow redirects. It accepts an uncompressed response of at most 128 bytes containing a valid IPv4 or IPv6 address within a two-second total deadline. Disabled lookup, invalid configuration, and upstream failures leave the greeting available and display `Unknown`. Development and tests should not use a live IP service.

## Runtime logs

At server startup, the app installs filters for the lifetime of the ASGI app. Access logs retain the HTTP method, known route, protocol, and status, but omit the client address and query. Unknown paths are logged as `/(unmatched)`, and unrecognized access records are dropped. HTTPX's URL-bearing logs are suppressed; Uvicorn startup messages and the app's sanitized lookup diagnostics remain. Shutdown removes the app's filters. Keep ASGI lifespan enabled to retain this behavior.

## Local verification

Use a fresh active virtual environment as above and sync the development lock instead of the runtime lock:

```sh
just install_dev
python -m pip check
python -m pytest -q -p no:cacheprovider tests
python -m ruff format --check --no-cache app tests
python -m ruff check --no-cache app tests
python -m bandit -q -r app
```

The tests use controlled transports and do not call a live IP service. `just requirements` regenerates the committed hash locks from the `.in` inputs with the pinned resolver settings. Normal installs and tests do not regenerate them.

## Validation scope

This change is scoped to host validation. Debian image validation is excluded: the image build, container smoke tests, and operating-system advisory checks were not run. Compose/Caddy, other image variants, and the legacy active scan recipes are outside the supported paths.
