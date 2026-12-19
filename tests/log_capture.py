""" Test helper: collect log records of a logger (no files, no PoPT start).

    with LogCapture('PoPT') as cap:
        ...
    cap.records            # logging.LogRecord list
    cap.lines(fmt)         # formatted lines (default: the main log format)
    cap.messages(level)    # getMessage() of the records, optionally only one level
"""
import logging


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


class LogCapture:
    def __init__(self, name: str = 'PoPT', level: int = logging.DEBUG):
        self._logger = logging.getLogger(name)
        self._level = level
        self._old_level = None
        self._handler = _ListHandler()

    @property
    def records(self):
        return self._handler.records

    def messages(self, level=None):
        return [r.getMessage() for r in self.records if level is None or r.levelno == level]

    def lines(self, fmt: str = ''):
        from cfg.logger_config import LOG_FORMAT, LOG_DATEFMT
        formatter = logging.Formatter(fmt or LOG_FORMAT, datefmt=LOG_DATEFMT)
        return [formatter.format(r) for r in self.records]

    def __enter__(self):
        self._old_level = self._logger.level
        self._logger.setLevel(self._level)
        self._logger.addHandler(self._handler)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._old_level)
        return False
