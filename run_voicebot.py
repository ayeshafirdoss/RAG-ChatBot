#!/usr/bin/env python3
"""
Production entry point for the modular voice bot WebSocket server.

Distributed layout (split from ``services/voicebot_service.py``).
The monolith file is kept for rollback; use this script for the modular package.
"""
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.voicebot.logging import setup_stdio_logging  # noqa: E402
from services.voicebot.server import main  # noqa: E402


if __name__ == "__main__":
    setup_stdio_logging()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Server stopped.", file=sys.stderr)
