"""WebSocket server entry point."""
import asyncio
import json
import logging
import os

import websockets

from services.voicebot.handler import handle_websocket_connection
from services.voicebot.logging import setup_stdio_logging

async def main():
    setup_stdio_logging()
    # Optionally load configuration from config.json.
    config_file = "config.json"
    if os.path.exists(config_file):
        with open(config_file, "r") as f:
            config = json.load(f)
        # If PORT is explicitly provided (e.g. PORT=9080), do not override it from config.json.
        if not os.environ.get("PORT"):
            os.environ["PORT"] = str(config["server"]["port"])
        logging.getLogger("default").info("Configuration loaded from config.json")
    # Default to 9180 because the adapter/API examples use ws://localhost:9180
    port = int(os.environ.get("PORT", "9180"))
    server = await websockets.serve(handle_websocket_connection, '0.0.0.0', port)
    logging.getLogger("default").info(f"WebSocket Voice Bot server listening on port {port}")
    async with server:
        await server.serve_forever()
