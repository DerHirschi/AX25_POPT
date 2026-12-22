"""
Log files only for the owner (B-0481): logs hold calls, hosts and session data.

    secure_log_dir(path)          start: the folder 0700, every regular file in it (and one sub folder level) 0600
    open_private(path, mode)      open a log/report file owner-only (0600 whatever the umask, no symlink)
    PrivateFileHandler            logging.FileHandler that opens owner-only
    PrivateRotatingFileHandler    logging.handlers.RotatingFileHandler that opens owner-only, also after a rollover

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

LOG_DIR_MODE = 0o700
LOG_FILE_MODE = 0o600
_POSIX = os.name == 'posix'
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_NONBLOCK = getattr(os, 'O_NONBLOCK', 0)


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
    """ mixin for logging file handlers: the stream is opened by open_private (also after doRollover) """
    def _open(self):
        return open_private(self.baseFilename, self.mode, encoding=self.encoding,
                            errors=getattr(self, 'errors', None))


class PrivateFileHandler(_PrivateOpen, logging.FileHandler):
    pass


class PrivateRotatingFileHandler(_PrivateOpen, logging.handlers.RotatingFileHandler):
    pass
