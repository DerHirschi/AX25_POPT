"""
PID file of the managed external programs (DEV-Direwolf, "leftover instances").

PoPT notes every program it starts in data/ext_process_pids.json (name, PID, start
time of the process from /proc, program file name). If PoPT ended without stopping
its programs (crash, kill -9, power loss of the GUI only ...), the next start finds
the KISS port in use and treats the program as foreign (P-15: never ended). With
this file it can tell the sysop more: "left over from an earlier PoPT run, PID n".

Identity check: a PID alone may be reused by another program. An entry only counts
if /proc/<pid>/stat still shows the recorded start time and the program file name
matches. Without /proc (Windows, macOS) nothing is claimed: no leftover is reported.

The file is a hint for the status. Ending a leftover is only possible by the sysop
in the local GUI (KOORDINATION, exception to P-15): end_leftover() checks PID, start
time and program name again right before it sends SIGTERM to exactly that PID.
Written atomically (temp file + os.replace), mode 0600. Never raises to the caller.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import json
import os
import signal
import threading
from typing import Dict, Optional

from cfg.constant import CFG_data_path
from cfg.logger_config import logger

PID_FILE = 'ext_process_pids.json'
FILE_VERSION = 1
MAX_ENTRIES = 64


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return None


def proc_start_time(pid: int, proc_root: str = '/proc') -> Optional[str]:
    """ Start time of a process (clock ticks since boot, /proc/<pid>/stat field 22) or None """
    text = _read_text(os.path.join(proc_root, str(int(pid)), 'stat'))
    if not text:
        return None
    # comm (field 2) is in parentheses and may contain spaces: split after the last ')'
    end = text.rfind(')')
    if end < 0:
        return None
    fields = text[end + 1:].split()
    # fields[0] is field 3 (state) -> field 22 is fields[19]
    if len(fields) < 20:
        return None
    return fields[19]


def proc_exe_name(pid: int, proc_root: str = '/proc') -> Optional[str]:
    """ File name (no path) of argv[0] of a process, or None """
    text = _read_text(os.path.join(proc_root, str(int(pid)), 'cmdline'))
    if not text:
        return None
    argv0 = text.split('\0', 1)[0]
    return os.path.basename(argv0) if argv0 else None


class PidRegistry:
    def __init__(self, path: Optional[str] = None, proc_root: str = '/proc'):
        self.path = path or (CFG_data_path + PID_FILE)
        self._proc_root = proc_root
        self._lock = threading.Lock()

    # == file
    def load(self) -> Dict[str, dict]:
        text = _read_text(self.path)
        if not text:
            return {}
        try:
            data = json.loads(text)
        except ValueError:
            logger.warning("ExtProc: PID file unreadable, ignored")
            return {}
        entries = data.get('entries') if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            return {}
        out = {}
        for name, ent in list(entries.items())[:MAX_ENTRIES]:
            if not isinstance(name, str) or not isinstance(ent, dict):
                continue
            pid = ent.get('pid')
            if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
                continue
            out[name] = dict(pid=pid, start=str(ent.get('start') or ''), exe=str(ent.get('exe') or ''))
        return out

    def _save(self, entries: Dict[str, dict]):
        tmp = self.path + '.tmp'
        try:
            if not entries:
                if os.path.exists(self.path):
                    os.remove(self.path)
                return
            payload = json.dumps(dict(version=FILE_VERSION, entries=entries), indent=1, sort_keys=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(payload)
            os.replace(tmp, self.path)
        except OSError as ex:
            logger.warning(f"ExtProc: PID file not written: {ex.strerror or ex}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    # == own programs
    def record(self, name: str, pid: int, argv0: str):
        """ PoPT started <name> as process <pid> """
        start = proc_start_time(pid, self._proc_root)
        with self._lock:
            entries = self.load()
            entries[name] = dict(pid=int(pid), start=start or '', exe=os.path.basename(str(argv0 or '')))
            self._save(entries)

    def forget(self, names=None):
        """ Remove entries (None = all): the programs were ended by PoPT """
        with self._lock:
            if names is None:
                self._save({})
                return
            entries = self.load()
            changed = False
            for name in names:
                if entries.pop(name, None) is not None:
                    changed = True
            if changed:
                self._save(entries)

    # == earlier runs
    def is_alive_same(self, ent: dict) -> bool:
        """ The recorded process still runs (same start time, same program file name) """
        if not ent.get('start'):
            return False                    # recorded without /proc: no reliable identity
        pid = ent.get('pid')
        if proc_start_time(pid, self._proc_root) != ent['start']:
            return False
        exe = proc_exe_name(pid, self._proc_root)
        return bool(exe) and exe == ent.get('exe')

    def end_leftover(self, name: str, pid: int, kill=os.kill) -> str:
        """ SIGTERM to the leftover <name> if it is still exactly the recorded process.
            Returns 'ended', 'changed' (not the recorded process any more) or 'error'. """
        if os.name != 'posix' or not hasattr(signal, 'SIGTERM'):
            return 'error'
        with self._lock:
            ent = self.load().get(name)
            if (not ent or ent.get('pid') != pid or not isinstance(pid, int) or pid <= 1
                    or pid == os.getpid() or not self.is_alive_same(ent)):
                logger.warning(f"ExtProc {name}: leftover PID {pid} not ended - no longer the recorded process")
                return 'changed'
            try:
                kill(pid, signal.SIGTERM)
            except OSError as ex:
                logger.error(f"ExtProc {name}: leftover PID {pid}: SIGTERM failed: {ex.strerror or ex}")
                return 'error'
            logger.warning(f"ExtProc {name}: leftover PID {pid} of an earlier PoPT run ended by the sysop (SIGTERM)")
            entries = self.load()
            entries.pop(name, None)
            self._save(entries)
            return 'ended'

    def leftovers(self) -> Dict[str, int]:
        """ name -> PID of programs an earlier PoPT run started that still run.
            Entries of ended programs are dropped from the file. """
        with self._lock:
            entries = self.load()
            alive = {name: ent for name, ent in entries.items() if self.is_alive_same(ent)}
            if alive != entries:
                self._save(alive)
            return {name: ent['pid'] for name, ent in alive.items()}
