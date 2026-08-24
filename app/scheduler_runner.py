from __future__ import annotations

import logging
import signal
import threading
from typing import Any

from app.scheduler import RecurringJobScheduler

logger = logging.getLogger("scheduler.runner")


class SchedulerRunner:
    def __init__(self, poll_interval: float = 30.0) -> None:
        self.scheduler = RecurringJobScheduler(poll_interval=poll_interval)
        self.stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def request_stop(self) -> None:
        self.stop_event.set()
        self.scheduler.request_stop()

    def start(self) -> threading.Thread:
        self.stop_event.clear()
        self._thread = threading.Thread(target=self.run, name="recurring-scheduler", daemon=True)
        self._thread.start()
        return self._thread

    def run(self) -> None:
        self.scheduler.run(stop_event=self.stop_event)

    def install_signal_handlers(self) -> None:
        def _handle_shutdown(signum: int, frame: Any) -> None:
            logger.info("received shutdown signal=%s; stopping scheduler", signum)
            self.request_stop()

        signal.signal(signal.SIGINT, _handle_shutdown)
        signal.signal(signal.SIGTERM, _handle_shutdown)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runner = SchedulerRunner()
    runner.install_signal_handlers()
    logger.info("starting recurring scheduler service")
    try:
        runner.run()
    except KeyboardInterrupt:
        logger.info("keyboard interrupt received; stopping recurring scheduler")
        runner.request_stop()


if __name__ == "__main__":
    main()
