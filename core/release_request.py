"""
R44 --release-ports (sketch SKIZZE_R44_FREIGABE_START_BLOCKED, KOORDINATION>CORE-50): release a PoPT that runs
without GUI and was started with --start-blocked, without a restart.

The console tool (core/console_release, DEV-Plan-Headless) writes a request file into the data directory; the
running core (core_tasker -> PoPTCore.release_request_task) takes it while the start block holds and releases the
ports (port_manager.unblock_all_ports). Then the saved incoming mode of the security center applies; nothing is
saved here. Only local: whoever may write data/ may also stop and start PoPT.

Fail closed: the core takes a request only if it is a regular file (no link), owned by its own user, not
readable/writable by others, small, written after this start and holds the JSON line of the tool
({"by": str, "time": epoch, "pid": int}). It removes a request it takes BEFORE it releases. A refused request is
left alone (logged): the tool counts "file gone" as taken, so it then reports "not taken" after its wait and
removes the file itself (e.g. written by another user with sudo). A request found at the start is removed unread.
The content is information for the log and the audit only, never a command. The tool writes the file with
write_request() (O_EXCL, O_NOFOLLOW, 0600).

No Tk dependency, stdlib only, no import from core/console_* (Python >= 3.8).
"""
import json
import logging
import os
import stat
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

REQUEST_NAME = 'release_ports.req'
MAX_BYTES = 512
_O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)       # not on Windows
_THROTTLE = Throttle()          # a refused request stays: one log line per reason and minute, not every 2 s


def request_path(path=None) -> str:
    return path or (CFG_data_path + REQUEST_NAME)


def write_request(by: str = 'console', path=None) -> None:
    """ Console tool: writes the request (0600, never over an existing file or through a link).
        FileExistsError: a request is already pending. Other OSError: data/ not writable. """
    line = json.dumps({'by': str(by)[:32], 'time': time.time(), 'pid': os.getpid()}) + '\n'
    fd = os.open(request_path(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(line)


def remove_request(path=None) -> bool:
    """ Removes a request; True if one was there. Never follows a link (removes the link itself). """
    try:
        os.unlink(request_path(path))
        return True
    except FileNotFoundError:
        return False


def _refusal(st, start_time: float) -> str:
    """ '' if the file may be taken, else the reason (for the log) """
    if not stat.S_ISREG(st.st_mode):
        return 'not a regular file'
    if os.name != 'nt':
        if st.st_uid != os.getuid():
            return 'owned by another user'
        if st.st_mode & 0o077:
            return 'readable or writable by others'
    if st.st_size > MAX_BYTES:
        return 'too big'
    if st.st_mtime < start_time:
        return 'older than this start'
    return ''


def _read_info(path: str, st) -> dict:
    """ The JSON line, read without following a link and only from the file that was checked; {} if not valid """
    try:
        fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW)
    except OSError:
        return {}
    with os.fdopen(fd, 'rb') as f:
        now = os.fstat(f.fileno())
        if (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
            return {}
        raw = f.read(MAX_BYTES + 1)
    try:
        info = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(info, dict) or not isinstance(info.get('pid'), int) or not isinstance(info.get('by'), str):
        return {}
    # only text for the log/audit: no line breaks or control characters (SECURITY>CORE-27 NIT 1)
    by = ''.join(ch for ch in info['by'] if ch.isprintable())[:32]
    return {'by': by, 'pid': info['pid'], 'time': info.get('time')}


def take_request(start_time: float, path=None):
    """ Core (while the start block holds): the info dict {by, pid, time} of a valid request, else None.
        start_time: time.time() of this PoPT start. A valid request is removed before the release; one that cannot
        be removed is not taken (it would be taken again every round). A refused request stays (see module doc). """
    path = request_path(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as ex:
        log_throttled(logger, logging.ERROR, 'release_request_stat',
                      f"PH: release request not readable: {type(ex).__name__}", throttle=_THROTTLE)
        return None
    reason = _refusal(st, start_time)
    info = {} if reason else _read_info(path, st)
    if not reason and not info:
        reason = 'no valid request'
    if reason:
        log_throttled(logger, logging.WARNING, ('release_request_refused', reason),
                      f"PH: release request refused ({reason}), ports stay blocked", throttle=_THROTTLE)
        return None
    try:
        os.unlink(path)
    except FileNotFoundError:
        return None
    except OSError as ex:
        log_throttled(logger, logging.ERROR, 'release_request_unlink',
                      f"PH: release request not removed, not taken: {type(ex).__name__}", throttle=_THROTTLE)
        return None
    return info


def discard_at_start(path=None) -> bool:
    """ PoPT start: a request from before this start is never taken; True if one was removed """
    try:
        removed = remove_request(path)
    except OSError as ex:
        logger.error(f"PH: old release request not removed: {type(ex).__name__}")
        return False
    if removed:
        logger.warning("PH: release request from before this start removed, not taken")
    return removed
