"""
File backend of the pipe tool (P3b S2; fixes M3 and the rest of M2/S4 for the new tool).

Sending (file -> AX.25): every poll_s seconds the TX file is taken over atomically with os.replace() into a work
file '<tx>.popt-tx' (M3: no read-then-empty race with the writing program). The work file is read in pieces only as
far as the caller has room (back-pressure, P3b §4) and removed when it is used up. A new TX file is taken only after
that. A work file left from a crash or a stop is sent first at the next start, from its beginning: nothing is lost,
but a part that went out before may go out again.
For the other program: write the TX file and close it (or write a temp file and rename it into place).

Receiving (AX.25 -> file): appended to the RX file. It is created when missing (0600), but only in an existing
folder; only the pipe folder data/pipe/<id>/ (0700) and folders below it are made here. The RX file grows at most to rx_max_bytes
(SECURITY>CORE-3 SOLL-1: over AXIP/KISS-TCP a station could fill the disk of DB and logs): what does not fit is not
taken, the state is 'error' (a connected pipe then ends its link, a UI pipe counts what it drops). The other program
empties or moves the file, then writing goes on.

Path rule (S9, core/pipe/paths.py): with a pipe_id the TX/RX names lie in data/pipe/<id>/; old paths outside data/
still work with one WARNING per pipe and start; anything else under data/ is refused (state 'error', no file touched).
Files are opened with O_NOFOLLOW where the system has it. Without pipe_id (tests, old callers) the paths are taken
as given.

Errors (OSError) set state 'error' with last_error and the backend tries again at the next poll / write; it never
switches itself off and never raises to the caller. Tk-free, Python >= 3.8.
"""
import os
import time

from cfg.constant import CFG_data_path
from cfg.logger_config import logger
from core.pipe.backends.base import Backend
from core.pipe.paths import O_NOFOLLOW, PipePathError, pipe_dir, resolve
from fnc.path_fnc import inside

WORK_SUFFIX = '.popt-tx'
DEFAULT_POLL_S = 10.0
DEFAULT_RX_MAX = 10 * 1024 * 1024
READ_CHUNK_MAX = 64 * 1024
_O_BINARY = getattr(os, 'O_BINARY', 0)
_OLD_WARNED = set()         # (pipe id, 'TX'|'RX'): the old-path WARNING once per pipe and start


class FileBackend(Backend):
    kind = 'file'

    def __init__(self, tx_path='', rx_path='', poll_s=DEFAULT_POLL_S, clock=time.time, rx_max_bytes=DEFAULT_RX_MAX,
                 pipe_id=None, data_path=CFG_data_path):
        super().__init__(clock=clock)
        self.cfg_tx, self.cfg_rx = str(tx_path or ''), str(rx_path or '')
        self.tx_path = self.cfg_tx
        self.rx_path = self.cfg_rx
        self.pipe_id = pipe_id
        self._data_path = data_path
        self._base = ''             # data/pipe/<id>/ when the rule applies
        self._ruled = set()         # resolved paths that lie in the pipe folder (checked again at each use)
        self._old = set()           # old paths outside data/ (checked again: never into data/)
        self._refused = False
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
        if not (self.cfg_tx or self.cfg_rx):
            self._set_state('error', 'no TX or RX file configured')
            return
        if self.pipe_id is not None and not self._apply_rule():
            return
        self._have_work = bool(self.tx_path) and os.path.isfile(self.work_path)    # left from a crash: send first
        self._work_pos = 0
        self._next_poll = 0.0
        self._set_state('up')

    def _apply_rule(self) -> bool:
        """ S9: resolve TX/RX by the path rule; False (state 'error', no file used) when it refuses one """
        self._refused, self._ruled, self._old = False, set(), set()
        try:
            self._base = pipe_dir(self.pipe_id, self._data_path)
            paths = {}
            for which, cfg_path in (('TX', self.cfg_tx), ('RX', self.cfg_rx)):
                try:
                    paths[which] = resolve(cfg_path, self.pipe_id, self._data_path)
                except PipePathError as ex:
                    raise PipePathError(f'{which} file: {ex}') from None
        except PipePathError as ex:
            self.tx_path = self.rx_path = ''
            self._refused = True
            self._set_state('error', f'{ex} (refused, files belong in data/pipe/<id>/)')
            logger.error(f"Pipe {self.pipe_id}: {ex} - refused, the pipe files belong in data/pipe/{self.pipe_id}/")
            return False
        (self.tx_path, tx_old), (self.rx_path, rx_old) = paths['TX'], paths['RX']
        for which, (path, old) in paths.items():
            if not path:
                continue
            if old:
                self._old.add(path)
                if (self.pipe_id, which) not in _OLD_WARNED:
                    _OLD_WARNED.add((self.pipe_id, which))
                    logger.warning(f"Pipe {self.pipe_id}: {which} file outside data/pipe/{self.pipe_id}/ (old "
                                   f"setting), still used - please move it there and give only the file name")
                continue
            self._ruled.add(path)
            try:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            except OSError as ex:
                self._set_state('error', f'{which} folder not made: {ex!r}')
        return True

    def _still_inside(self, path) -> bool:
        """ a ruled path again at use: a folder swapped for a symlink meanwhile leads out """
        if path in self._ruled and not inside(self._base, path):
            self._set_state('error', 'file left the pipe folder (symlink?) - refused')
            return False
        if path in self._old and inside(self._data_path, path):
            self._set_state('error', 'old path now leads into data/ (symlink?) - refused')
            return False
        return True

    # ------------------------------------------------------------------ file -> AX.25
    def tick(self, now=None):
        if self.state == 'off' or not self.tx_path:
            return
        now = self._clock() if now is None else now
        if now < self._next_poll:
            return
        self._next_poll = now + self.poll_s
        if self._have_work or not os.path.isfile(self.tx_path) or not self._still_inside(self.tx_path):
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
            fd = os.open(self.work_path, os.O_RDONLY | O_NOFOLLOW | _O_BINARY)     # a TX symlink is not followed
            with os.fdopen(fd, 'rb') as f:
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
        if self._refused:
            return 0                            # refused path: not taken (state 'error' tells)
        if not self.rx_path:
            return len(data)                    # no RX file configured: received data is not kept (like before)
        if not self._still_inside(self.rx_path):
            return 0
        folder = os.path.dirname(os.path.abspath(self.rx_path))
        if os.path.isdir(self.rx_path) or not os.path.isdir(folder):
            self._set_state('error', 'RX file: folder missing or the path is a folder')
            return 0
        try:
            size = os.path.getsize(self.rx_path) if os.path.exists(self.rx_path) else 0
            take = max(0, min(len(data), self.rx_max_bytes - size))
            if take:
                fd = os.open(self.rx_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | O_NOFOLLOW | _O_BINARY, 0o600)
                with os.fdopen(fd, 'ab') as f:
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
