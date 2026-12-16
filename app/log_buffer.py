"""Keeps the most recent application log lines in memory so Developer Settings can show them live.
Only the `mm.*` loggers (API traffic, media processing, maintenance) are captured. Tracebacks are reduced to the exception
type, and the API tracer already leaves out query strings and headers, so no credentials end up here."""
import logging
import threading
from collections import deque
from datetime import datetime, timezone

SIZE = 1000
_handler = None


class BufferHandler(logging.Handler):
    def __init__(self, size=SIZE):
        super().__init__(logging.INFO)
        self.buffer, self.seq, self._mu = deque(maxlen=size), 0, threading.Lock()

    def emit(self, record):
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a malformed log call must never break the caller
            msg = str(record.msg)
        if record.exc_info and record.exc_info[0]:
            msg += f" [{record.exc_info[0].__name__}]"
        with self._mu:
            self.seq += 1
            self.buffer.append({"seq": self.seq, "level": record.levelname, "levelno": record.levelno,
                                "source": record.name.split(".", 1)[-1], "msg": msg[:600],
                                "t": datetime.fromtimestamp(record.created, timezone.utc).isoformat()})

    def read(self, after=0, limit=300, source=None, min_level=0):
        """Entries newer than `after` (the newest `limit` when after is 0). Also reports whether older lines were
        dropped because the buffer filled up, so the page can say so instead of hiding a gap."""
        with self._mu:
            snapshot, last = list(self.buffer), self.seq
        oldest = snapshot[0]["seq"] if snapshot else last + 1
        rows = [e for e in snapshot if e["seq"] > after and e["levelno"] >= min_level and (not source or e["source"] == source)]
        rows = rows[-limit:] if after == 0 else rows[:limit]
        return rows, last, bool(after and after + 1 < oldest)

    def clear(self):
        with self._mu:
            self.buffer.clear()


def install():
    """Start capturing. Safe to call more than once; returns the handler."""
    global _handler
    if _handler is None:
        _handler = BufferHandler()
        root = logging.getLogger("mm")
        root.addHandler(_handler)
        if root.level == logging.NOTSET:
            root.setLevel(logging.INFO)
    return _handler


def handler():
    return _handler or install()
