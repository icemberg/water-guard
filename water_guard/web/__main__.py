"""Start the screen: python -m water_guard.web"""

import sys

import uvicorn

from water_guard.build import build_product, tracing
from water_guard.config import load_settings
from water_guard.logs import configure_logging
from water_guard.web.app import create_app

_LOCAL = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level, sys.stdout)
    with tracing(settings):
        app = create_app(build_product(settings), settings)
        address = f"http://{settings.web_host}:{settings.web_port}"
        print(f"water-guard is starting on {address}", file=sys.stderr)
        if settings.web_host not in _LOCAL:
            print("WARNING: this service has no login, and other computers can reach it. "
                  "Put it behind a proxy that does the sign-in.", file=sys.stderr)
        uvicorn.run(
            app, host=settings.web_host, port=settings.web_port, log_config=None,
            access_log=False, server_header=False, limit_concurrency=200,
            proxy_headers=bool(settings.web_trusted_proxies),
            forwarded_allow_ips=list(settings.web_trusted_proxies),
            timeout_graceful_shutdown=15,
        )


if __name__ == "__main__":  # the solver processes import this file again
    main()
