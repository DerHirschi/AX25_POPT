"""
R67 BBS hunt (KOORDINATION go): files of the box that may hold private mail (the import's '.failed' / '.bad' files, the
raw texts of mails that could not be stored) are owner only, as the logs and exports are (cfg/log_files, cfg_transfer):
files 0o600, their folders 0o700, whatever the umask. On Windows the modes mean nothing: skipped without an error.
"""
import os

from cfg.logger_config import BBS_LOG

FILE_MODE = 0o600
DIR_MODE = 0o700
_WINDOWS = os.name == 'nt'
_DIRS_DONE = set()


def open_new(path: str, exclusive: bool = True):
    """ a new file for writing (binary), created 0o600 (no moment with wider rights); exclusive: FileExistsError
        if it is there, as open(path, 'xb') """
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC) | getattr(os, 'O_BINARY', 0)
    return os.fdopen(os.open(path, flags, FILE_MODE), 'wb')


def private_file(path: str) -> bool:
    """ an existing file (e.g. renamed by os.replace) to 0o600; False if that did not work (logged) """
    if _WINDOWS:
        return True
    try:
        os.chmod(path, FILE_MODE)
        return True
    except OSError as ex:
        BBS_LOG.warning(f'Private file {path}: mode not set: {ex!r}')
        return False


def private_dir(path: str) -> bool:
    """ the folder to 0o700, once per run and folder (cheap to call every time); False if that did not work """
    if _WINDOWS:
        return True
    key = os.path.abspath(path)
    if key in _DIRS_DONE:
        return True
    try:
        if os.stat(path).st_mode & 0o777 != DIR_MODE:
            os.chmod(path, DIR_MODE)
            BBS_LOG.info(f'Folder {path}: owner only now (0700), it may hold private mail')
    except OSError as ex:
        BBS_LOG.warning(f'Private folder {path}: mode not set: {ex!r}')
        return False
    _DIRS_DONE.add(key)
    return True
