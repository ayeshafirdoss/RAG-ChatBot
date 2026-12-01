#!/usr/bin/env python3
"""
Main entry point for LiveKit API Server (3-Layer Architecture)

Usage:
    python3 main.py

Configuration:
    All configuration is read from config.yaml file
"""

import sys
from pathlib import Path

# systemd uses venv; extra deps live in venv-user (livekit-api, groq, etc.)
_ROOT = Path(__file__).resolve().parent
_VENV_USER_SITE = (
    _ROOT / "venv-user" / f"lib/python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
)
if _VENV_USER_SITE.is_dir() and str(_VENV_USER_SITE) not in sys.path:
    sys.path.insert(0, str(_VENV_USER_SITE))

import logging
import os

import uvicorn
from utils.config import (
    apply_servers_to_environ,
    get_api_server_host,
    get_api_server_port,
    get_livekit_http_url,
    get_livekit_ws_url,
)

# Load config/servers.yaml into environ for MySQL / Redis / Mongo / recordings.
apply_servers_to_environ()

# Setup logging (console only, no file logging)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

logger = logging.getLogger(__name__)


def _raise_nofile_limit() -> None:
    """Best-effort increase of RLIMIT_NOFILE for high-concurrency bulk calls."""
    try:
        import resource

        target = int(os.environ.get("NOFILE_SOFT_LIMIT", "65535") or "65535")
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        new_soft = min(max(soft, target), hard)
        if new_soft != soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (new_soft, hard))
        logger.info("RLIMIT_NOFILE soft=%s hard=%s (target=%s)", new_soft, hard, target)
    except Exception as e:
        logger.warning("Unable to adjust RLIMIT_NOFILE: %s", e)


def main():
    """Main entry point"""
    _raise_nofile_limit()
    # Get configuration from config.yaml
    host = get_api_server_host()
    port = get_api_server_port()
    
    logger.info("=" * 70)
    logger.info("Starting LiveKit API Server (3-Layer Architecture)")
    logger.info("=" * 70)
    logger.info(f"Host: {host}")
    logger.info(f"Port: {port}")
    logger.info(f"LiveKit HTTP URL: {get_livekit_http_url()}")
    logger.info(f"LiveKit WebSocket URL: {get_livekit_ws_url()}")
    logger.info(f"API Documentation: http://{host}:{port}/docs")
    logger.info(f"Health Check: http://{host}:{port}/health")
    logger.info("=" * 70)
    
    # Run server with new architecture
    uvicorn.run(
        "api.app:app",
        host=host,
        port=port,
        log_level="info",
        access_log=True,
        reload=False
    )


if __name__ == "__main__":
    main()
