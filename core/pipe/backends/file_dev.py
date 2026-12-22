"""
File backend of the pipe tool (P3b S2; fixes M3 and the rest of M2/S4 for the new tool).

Sending (file -> AX.25): every poll_s seconds the TX file is taken over atomically with os.replace() into a work
file '<tx>.popt-tx' (M3: no read-then-empty race with the writing program). The work file is read in pieces only as
far as the caller has room (back-pressure, P3b §4) and removed when it is used up. A new TX file is taken only after
that. A work file left from a crash or a stop is sent first at the next start, from its beginning: nothing is lost,
but a part that went out before may go out again.
For the other program: write the TX file and close it (or write a temp file and rename it into place).

Receiving (AX.25 -> file): appended to the RX file. It is created when missing, but only in an existing folder; no
folders are made here (the path rule data/pipe/<id>/ comes with P5). The RX file grows at most to rx_max_bytes
(SECURITY>CORE-3 SOLL-1: over AXIP/KISS-TCP a station could fill the disk of DB and logs): what does not fit is not
taken, the state is 'error' (a connected pipe then ends its link, a UI pipe counts what it drops). The other program
empties or moves the file, then writing goes on.

Errors (OSError) set state 'error' with last_error and the backend tries again at the next poll / write; it never
switches itself off and never raises to the caller. Tk-free, Python >= 3.8.
"""
import os
import time

from core.pipe.backends.base import Backend

WORK_SUFFIX = '.popt-tx'
DEFAULT_POLL_S = 10.0
DEFAULT_RX_MAX = 10 * 1024 * 1024
READ_CHUNK_MAX = 64 * 1024


class FileBackend(Backend):
    kind = 'file'

    def __init__(self, tx_path='', rx_path='', poll_s=DEFAULT_POLL_S, clock=time.time, rx_max_bytes=DEFAULT_RX_MAX):
        super().__init__(clock=clock)
        self.tx_path = str(tx_path or '')
        self.rx_path = str(rx_path or '')
        try:
            self.rx_max_bytes = max(1, int(rx_max_bytes))
        except (TypeError, ValueError):
            self.rx_max_bytes = DEFAULT_RX_MAX
        try:
            self.poll_s = max(0.5, float(poll_s))
        except (TypeError, ValueError):
            self.poll_s = DEFAULT_POLL_S
        self._next_poll = 0.0
        self._work_pos = 0
        self._have_work = False

    @property
    def work_path(self) -> str:
        return self.tx_path + WORK_SUFFIX if self.tx_path else ''

    def open(self):
        if not (self.tx_path or self.rx_path):
            self._set_state('error', 'no TX or RX file configured')
            return
        self._have_work = bool(self.tx_path) and os.path.isfile(self.work_path)    # left from a crash: send first
        self._work_pos = 0
        self._next_poll = 0.0
        self._set_state('up')

    # ------------------------------------------------------------------ file -> AX.25
    def tick(self, now=None):
        if self.state == 'off' or not self.tx_path:
            return
        now = self._clock() if now is None else now
        if now < self._next_poll:
            return
        self._next_poll = now + self.poll_s
        if self._have_work or not os.path.isfile(self.tx_path):
            return
        try:
            os.replace(self.tx_path, self.work_path)
        except OSError as ex:
            self._set_state('error', f'TX file not taken: {ex!r}')
            return
        self._have_work, self._work_pos = True, 0
        self._set_state('up')

    def read(self, room: int) -> bytes:
        if not self._have_work or room <= 0:
            return b''
        try:
            with open(self.work_path, 'rb') as f:
                f.seek(self._work_pos)
                data = f.read(min(int(room), READ_CHUNK_MAX))
            if data:
                self._work_pos += len(data)
                return data
            os.remove(self.work_path)           # used up
            self._have_work, self._work_pos = False, 0
            self._set_state('up')
            return b''
        except FileNotFoundError:
            self._have_work, self._work_pos = False, 0    # removed by someone else: nothing more to send
            return b''
        except OSError as ex:
            self._set_state('error', f'TX work file not readable: {ex!r}')
            return b''

    def pending(self) -> bool:
        """ a work file is being sent (the loop asks again soon instead of waiting for the next poll) """
        return self._have_work

    # ------------------------------------------------------------------ AX.25 -> file
    def write(self, data: bytes) -> int:
        if not data:
            return 0
        if not self.rx_path:
            return len(data)                    # no RX file configured: received data is not kept (like before)
        folder = os.path.dirname(os.path.abspath(self.rx_path))
        if os.path.isdir(self.rx_path) or not os.path.isdir(folder):
            self._set_state('error', 'RX file: folder missing or the path is a folder')
            return 0
        try:
            size = os.path.getsize(self.rx_path) if os.path.exists(self.rx_path) else 0
            take = max(0, min(len(data), self.rx_max_bytes - size))
            if take:
                with open(self.rx_path, 'ab') as f:
                    f.write(data[:take])
        except OSError as ex:
            self._set_state('error', f'RX file not written: {ex!r}')
            return 0
        if take < len(data):
            self._set_state('error', f'RX file full ({self.rx_max_bytes // 1024} KiB)')
            return take
        self._set_state('up')
        return take

    def close(self):
        """ the work file stays: what was not sent yet goes out at the next start """
        self._set_state('off')
