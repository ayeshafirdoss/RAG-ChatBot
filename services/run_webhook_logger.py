
import sys
import logging
from pathlib import Path

_PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import uvicorn
from utils.config import (
    get_webhook_logger_host,
    get_webhook_logger_port,
    get_webhook_logger_logs_dir
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

logger = logging.getLogger(__name__)


def main():
    host = get_webhook_logger_host()
    port = get_webhook_logger_port()
    logs_dir = get_webhook_logger_logs_dir()
    
    webhook_logs_dir = Path(logs_dir)
    webhook_logs_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info("=" * 70)
    logger.info("Starting Webhook Logger Service")
    logger.info("=" * 70)
    logger.info(f"Host: {host}")
    logger.info(f"Port: {port}")
    logger.info(f"Webhook Logs Directory: {webhook_logs_dir}")
    logger.info(f"API Documentation: http://{host}:{port}/docs")
    logger.info(f"Health Check: http://{host}:{port}/health")
    logger.info(f"Webhook Endpoint: http://{host}:{port}/webhook/log")
    logger.info("=" * 70)
    
    uvicorn.run(
        "services.webhook_logger:app",
        host=host,
        port=port,
        log_level="info",
        access_log=True,
        reload=False
    )


if __name__ == "__main__":
    main()
