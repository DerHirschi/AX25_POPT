"""
Guard for the helper threads of the mesh device drivers (reader, MeshCore sync, Meshtastic heartbeat).

A frame or a round that fails with an unexpected exception must not end the thread silently: the link would look
connected while the port hears nothing (DEV-Cleanup M4/M5/L5, long-run report r38). ThreadGuard counts the error,
logs it throttled (exception type and place, never frame content) and tells the thread to go on. After
UNEXPECTED_MAX errors in a row at the same place the device is declared lost, so that mesh/link.py reconnects
with its backoff.
"""
import logging
import threading
import traceback

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

UNEXPECTED_MAX = 20             # unexpected errors in a row at one place -> device lost (reconnect)


class ThreadGuard:
    def __init__(self, label: str, set_lost, stats: dict, limit: int = UNEXPECTED_MAX):
        self._label = label
        self._set_lost = set_lost
        self._stats = stats
        self._limit = max(1, int(limit))
        self._in_row = {}
        self._lock = threading.Lock()
        stats.setdefault('unexpected', 0)

    def ok(self, place: str):
        """ The place worked once: the count in a row starts again. """
        if self._in_row.get(place):
            with self._lock:
                self._in_row[place] = 0

    def failed(self, place: str, ex: BaseException) -> bool:
        """ Counts and logs an unexpected error. True: the device was declared lost, the thread should end. """
        with self._lock:
            in_row = self._in_row.get(place, 0) + 1
            self._in_row[place] = in_row
        give_up = in_row >= self._limit
        # traceback frames without str(ex): the message of e.g. a UnicodeDecodeError quotes frame bytes
        where = ''.join(traceback.format_tb(ex.__traceback__)).rstrip()
        text = (f'{self._label}: unexpected {type(ex).__name__} in {place}'
                + (f', {in_row} in a row - reconnecting' if give_up else ', skipped') + f'\n{where}')
        # the give-up line has its own key: it must not be swallowed by the 'skipped' lines before it (Cleanup)
        key = ('mesh_thread_guard_lost' if give_up else 'mesh_thread_guard', self._label, place)
        log_throttled(logger, logging.ERROR, key, text)
        with self._lock:
            self._stats['unexpected'] += 1          # after the log line: a visible count means it is written
        if give_up:
            self._set_lost()
        return give_up
