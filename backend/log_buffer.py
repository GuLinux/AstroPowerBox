import logging
from collections import deque

BACKLOG_LINES = 20


class BacklogHandler(logging.Handler):
    """Keeps the latest log records in memory for /api/logs."""

    def __init__(self, capacity: int = BACKLOG_LINES):
        super().__init__()
        self._records = deque(maxlen=capacity)
        self.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))

    def emit(self, record):
        try:
            self._records.append(self.format(record) + '\n')
        except Exception:
            self.handleError(record)

    def backlog(self) -> str:
        with self.lock:
            return ''.join(self._records)


backlog_handler = BacklogHandler()
