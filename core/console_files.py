"""
File helpers for the console tools (Headless S0, review R17 S1/S3).

- check_writable(): the data directory must take a new file before a tool changes
  anything (read-only volume, wrong owner).
- FileWatch: the save functions of POPT_CFG/UserDB log errors but do not report them.
  A tool snapshots its target files before saving and checks afterwards that each one
  was really written (atomic writes replace the file: inode/mtime/size change).
- write_private(): writes a text file with mode 0600 through a random temporary file
  in the target directory (no predictable <file>.tmp, no symlink race).

No Tk dependency, stdlib only (Python >= 3.8).
"""
import os
import tempfile

from cfg.constant import CFG_data_path
from fnc.os_fnc import replace_retry


def check_writable(directory=None) -> str:
    """ '' = a new file can be created in directory, else an error text """
    directory = directory or CFG_data_path
    try:
        fd, path = tempfile.mkstemp(prefix='.popt_write_test.', dir=directory)
    except OSError as ex:
        return f"{directory} is not writable: {ex.strerror or ex}"
    os.close(fd)
    try:
        os.remove(path)
    except OSError:
        pass
    return ''


def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


class FileWatch:
    def __init__(self, paths):
        self._before = {p: _stat(p) for p in paths}

    def not_written(self) -> list:
        """ Paths that are missing or unchanged since the snapshot """
        bad = []
        for path, before in self._before.items():
            after = _stat(path)
            if after is None or after == before:
                bad.append(path)
        return bad


def write_private(filename: str, text: str):
    """ Atomic write, file mode 0600. Raises OSError """
    directory = os.path.dirname(os.path.abspath(filename))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + os.path.basename(filename) + '.', suffix='.tmp', dir=directory)
    try:
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        replace_retry(tmp, filename)    # Windows: a synced folder / scanner may hold the file shortly
        try:
            os.chmod(filename, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
