"""One-command local launcher CLI for YasCareer."""

from __future__ import annotations

import argparse
import os

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Run YasCareer local-first server.")
    parser.add_argument("--host", default=os.environ.get("YASCAREER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("YASCAREER_PORT", "8780")))
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload for development.")
    args = parser.parse_args()

    uvicorn.run(
        "yascareer.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
