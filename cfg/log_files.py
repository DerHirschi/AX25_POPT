"""
Log files only for the owner (B-0481): logs hold calls, hosts and session data.

    secure_log_dir(path)          start: the folder 0700, every regular file in it (and one sub folder level) 0600
    open_private(path, mode)      open a log/report file owner-only (0600 whatever the umask, no symlink)
    PrivateFileHandler            logging.FileHandler that opens owner-only
    handler_at_start(cls, path)   a handler built at start: a file that cannot be opened is named once, not fatal
    PrivateRotatingFileHandler    logging.handlers.RotatingFileHandler that opens owner-only, also after a rollover;
                                  a rollover that fails (Windows: a file another program holds open cannot be
                                  renamed) keeps writing into the current file and tries again ROTATE_RETRY_S later

Symlinks are never followed: a link in the log folder is left as it is, a log file that is a link is not opened
(O_NOFOLLOW) - nobody can make PoPT write a log or change modes somewhere else through a link. Only POSIX knows
these modes; on Windows the functions open normally and change nothing (the profile folder's ACLs apply).
Core module: no GUI, no PoPT imports, Python >= 3.8.
"""
import logging
import logging.handlers
import os
import stat
import sys
import time

LOG_DIR_MODE = 0o700
LOG_FILE_MODE = 0o600
_POSIX = os.name == 'posix'
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_NONBLOCK = getattr(os, 'O_NONBLOCK', 0)
ROTATE_RETRY_S = 60.0               # a failed rollover is tried again after this time
WRITE_ERROR_NOTE_S = 60.0          # a log file that cannot be written (disk full): one stderr line at most this often
ROTATE_NOTE_S = 15 * 60.0           # while it keeps failing: one note line in the file at most this often


def _tighten_fd(fd: int) -> bool:
    """ fchmod an open regular file to 0600 if group/other have any right; True if changed """
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) == LOG_FILE_MODE:
        return False
    os.fchmod(fd, LOG_FILE_MODE)
    return True


def secure_file(path: str) -> bool:
    """ one existing file to 0600 without following a link; True if changed. A link, a FIFO or a missing
    file is left alone (opened O_NONBLOCK: a FIFO can not block the start) """
    if not _POSIX:
        return False
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            return False
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW | _NONBLOCK)
    except OSError:                 # gone meanwhile, a link raced in (ELOOP), no right: nothing to tighten
        return False
    try:
        return _tighten_fd(fd)
    except OSError:                 # e.g. a foreign file in the folder: not ours to change
        return False
    finally:
        os.close(fd)


def _secure_dir_itself(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) == LOG_DIR_MODE:
        return False                # a link (the admin chose another place) or already right
    try:
        os.chmod(path, LOG_DIR_MODE)
        return True
    except OSError:                 # not the owner: leave it
        return False


def secure_log_dir(path: str) -> int:
    """ start: create the log folder 0700 if missing, else set it to 0700; every regular file in it and in its
    direct sub folders to 0600. Links are skipped (also a linked log folder itself: its target stays as the
    admin set it, the files in it are still tightened). Returns the number of changes; never raises """
    if not _POSIX or not path:
        return 0
    changed = 0
    try:
        if not os.path.lexists(path):
            os.makedirs(path, mode=LOG_DIR_MODE)
            os.chmod(path, LOG_DIR_MODE)        # makedirs is masked by the umask; 0700 only gets narrower anyway
            return 1
        changed += _secure_dir_itself(path)
        for entry in os.scandir(path):
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                changed += _secure_dir_itself(entry.path)
                for sub in os.scandir(entry.path):
                    if not sub.is_symlink() and sub.is_file(follow_symlinks=False):
                        changed += secure_file(sub.path)
            elif entry.is_file(follow_symlinks=False):
                changed += secure_file(entry.path)
    except OSError:                 # folder unreadable: the handlers still open their files owner-only
        pass
    return changed


def open_private(path: str, mode: str = 'a', encoding=None, errors=None):
    """ open() for log and report files: created 0600, an existing file is set to 0600, a link is refused
    (OSError ELOOP). mode: 'a', 'ab', 'w', 'wb' """
    if not _POSIX:
        return open(path, mode, encoding=encoding, errors=errors)
    flags = os.O_WRONLY | os.O_CREAT | _NOFOLLOW
    flags |= os.O_APPEND if 'a' in mode else os.O_TRUNC
    try:
        fd = os.open(path, flags, LOG_FILE_MODE)
    except OSError:
        if os.path.islink(path):
            # the logger and the language setting may not exist yet (start): plain lines on stderr say why
            # PoPT stops and what to do, German and English (SECURITY>LOGS-3, KOORDINATION)
            print(f'PoPT: Die Logdatei {path} ist ein Symlink. PoPT schreibt Logs nicht über Links. '
                  f'Bitte den Link löschen und PoPT neu starten.\n'
                  f'PoPT: log file {path} is a symlink - remove it and start PoPT again '
                  f'(PoPT does not write logs through links).', file=sys.stderr)
        raise
    try:
        _tighten_fd(fd)
        if 'b' in mode:
            return os.fdopen(fd, mode)
        return os.fdopen(fd, mode, encoding=encoding, errors=errors)
    except BaseException:
        os.close(fd)
        raise


class _PrivateOpen:
    """ mixin for logging file handlers: the stream is opened by open_private (also after doRollover).
    A write that fails with OSError (disk full, drive gone) gives one short stderr line at most every
    WRITE_ERROR_NOTE_S with the reason and the lines lost since, not the stdlib traceback for every record (with a
    full disk that was 14 stderr lines per log line). Other errors (a bad format argument) keep the traceback. """
    _write_error_at = None      # monotonic time of the last stderr line
    _write_error_lost = 0       # records lost since that line

    def _open(self):
        return open_private(self.baseFilename, self.mode, encoding=self.encoding,
                            errors=getattr(self, 'errors', None))

    def handleError(self, record):
        ex = sys.exc_info()[1]
        if not isinstance(ex, OSError):
            return logging.Handler.handleError(self, record)
        self._write_error_lost += 1
        now = time.monotonic()
        if not logging.raiseExceptions or sys.stderr is None or (
                self._write_error_at is not None and now - self._write_error_at < WRITE_ERROR_NOTE_S):
            return None
        self._write_error_at = now
        lost, self._write_error_lost = self._write_error_lost, 0
        reason = ex.strerror or repr(ex)
        try:
            sys.stderr.write(f'PoPT: Logdatei {self.baseFilename} nicht schreibbar ({reason}), {lost} Zeile(n) '
                             f'verloren / log file not writable, {lost} line(s) lost\n')
        except Exception:       # stderr gone as well (pythonw, closed console): nothing more to do
            pass
        return None


class PrivateFileHandler(_PrivateOpen, logging.FileHandler):
    pass


_START_REPORTED = set()     # folders already named on stderr by handler_at_start


def handler_at_start(cls, filename: str, **kwargs):
    """ The log handlers built when PoPT starts (cfg/logger_config): a log file that cannot be opened (a folder
    of another owner, e.g. after a start with sudo; a read-only drive) no longer ends the start with a bare
    traceback. One plain stderr line names the file and the reason (German and English), PoPT runs on without it;
    later records go through handleError (one line a minute) and the file is opened as soon as it can be
    (CORE>LOGS-16, case E3). A log file that is a symlink still stops the start (SECURITY>LOGS-3). """
    try:
        return cls(filename, **kwargs)
    except OSError as ex:
        if os.path.islink(filename):
            raise
        folder = os.path.dirname(os.path.abspath(filename))
        if folder not in _START_REPORTED:            # once per folder: they all fail for the same reason
            _START_REPORTED.add(folder)
            reason = ex.strerror or repr(ex)
            try:
                print(f'PoPT: Logdateien im Ordner {folder} können nicht geöffnet werden ({reason}). PoPT läuft '
                      f'ohne sie weiter. Bitte Besitzer und Rechte des Ordners prüfen (z. B. nach einem Start mit '
                      f'sudo).\n'
                      f'PoPT: log files in {folder} cannot be opened ({reason}) - PoPT runs on without them; '
                      f'check the owner and rights of the folder (e.g. after a start with sudo).', file=sys.stderr)
            except Exception:   # no stderr (pythonw): nothing more to do
                pass
        kwargs['delay'] = True
        return cls(filename, **kwargs)


class PrivateRotatingFileHandler(_PrivateOpen, logging.handlers.RotatingFileHandler):
    """ On Windows an open file cannot be renamed: an editor, a virus scanner, a backup or a second PoPT holding a
    log makes every rollover fail. The stdlib handler then loses each later record (it closed the stream and tries
    the rollover again for every record) and prints a traceback for each. Here the file stays open, the records go
    on into it, the rollover is tried again after ROTATE_RETRY_S, and a note line in the file says why it grows. """
    _retry_at = 0.0             # monotonic time before which no rollover is tried (after a failed one)
    _failed = 0                 # failed rollovers in a row
    _noted_at = None            # monotonic time of the last note line

    def shouldRollover(self, record):
        if self._failed and time.monotonic() < self._retry_at:
            return False
        return logging.handlers.RotatingFileHandler.shouldRollover(self, record)

    def doRollover(self):
        if self.backupCount <= 0:
            self._start_anew()
            return
        try:
            logging.handlers.RotatingFileHandler.doRollover(self)
        except OSError as ex:   # Windows: file held open by another program; no rights; disk full on the rename
            self._failed += 1
            now = time.monotonic()
            self._retry_at = now + ROTATE_RETRY_S
            if self.stream is None:
                self.stream = self._open()      # may raise: then emit() reports it (handleError)
            if self._noted_at is None or now - self._noted_at >= ROTATE_NOTE_S:
                self._noted_at = now
                self._note(logging.WARNING, f'Log rotation failed ({self._failed}x): {ex.strerror or ex!r} - '
                                            f'writing on into this file, next try in {int(ROTATE_RETRY_S)} s')
            return
        if self._failed:
            failed, self._failed, self._noted_at = self._failed, 0, None
            self._note(logging.INFO, f'Log rotation works again (after {failed} failed tries)')

    def _start_anew(self):
        """ one file only (settings 'Number of files' = 1, backupCount 0): the stdlib reopened it for appending at
        every record and it grew without limit; here it starts empty again, with a note line """
        if self.stream:
            self.stream.close()
            self.stream = None
        self.stream = open_private(self.baseFilename, 'w', encoding=self.encoding,
                                   errors=getattr(self, 'errors', None))
        self._note(logging.INFO, f'Log file reached {self.maxBytes // 1024} kB and starts anew '
                                 f'(one file only, no older copy kept)')

    def _note(self, level: int, text: str):
        """ one line straight into the file (not a log record: no recursion into this handler, no PRP stream) """
        record = logging.LogRecord('PoPT.logfile', level, __file__, 0, text, None, None)
        try:
            self.stream.write(self.format(record) + self.terminator)
            self.flush()
        except (OSError, ValueError):   # the note is a help only; the next record reports a real write error
            pass
