"""
PRIO 131 (user: tested up to x50, 7500 nodes and 75 000 routes; the Tk thread must not hang on a slow Python 3.8
computer): the routing window's local routing.snapshot copies the whole table - in the Tk thread that was 1.4 s at
x50 every second. routing.snapshot is an any_thread query (core/ui_port/queries.ANY_THREAD_QUERIES, R73): a local
client may ask it in any thread. For a big table the window asks it in this helper thread; the Tk thread only takes
the finished copy.

    fetch = SnapFetch()
    fetch.start(work)           # work() -> the window's snapshot (or None); one at a time, False while one runs
    got = fetch.poll()          # Tk thread, every tasker round: (True, snapshot) once it is there, else None
    fetch.busy                  # one runs

A failure of work() comes as (False, its text). Standard library only, Python >= 3.8.
"""
import queue
import threading

from cfg.logger_config import logger


class SnapFetch:
    def __init__(self):
        self._done = queue.Queue()
        self.busy = False

    def start(self, work) -> bool:
        if self.busy:
            return False
        self.busy = True

        def run():
            try:
                self._done.put((True, work()))
            except Exception as ex:     # noqa: BLE001 - said to the window, which logs and shows it
                logger.debug(f'Routing window: snapshot fetch: {ex!r}')
                self._done.put((False, f'{type(ex).__name__}: {ex}'))
        threading.Thread(target=run, name='routing-snapshot', daemon=True).start()
        return True

    def poll(self):
        try:
            got = self._done.get_nowait()
        except queue.Empty:
            return None
        self.busy = False
        return got
