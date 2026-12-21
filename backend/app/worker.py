"""Worker process: scheduler and Telegram bot (added in tasks 1.5 and 1.6).

For now it only starts, logs and waits, so `docker compose up` runs every service.
Run exactly one instance.
"""

import logging
import signal
import threading
from types import FrameType

logger = logging.getLogger("worker")

_stop = threading.Event()


def _handle_signal(signum: int, _frame: FrameType | None) -> None:
    logger.info("worker stopping (signal %s)", signum)
    _stop.set()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_signal)
    logger.info("worker started; no jobs scheduled yet")
    while not _stop.wait(timeout=60):
        pass


if __name__ == "__main__":
    main()
