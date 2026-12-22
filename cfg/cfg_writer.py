"""
Background writer for PoPT data files (Cleanup AP-12a, DEV-Config K2).

The owner of the data (the core tasker) serialises it to bytes - fast and in a consistent
state - and hands the bytes to this writer. One daemon thread writes them with
cfg_fnc.write_file_atomic(), so the slow part (disk, fsync) no longer blocks the tasker or the
GUI. Pattern: core/routing/config_saver.py.

* submit(path, data): any thread, never blocks. Per path only the newest bytes are kept
  (several requests in a row are written once).
* submit_producer(path, fn): like submit, but fn() makes the bytes in the writer thread
  (Autosave V2, S0): the caller only marks the data as changed. fn() returns bytes, or None
  for 'nothing changed' (then nothing is written). Per path only the newest request counts,
  and fn() is called once per pass. An exception in fn() counts as a failed write.
* priority paths (e.g. the main config) are written before the others of the same pass,
  and flush() waits for them first, so a slow UserDB/MH write does not push the main
  config past the shutdown timeout.
* A failed write is not repeated by the writer: the next submit brings fresh data. The bytes
  of the last failed write stay available for write_failed_now() (synchronous rewrite at
  shutdown). Logging (LOG_LEITFADEN): first failure of a series ERROR with traceback, then
  WARNING every WARN_EVERY failures, INFO when the file is written again. A failing
  producer is never called again by write_failed_now(): only bytes already made are rewritten.

Core module: no tkinter, Python >= 3.8.
"""
import os
import threading

from cfg import cfg_notices
from cfg.cfg_fnc import write_file_atomic
from cfg.logger_config import logger

WARN_EVERY = 10     # failures of a series between two WARNING lines


class BackgroundFileWriter:
    def __init__(self, name: str = 'CfgWriter', write_fn=write_file_atomic):
        self._name = name
        self._write_fn = write_fn       # (path, write_fn(file_obj)) like write_file_atomic
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._pending = {}              # path -> bytes or producer fn, insertion order
        self._priority = set()          # paths written first
        self._failed = {}               # path -> bytes of the last failed write
        self._fail_count = {}           # path -> failures in the current series
        self._busy_path = None          # path being written right now
        self._thread = None
        self._stop = False
        self.written = 0
        self.failed = 0

    # ------------------------------------------------------------------
    # API (any thread)
    def submit(self, path: str, data: bytes, priority: bool = False):
        """ Write data to path soon. Never blocks. """
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError(f'{self._name}: data for {path} must be bytes, not {type(data).__name__}')
        self._queue(path, bytes(data), priority)

    def _queue(self, path: str, item, priority: bool):
        with self._lock:
            if self._stop:
                raise RuntimeError(f'{self._name}: stopped, {path} not accepted')
            self._pending.pop(path, None)       # newest request goes to the end of the order
            self._pending[path] = item
            if priority:
                self._priority.add(path)
            self._idle.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()
        self._wake.set()

    def submit_producer(self, path: str, fn, priority: bool = False):
        """ fn() makes the bytes for path in the writer thread (bytes, or None: nothing to
        write). Never blocks; a newer request for the same path replaces this one. """
        if not callable(fn):
            raise TypeError(f'{self._name}: producer for {path} must be callable, not {type(fn).__name__}')
        self._queue(path, fn, priority)

    def is_pending(self, path: str) -> bool:
        with self._lock:
            return path in self._pending or self._busy_path == path

    def flush(self, timeout: float = 5.0) -> bool:
        """ Wait until nothing is pending. Priority paths are written first anyway.
        True if everything was handled in time (failures included: see failed_paths()). """
        return self._idle.wait(timeout)

    def failed_paths(self) -> list:
        with self._lock:
            return list(self._failed)

    def write_failed_now(self) -> list:
        """ Caller's thread: write the bytes of failed writes once more, synchronously.
        Meant for shutdown, after stop(): paths with newer data pending or being written
        right now are skipped, so an older state never replaces a newer one.
        Returns the paths still failing. """
        with self._lock:
            todo = [(p, d) for p, d in self._failed.items()
                    if p not in self._pending and p != self._busy_path]
        still = []
        for path, data in todo:
            if not self._write(path, data):
                still.append(path)
        return still

    def stop(self, timeout: float = 5.0) -> bool:
        """ Flush and end the thread. New submits are refused afterwards. """
        done = self.flush(timeout)
        with self._lock:
            self._stop = True
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return done

    def discard(self, timeout: float = 5.0) -> list:
        """ Drop everything pending (also failed writes) and end the thread without writing it. A write
        running right now finishes first. New submits are refused afterwards. Returns the dropped paths. """
        with self._lock:
            dropped = list(self._pending)
            self._pending.clear()
            self._priority.clear()
            self._failed.clear()
            self._stop = True
            if self._busy_path is None:
                self._idle.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return dropped

    # ------------------------------------------------------------------
    # thread
    def _next(self):
        """ Under self._lock: (path, bytes or producer) to write next, priority paths first. """
        for path in self._pending:
            if path in self._priority:
                break
        else:
            path = next(iter(self._pending))
        return path, self._pending.pop(path)

    def _run(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                with self._lock:
                    if not self._pending:
                        self._busy_path = None
                        self._idle.set()
                        break
                    path, item = self._next()
                    self._busy_path = path
                if callable(item):
                    item = self._produce(path, item)
                if item is not None:
                    self._write(path, item)
            with self._lock:
                if self._stop and not self._pending:
                    return

    def _produce(self, path: str, fn):
        """ Writer thread: bytes of fn(), None if nothing is to be written or fn() failed. """
        try:
            data = fn()
            if data is not None and not isinstance(data, (bytes, bytearray)):
                raise TypeError(f'producer returned {type(data).__name__}, not bytes')
        except Exception as ex:
            self._failure(path, None, ex, 'not produced')
            return None
        return None if data is None else bytes(data)

    def _failure(self, path: str, data, ex: Exception, what: str):
        """ One failed write (or producer) of path; data: the bytes to keep for
        write_failed_now(), None keeps the bytes of an earlier failure. """
        name = os.path.basename(path)
        with self._lock:
            self.failed += 1
            if data is not None:
                self._failed[path] = data
            count = self._fail_count.get(path, 0) + 1
            self._fail_count[path] = count
        if count == 1:
            logger.error(f'{self._name}: {name} {what}: {ex!r} - old file kept', exc_info=True)
            # L4: the user sees it (monitor), once per file and THROTTLE_S while the disk stays full
            cfg_notices.add('cfg_note_not_written', path, type(ex).__name__, throttle=('write', path))
        elif count % WARN_EVERY == 0:
            logger.warning(f'{self._name}: {name} still not written ({count} failures in a row): {ex!r}')

    def _write(self, path: str, data: bytes) -> bool:
        name = os.path.basename(path)
        try:
            self._write_fn(path, lambda file: file.write(data))
        except Exception as ex:
            self._failure(path, data, ex, 'not written')
            return False
        with self._lock:
            self.written += 1
            self._failed.pop(path, None)
            count = self._fail_count.pop(path, 0)
        if count:
            logger.info(f'{self._name}: {name} written again after {count} failures')
        return True
