"""Local entrypoint: ``python -m expense_tracker_mcp``."""

from __future__ import annotations

import uvicorn

from .app import create_http_app
from .config import Settings
from .observability.logging import configure_logging


def main() -> None:
    settings = Settings()  # type: ignore[call-arg]
    configure_logging(settings.log_level)
    app = create_http_app(settings)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
