"""
File helpers for the console tools (Headless S0, review R17 S1/S3).

- check_writable(): the data directory must take a new file before a tool changes
  anything (read-only volume, wrong owner).
- FileWatch: the save functions of POPT_CFG/UserDB log errors but do not report them.
  A tool snapshots its target files before saving and checks afterwards that each one
  was really written (atomic writes replace the file: inode/mtime/size change). The main
  config is not rewritten when its bytes are the same (PRIO 164 S4): such a save counts as
  done (POPT_CFG.saves_unchanged rose), the path is in watch.unchanged (KOORDINATION>CORE-249).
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


def _main_cfg_path() -> str:
    from cfg.constant import CFG_MAIN_data_file
    return os.path.abspath(CFG_data_path + CFG_MAIN_data_file)


def _unchanged_saves(cfg):
    """ POPT_CFG.saves_unchanged() (or of cfg), None if it cannot be read: then only a written file counts """
    try:
        if cfg is None:
            from cfg.popt_config import POPT_CFG as cfg
        return int(cfg.saves_unchanged())
    except Exception:       # noqa: BLE001  a test double / no config: the old check alone (fail closed)
        return None


class FileWatch:
    def __init__(self, paths, cfg=None):
        self._before = {p: _stat(p) for p in paths}
        self._main = [p for p in paths if os.path.abspath(p) == _main_cfg_path()]
        self._cfg = cfg
        self._unchanged0 = _unchanged_saves(cfg) if self._main else None
        self.unchanged = []             # paths left as they were: the same bytes (main config, S4)

    def not_written(self) -> list:
        """ Paths that are missing or unchanged since the snapshot - except the main config when its save was left
        out because the file holds the same bytes (then in self.unchanged) """
        bad, self.unchanged = [], []
        skipped = None
        for path, before in self._before.items():
            after = _stat(path)
            if after is not None and after == before and path in self._main:
                if skipped is None:
                    now = _unchanged_saves(self._cfg)
                    skipped = self._unchanged0 is not None and now is not None and now > self._unchanged0
                if skipped:
                    self.unchanged.append(path)
                    continue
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
