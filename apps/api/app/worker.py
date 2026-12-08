"""Worker process entry point.

A real task queue (Celery with Redis) arrives in Phase 5. Until then this
process idles so the compose stack has a genuine ``worker`` service to run,
and the entry point exists for later phases.
"""

import logging
import time

from app.core.config import get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)

IDLE_INTERVAL_SECONDS = 30


def main() -> None:
    """Run the idle worker loop until the process is stopped."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Worker started (env=%s); no task queue is configured yet", settings.env)
    try:
        while True:
            logger.debug("Worker idle; sleeping %s seconds", IDLE_INTERVAL_SECONDS)
            time.sleep(IDLE_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
