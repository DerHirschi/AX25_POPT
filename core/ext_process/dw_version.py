"""
R82 (KOORDINATION>DIREWOLF-59): the version of each Dire Wolf instance, from its first log line
('Dire Wolf version 1.6', 'Dire Wolf DEVELOPMENT version 1.8 A (...)').

Why: Dire Wolf 1.6 knows no FX25TX / IL2PTX line in the conf and ignores it without a word (measured on ws2: the
same PTT time with and without the line; the 1.7 changelog: FX.25 per channel and IL2P are new in 1.7). Only '-X n'
works there, for channel 0. The generator therefore always gives FX.25 as '-X n' (both versions); this registry
lets the checks refuse IL2P under 1.6 and the air time ignore the FX25TX line of an own conf under 1.6.

note(name, line) is a log listener of the ExtProcessManager (core_setup.create_ext_process); of(name) -> (major,
minor) or None (not started yet in this run, not a Dire Wolf). In memory only: a new exe is read at its next start.
Threads: note() from the reader threads, of() from anywhere - one lock. Python >= 3.8, stdlib only.
"""
import re
import threading
from typing import Dict, Optional, Tuple

from core.ext_process.direwolf_gen import CONF_FEC_MIN  # noqa: F401  (one value for the checks and the air time)

_VERSION_RE = re.compile(r'^Dire Wolf (?:DEVELOPMENT )?version (\d{1,3})\.(\d{1,3})\b', re.ASCII)

_lock = threading.Lock()
_versions: Dict[str, Tuple[int, int]] = {}


def parse(line: str) -> Optional[Tuple[int, int]]:
    m = _VERSION_RE.match(str(line or ''))
    return (int(m.group(1)), int(m.group(2))) if m else None


def note(name: str, line: str):
    """ log listener: keeps the version line of an instance (only lines that look like one cost more than a
        startswith) """
    if not isinstance(line, str) or not line.startswith('Dire Wolf '):
        return
    got = parse(line)
    if got is not None:
        with _lock:
            _versions[str(name)] = got


def of(name: str) -> Optional[Tuple[int, int]]:
    with _lock:
        return _versions.get(str(name))


def knows_conf_fec(version: Optional[Tuple[int, int]]) -> Optional[bool]:
    """ True: FX25TX / IL2PTX lines in the conf work; False: they are ignored (1.6); None: version not known """
    if version is None:
        return None
    return tuple(version) >= CONF_FEC_MIN


def text(version: Optional[Tuple[int, int]]) -> str:
    return '?' if version is None else f'{version[0]}.{version[1]}'


def forget(name: Optional[str] = None):
    """ tests; name None: all """
    with _lock:
        if name is None:
            _versions.clear()
        else:
            _versions.pop(str(name), None)
