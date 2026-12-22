"""
Serial backend of the pipe tool (P3b S5). pyserial is optional (PRIO 26 F5): without it the backend has state
'error' and PoPT runs on.

- pyserial is not selectable under Windows: an own reader thread per device reads into a bounded ByteQueue; when
  that is full it waits (back-pressure to the device). The PipeLoop takes the data with read(room).
- write() (review CLEANUP>CORE-8 MUSS-1): pyserial's write raises SerialTimeoutException even when bytes already
  went out, so a retry would send them twice. Where the device has a file descriptor (posix), the backend writes
  itself with os.write on the non-blocking fd (pyserial opens it with O_NONBLOCK) and returns the exact count; the
  loop watches the fd for writing. Without a fd (Windows) a timeout counts as SENT: loss rather than duplication,
  counted in tx_timeouts and logged throttled.
- On open: flush_rx_at_init drops waiting INPUT (reset_input_buffer; the old pipe called flush(), which only waits
  for output, DOKU>CORE-2), send_at_init goes to the device, c_text goes to AX.25 (the old pipe never sent it).
- A device that fails or goes away is opened again with backoff (state 'waiting'), when reconnect is on.
Tk-free, Python >= 3.8.
"""
import logging
import os
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.pipe.backends.base import Backend, Backoff
from core.pipe.buffers import ByteQueue

READ_MAX = 4096
READ_TIMEOUT_S = 0.2
WRITE_TIMEOUT_S = 0.1
JOIN_S = 2.0


def _serial_module():
    import serial
    return serial


class SerialBackend(Backend):
    kind = 'serial'

    def __init__(self, device='', baud=9600, send_at_init=b'', c_text=b'', flush_rx_at_init=False, reconnect=True,
                 limit=64 * 1024, clock=time.time, serial_module=None):
        super().__init__(clock=clock)
        self.device = str(device or '')
        try:
            self.baud = int(baud)
        except (TypeError, ValueError):
            self.baud = 0
        self.send_at_init, self.c_text = bytes(send_at_init or b''), bytes(c_text or b'')
        self.flush_rx_at_init, self.reconnect = bool(flush_rx_at_init), bool(reconnect)
        self._mod = serial_module
        self._dev = None
        self._rx = ByteQueue(limit)
        self._reader = None
        self._stop = None               # threading.Event of the running reader (one per reader, SOLL-2)
        self._fd = None                 # posix: own non-blocking write on this fd (MUSS-1)
        self._out = bytearray()         # send_at_init not yet written (NIT-3)
        self._lost = ''
        self.tx_timeouts = 0
        self._backoff = Backoff()
        self.opens = 0

    @property
    def client_connected(self) -> bool:
        return self._dev is not None

    def pending(self) -> bool:
        return len(self._rx) > 0

    def write_fileno(self):
        return self._fd if self._dev is not None else None

    @property
    def wants_write(self) -> bool:
        return bool(self._out) and self._dev is not None

    def on_writable(self):
        if self._out and self._dev is not None:
            n = self._write_dev(bytes(self._out))
            del self._out[:n]

    # ------------------------------------------------------------------ life cycle
    def open(self):
        if not self.device or self.baud <= 0:
            self._set_state('error', 'no serial device or baud rate')
            return
        self._set_state('starting')
        self._open_dev()

    def _open_dev(self):
        try:
            mod = self._mod if self._mod is not None else _serial_module()
        except ImportError:
            self._set_state('error', 'pyserial not installed, serial backend not available (pip install pyserial)')
            return
        try:
            dev = mod.Serial(self.device, self.baud, timeout=READ_TIMEOUT_S, write_timeout=WRITE_TIMEOUT_S)
            if self.flush_rx_at_init:
                dev.reset_input_buffer()
        except Exception as ex:     # SerialException, OSError, ValueError (bad baud): retry later
            self._fail(f'device not opened: {ex!r}')
            return
        self._dev, self._lost = dev, ''
        self._fd = self._dev_fd(dev)
        self._stop = threading.Event()
        self._reader = threading.Thread(target=self._read_loop, args=(dev, self._stop), name='PoPT-PipeSerial',
                                        daemon=True)
        self._reader.start()
        self._backoff.reset()
        self.opens += 1
        self._set_state('up')
        logger.info("Pipe serial: device open")
        self._out = bytearray(self.send_at_init)         # goes out before any air data (write, on_writable)
        if self.c_text:
            self._rx.put(self.c_text)
            self._wake()

    @staticmethod
    def _dev_fd(dev):
        """ the non-blocking fd of a posix pyserial device, else None (Windows, fakes without fd) """
        if os.name != 'posix':
            return None
        try:
            fd = dev.fileno()
        except Exception:           # no fd (Windows, other port types): pyserial write path
            return None
        if not isinstance(fd, int) or fd < 0:
            return None
        try:
            os.set_blocking(fd, False)
        except OSError:
            return None             # a fd we cannot switch: pyserial write path
        return fd

    def _fail(self, error):
        if self.reconnect:
            wait = self._backoff.fail(self._clock())
            self._set_state('waiting', f'{error}, next try in {wait} s')
        else:
            self._set_state('error', error)
        logger.info(f"Pipe serial: {error}")

    def tick(self, now=None):
        now = self._clock() if now is None else now
        if self._lost and self._dev is not None:
            error = self._lost
            self._close_dev()
            self._fail(error)
        if self._dev is None and self.state == 'waiting' and now >= self._backoff.due:
            self._open_dev()

    def close(self):
        self._close_dev()
        self._set_state('off')

    def _close_dev(self):
        dev, self._dev, self._fd = self._dev, None, None
        self._out = bytearray()
        if self._stop is not None:
            self._stop.set()
        if dev is not None:
            try:
                dev.close()                 # also ends a read() that waits
            except Exception as ex:     # device gone: nothing more to close
                logger.debug(f"Pipe serial: close: {ex!r}")
        th, self._reader = self._reader, None
        if th is not None and th is not threading.current_thread():
            th.join(JOIN_S)

    # ------------------------------------------------------------------ reader thread
    def _read_loop(self, dev, stop):
        """ one reader per open device, with its own stop event: an old reader never touches a reopened device """
        while not stop.is_set():
            room = self._rx.room()
            if room <= 0:
                time.sleep(0.05)            # AX.25 side is slow: back-pressure, the device keeps its data
                continue
            try:
                data = dev.read(min(READ_MAX, room))
            except Exception as ex:     # device lost (unplugged): the loop reopens it with backoff
                if not stop.is_set() and dev is self._dev:
                    self._lost = f'device lost: {ex!r}'
                return
            if data:
                self._rx.put(data)
                self._wake()

    # ------------------------------------------------------------------ data
    def read(self, room: int) -> bytes:
        if room <= 0:
            return b''
        return self._rx.get(room)

    def write(self, data: bytes) -> int:
        dev = self._dev
        if dev is None:
            return 0 if self.state in ('starting', 'waiting') else len(data)   # keep while reopening
        if self._out:
            self.on_writable()
            if self._out:
                return 0                    # greeting first
        return self._write_dev(data)

    def _write_dev(self, data: bytes) -> int:
        """ exact number of bytes the device took; never a retry of bytes already sent """
        if self._fd is not None:
            try:
                return os.write(self._fd, data)
            except (BlockingIOError, InterruptedError):
                return 0
            except OSError as ex:
                self._lost = f'write failed: {ex!r}'
                return 0
        try:
            n = self._dev.write(data)
        except Exception as ex:     # see the module doc: a timeout counts as sent, other errors = device lost
            if type(ex).__name__ == 'SerialTimeoutException':
                self.tx_timeouts += 1
                log_throttled(logger, logging.WARNING, ('pipe_serial_tx_timeout', self.device),
                              "Pipe serial: write timeout, data may be lost (device slow or flow control)")
                return len(data)
            self._lost = f'write failed: {ex!r}'
            return 0
        return len(data) if n is None else int(n)
