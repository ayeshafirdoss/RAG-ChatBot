"""``python -m services.voicebot`` entry point."""
import asyncio
import sys

from services.voicebot.logging import setup_stdio_logging
from services.voicebot.server import main


if __name__ == "__main__":
    setup_stdio_logging()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Server stopped.", file=sys.stderr)
