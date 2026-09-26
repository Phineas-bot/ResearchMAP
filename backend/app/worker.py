import json
import logging
import os
import signal
import time
from pathlib import Path

from app.system.readiness import build_readiness_service
from app.system.settings import RuntimeSettings

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("researchmap.worker")
running = True


def stop_worker(_signum: int, _frame: object) -> None:
    global running
    running = False


def main() -> None:
    signal.signal(signal.SIGTERM, stop_worker)
    signal.signal(signal.SIGINT, stop_worker)
    settings = RuntimeSettings.from_environment()
    interval = settings.worker_heartbeat_seconds
    heartbeat_path = Path(settings.worker_heartbeat_path)
    heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
    readiness = build_readiness_service(settings)

    logger.info("ResearchMAP worker started")
    while running:
        checks = readiness.check()
        payload = {
            "status": "ready" if all(check.ready for check in checks) else "degraded",
            "dependencies": {
                check.name: "ready" if check.ready else "unavailable" for check in checks
            },
        }
        heartbeat_path.touch()
        logger.info("worker heartbeat %s", json.dumps(payload, sort_keys=True))
        time.sleep(interval)
    logger.info("ResearchMAP worker stopped")


if __name__ == "__main__":
    main()
