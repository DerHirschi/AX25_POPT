"""
One PoPT per data directory (Headless S0, review R17 S2).

PoPT holds an OS lock on data/popt.lock while it runs (POSIX: fcntl.flock, Windows:
msvcrt.locking). The console tools (--import-cfg, --set-password, --add-port ...)
refuse to work while another process holds it: a running PoPT would write its own
configuration/UserDB back and the change would be lost without a word.

The OS drops the lock when the process ends (also after a crash or kill -9), so
there is no stale lock to clean up. The file holds the PID for the message only.
The descriptor is not inherited (PEP 446): a restart via os.execl() starts without it.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import os

from cfg.constant import CFG_data_path

LOCK_FILE = 'popt.lock'
_WIN_LOCK_OFFSET = 1024        # Windows locks a byte range: lock one byte behind the PID text


class InstanceLock:
    def __init__(self, path=None):
        self.path = path or (CFG_data_path + LOCK_FILE)
        self._fd  = None

    @property
    def held(self):
        return self._fd is not None

    def acquire(self) -> bool:
        """
        Non-blocking. False only if another process holds the lock. If the lock file
        can't be opened (read-only data directory), True without a lock: the tools then
        fail on their own write check with a clear message, not with "PoPT is running".
        """
        if self._fd is not None:
            return True
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError:
            return True
        if not _lock(fd):
            os.close(fd)
            return False
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, f'{os.getpid()}\n'.encode('ascii').ljust(16))
        except OSError:
            pass
        self._fd = fd
        return True

    def release(self):
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        _unlock(fd)
        os.close(fd)

    def holder_pid(self) -> str:
        """ PID text written by the holder, '' if unknown """
        try:
            with open(self.path, 'r', encoding='ascii', errors='replace') as f:
                return f.read(16).strip()
        except OSError:
            return ''


if os.name == 'nt':     # pragma: no cover - Windows only
    import msvcrt

    def _lock(fd) -> bool:
        try:
            os.lseek(fd, _WIN_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd):
        try:
            os.lseek(fd, _WIN_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _lock(fd) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
