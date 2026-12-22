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
import logging
import select
import socket
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.pipe.buffers import ByteQueue, DEFAULT_LIMIT
from core.pipe import lines

SELECT_TIMEOUT_S = 0.2
WRITE_CHUNK = 16 * 1024
THREAD_NAME = 'PoPT-PipeLoop'
READ_ERROR_PAUSE_S = 1.0        # a read that raised: the channel is not read again for this long (no busy loop)


class Channel:
    def __init__(self, backend, limit=DEFAULT_LIMIT, name='', line_mode='raw'):
        self.backend = backend
        self.name = str(name)
        self.to_backend = ByteQueue(limit)
        self.to_ax25 = ByteQueue(limit)
        # line mode 'text' (S8): CR <-> LF at the AX.25 edge; None = bytes pass unchanged
        text = line_mode == 'text'
        self.conv_to_backend = lines.to_backend() if text else None
        self.conv_to_ax25 = lines.to_ax25() if text else None
        self.opened = False
        self.closed = False
        self.read_pause_until = 0.0     # time.monotonic(); set after a read that raised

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
        self._stopped = False
        self._failed_kinds = set()      # exception types of failed rounds already logged with traceback
        self.rounds = 0

    # ------------------------------------------------------------------ any thread
    def add(self, backend, limit=DEFAULT_LIMIT, name='', line_mode='raw') -> Channel:
        """ RuntimeError after stop(): the wake socket is closed, a new loop is needed """
        return self.add_channel(Channel(backend, limit, name, line_mode))

    def add_channel(self, ch: Channel) -> Channel:
        """ a channel built before (its queues may hold data already); from now on the loop opens its backend.
            A connected pipe is built at once but added only when its link is accepted (SECURITY>CORE-3 MUSS-1). """
        backend = ch.backend
        if hasattr(backend, 'set_wake'):
            backend.set_wake(self.wake)         # reader threads (serial) wake the loop when data came
        with self._lock:
            if self._stopped:
                raise RuntimeError('PipeLoop is stopped')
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
        """ AX.25 side -> backend; never blocks; returns how many bytes of data were taken """
        conv = ch.conv_to_backend
        if conv is None:
            n = ch.to_backend.put(data, partial=partial)
        else:
            # one producer per channel (the port thread), the loop only takes: room does not shrink meanwhile.
            # Converted text is never longer than the raw bytes, so the taken part always fits.
            room = ch.to_backend.room()
            n = min(room, len(data)) if partial else (len(data) if len(data) <= room else 0)
            if n:
                ch.to_backend.put(conv.convert(bytes(data[:n])), partial=False)
            ch.to_backend.count_dropped(len(data) - n)      # same count as a raw put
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
            self._stopped = True
            self._closing.extend(self._channels)
            self._channels = []
        self._stop.set()
        self.wake()
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
            if th.is_alive():
                # backends are closed only in the loop thread; it closes them when its round ends
                logger.warning(f"PipeLoop: thread did not end within {timeout} s, it closes the backends itself")
                return
        self._close_pending()
        self._close_wake()

    def _close_wake(self):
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
            if self._stopped or (self._thread is not None and self._thread.is_alive()):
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
                # a lasting error repeats every round: one line per minute and type, the traceback once (SECURITY>CORE-3)
                kind = type(ex).__name__
                first = kind not in self._failed_kinds
                self._failed_kinds.add(kind)
                log_throttled(logger, logging.ERROR, ('pipe_loop_round', kind), f"PipeLoop: round failed: {ex!r}",
                              exc_info=first)
                time.sleep(SELECT_TIMEOUT_S)
        self._close_pending()
        if self._stopped:
            self._close_wake()      # stop() returned early (thread hung): the loop closes its wake sockets itself

    def run_once(self, timeout=0.0):
        """ one round (the thread calls it; tests call it directly without a thread) """
        self.rounds += 1
        self._close_pending()
        chans = self.channels()
        now = self._clock()
        rmap, wmap = {self._wake_r.fileno(): None}, {}
        mono = time.monotonic()
        for ch in chans:
            b = ch.backend
            if not ch.opened:
                ch.opened = True
                self._call(ch, b.open)
            self._call(ch, b.tick, now)
            fd = self._fileno(ch, b.fileno)
            readable_ok = mono >= ch.read_pause_until
            if readable_ok and (fd is None or self._call(ch, getattr(b, 'pending', lambda: False))):
                self._read(ch)                          # timer backend, or data waits in the backend
            if readable_ok and fd is not None and (ch.to_ax25.room() > 0
                                                   or not getattr(b, 'client_connected', True)):
                rmap[fd] = ch                           # back-pressure: no read while to_ax25 is full
            wfd = self._fileno(ch, getattr(b, 'write_fileno', lambda: None))
            if wfd is not None:
                if len(ch.to_backend) or getattr(b, 'wants_write', False):
                    wmap[wfd] = ch
            else:
                if getattr(b, 'wants_write', False):
                    self._call(ch, getattr(b, 'on_writable', lambda: None))
                if len(ch.to_backend):
                    self._write(ch)
        try:
            readable, writable, _x = select.select(list(rmap), list(wmap), [], timeout)
        except (OSError, ValueError):
            # a socket closed meanwhile: next round builds anew; pause so a lasting error is no busy loop
            if timeout:
                time.sleep(timeout)
            return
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
        data = self._call(ch, ch.backend.read, room, failed=ch) or b''
        if data and ch.conv_to_ax25 is not None:
            data = ch.conv_to_ax25.convert(data)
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
    def _call(ch, fnc, *args, failed=None):
        """ failed: channel whose reading pauses READ_ERROR_PAUSE_S after an error (else select returns at once) """
        try:
            return fnc(*args)
        except Exception as ex:     # a broken backend sets its own state; nothing leaves the loop
            ch.backend.state = 'error'
            ch.backend.last_error = repr(ex)[:200]
            name = getattr(fnc, '__name__', '?')
            log_throttled(logger, logging.ERROR, ('pipe_loop', ch.name, name, type(ex).__name__),
                          f"PipeLoop: {ch.name or ch.backend.kind}: {name} failed: {ex!r}")
            if failed is not None:
                failed.read_pause_until = time.monotonic() + READ_ERROR_PAUSE_S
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
