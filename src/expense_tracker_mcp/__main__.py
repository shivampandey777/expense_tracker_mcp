"""Local entrypoint: ``python -m expense_tracker_mcp``."""

from __future__ import annotations

import uvicorn

from .app import create_http_app
from .config import Settings
from .observability.logging import configure_logging


def main() -> None:
    configure_logging()
    settings = Settings()  # type: ignore[call-arg]
    app = create_http_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
