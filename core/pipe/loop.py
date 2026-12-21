"""
PipeLoop (P3b S4): ONE thread for all pipes (no thread per round any more, S3).

A channel = one backend + two ByteQueues:
    to_backend   AX.25 side puts (port thread, never blocks), the loop writes it to the backend
    to_ax25      the loop puts what the backend gives, the AX.25 side takes it (core tasker)
Back-pressure: the loop reads a backend only while to_ax25 has room; it watches a socket for writing only while
to_backend has data. Sockets go through select() (timeout 0.2 s, woken at once by put via a socketpair);
backends without fileno (file, serial reader thread) are asked every round. tick() runs every round.
Everything that touches a backend runs in the loop thread: open, read, write, close. Never raises out of the loop.
Tk-free, Python >= 3.8.
"""
import select
import socket
import threading
import time

from cfg.logger_config import logger
from core.pipe.buffers import ByteQueue, DEFAULT_LIMIT

SELECT_TIMEOUT_S = 0.2
WRITE_CHUNK = 16 * 1024
THREAD_NAME = 'PoPT-PipeLoop'


class Channel:
    def __init__(self, backend, limit=DEFAULT_LIMIT, name=''):
        self.backend = backend
        self.name = str(name)
        self.to_backend = ByteQueue(limit)
        self.to_ax25 = ByteQueue(limit)
        self.opened = False
        self.closed = False

    def status(self) -> dict:
        b = self.backend
        return {'state': b.state, 'last_error': b.last_error, 'since': b.since,
                'rx_bytes': self.to_backend.total_out, 'tx_bytes': self.to_ax25.total_in,
                'dropped': self.to_backend.dropped + self.to_ax25.dropped,
                'client': bool(getattr(b, 'client_connected', False))}


class PipeLoop:
    def __init__(self, clock=time.time, start_thread=True):
        """ start_thread False: no own thread, the caller drives run_once() (tests); never both """
        self._clock = clock
        self._start_thread = bool(start_thread)
        self._lock = threading.Lock()
        self._channels = []
        self._closing = []
        self._thread = None
        self._stop = threading.Event()
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)
        self.rounds = 0

    # ------------------------------------------------------------------ any thread
    def add(self, backend, limit=DEFAULT_LIMIT, name='') -> Channel:
        ch = Channel(backend, limit, name)
        with self._lock:
            self._channels.append(ch)
        self._ensure_thread()
        self.wake()
        return ch

    def remove(self, ch: Channel, wait_s=2.0) -> bool:
        """ the loop closes the backend; waits up to wait_s for that (False = not yet closed) """
        with self._lock:
            if ch in self._channels:
                self._channels.remove(ch)
                self._closing.append(ch)
        self.wake()
        if self._thread is None or threading.current_thread() is self._thread:
            self._close_pending()
            return ch.closed
        end = time.monotonic() + wait_s
        while not ch.closed and time.monotonic() < end:
            time.sleep(0.01)
        return ch.closed

    def put(self, ch: Channel, data: bytes, partial=True) -> int:
        """ AX.25 side -> backend; never blocks """
        n = ch.to_backend.put(data, partial=partial)
        if n:
            self.wake()
        return n

    def wake(self):
        try:
            self._wake_w.send(b'\0')
        except OSError:
            pass                    # buffer full (already woken) or closed at stop: nothing to do

    def stop(self, timeout=2.0):
        """ closes every channel in the loop thread, then ends the thread """
        with self._lock:
            self._closing.extend(self._channels)
            self._channels = []
        self._stop.set()
        self.wake()
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
        self._close_pending()
        for s in (self._wake_r, self._wake_w):
            try:
                s.close()
            except OSError:
                pass                # already closed

    def channels(self) -> list:
        with self._lock:
            return list(self._channels)

    def _ensure_thread(self):
        if not self._start_thread:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
            self._thread.start()

    # ------------------------------------------------------------------ loop thread
    def _run(self):
        while not self._stop.is_set():
            try:
                self.run_once(SELECT_TIMEOUT_S)
            except Exception as ex:     # the loop must never die: log and go on
                logger.error(f"PipeLoop: round failed: {ex!r}", exc_info=True)
                time.sleep(SELECT_TIMEOUT_S)
        self._close_pending()

    def run_once(self, timeout=0.0):
        """ one round (the thread calls it; tests call it directly without a thread) """
        self.rounds += 1
        self._close_pending()
        chans = self.channels()
        now = self._clock()
        rmap, wmap = {self._wake_r.fileno(): None}, {}
        for ch in chans:
            b = ch.backend
            if not ch.opened:
                ch.opened = True
                self._call(ch, b.open)
            self._call(ch, b.tick, now)
            fd = self._fileno(ch, b.fileno)
            if fd is None or self._call(ch, getattr(b, 'pending', lambda: False)):
                self._read(ch)                          # timer backend, or data waits in the backend
            if fd is not None and (ch.to_ax25.room() > 0 or not getattr(b, 'client_connected', True)):
                rmap[fd] = ch                           # back-pressure: no read while to_ax25 is full
            wfd = self._fileno(ch, getattr(b, 'write_fileno', lambda: None))
            if wfd is not None and (len(ch.to_backend) or getattr(b, 'wants_write', False)):
                wmap[wfd] = ch
            elif wfd is None and len(ch.to_backend):
                self._write(ch)
        try:
            readable, writable, _x = select.select(list(rmap), list(wmap), [], timeout)
        except (OSError, ValueError):
            return                                      # a socket closed meanwhile: next round builds anew
        for fd in readable:
            ch = rmap.get(fd)
            if ch is None:
                self._drain_wake()
            else:
                self._read(ch)
        for fd in writable:
            ch = wmap.get(fd)
            if ch is not None:
                self._call(ch, getattr(ch.backend, 'on_writable', lambda: None))
                self._write(ch)

    def _read(self, ch):
        room = ch.to_ax25.room()
        data = self._call(ch, ch.backend.read, room) or b''
        if data:
            ch.to_ax25.put(data, partial=True)

    def _write(self, ch):
        data = ch.to_backend.get(WRITE_CHUNK)
        if not data:
            return
        n = self._call(ch, ch.backend.write, data)
        n = n if isinstance(n, int) else 0
        if n < len(data):
            ch.to_backend.unget(data[n:])

    @staticmethod
    def _fileno(ch, fnc):
        try:
            fd = fnc()
            return fd if isinstance(fd, int) and fd >= 0 else None
        except Exception:           # socket closed meanwhile: no fd this round
            return None

    @staticmethod
    def _call(ch, fnc, *args):
        try:
            return fnc(*args)
        except Exception as ex:     # a broken backend sets its own state; nothing leaves the loop
            ch.backend.state = 'error'
            ch.backend.last_error = repr(ex)[:200]
            logger.error(f"PipeLoop: {ch.name or ch.backend.kind}: {getattr(fnc, '__name__', '?')} failed: {ex!r}")
            return None

    def _drain_wake(self):
        try:
            while self._wake_r.recv(4096):
                pass
        except OSError:
            pass                    # empty (BlockingIOError) or closed: done

    def _close_pending(self):
        with self._lock:
            todo, self._closing = self._closing, []
        for ch in todo:
            try:
                ch.backend.close()
            except Exception as ex:     # close never raises by contract; if it does, the channel is still gone
                logger.warning(f"PipeLoop: closing {ch.name or ch.backend.kind} failed: {ex!r}")
            ch.closed = True
