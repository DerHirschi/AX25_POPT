"""
Hand-over of a complete PRP object (KIND 1, a file) received over UI into the file store (doc/protokolle/prp.md
appendix C.10, FILETRANSFER>PRP-2, PRP>FILETRANSFER-4). The same rules as file transfers over connections:

    handover(sender_base, name, data, verified, mtime) -> bool

- folder data/prp_ui_in/<SENDER>/: SENDER = base call without SSID, upper case, only A-Z 0-9 (else refused);
  the folders are no links (refused)
- name through ft_rx_guard.sanitize_filename (empty: fallback_name); a taken name gets the suffix scheme of RxFile
  (_1 ... _999, then random); never overwritten (O_EXCL, no link followed)
- before writing: free space as ft_cfg rx_min_free_mb (at least MIN_FREE_FLOOR_MB) and the budgets of prp_cfg
  ui_obj_in_max_sender (per sender) and ui_obj_in_max (whole folder), as prp.prp_ui.obj_cfg reads them; and the
  counts (SECURITY>FILETRANSFER-17 B1): at most FILES_MAX_SENDER files per sender, FILES_MAX in all, SENDERS_MAX
  sender folders (a new folder only below that); empty data is refused. The use is counted per sender folder
  (flat, it has no sub folders); the whole tree once and then every TALLY_REFRESH_S, not per object
- file time = mtime when given and not in the future (MTIME_SKEW_S tolerance), else now
- 'unverified' (a broadcast object) is a mark in the log and in the FT history, never in the file name
- True only when the file is written completely; False (reason in the log) leaves the object in the PRP store.
  A write error removes the partial file (no partial hand-over). Never raises.
Called from the PRP hub thread, never the port thread.
"""
import logging
import os
import re
import shutil
import stat
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import Throttle, log_throttled, safe_text
from cfg.logger_config import logger
from ax25.ax25_ft import ft_rx_guard as guard

IN_DIR = os.path.join(CFG_data_path, 'prp_ui_in')
PROTO = 'PRP-UI'
MIB = 1024 * 1024
IN_MAX = 200 * MIB              # defaults of prp.prp_ui.obj_cfg, used when it is not there (C.11)
IN_MAX_SENDER = 20 * MIB
MTIME_SKEW_S = 300              # a clock a little ahead is no time from the future
FILES_MAX_SENDER = 200          # SECURITY>FILETRANSFER-17 B1: inodes, not only bytes
FILES_MAX = 2000
SENDERS_MAX = 200
TALLY_REFRESH_S = 600           # the whole tree counted again (files the operator removed)
_CALL = re.compile(r'[A-Z0-9]{1,9}')
_lock = threading.Lock()        # one hand-over at a time: the budgets are counted and used under it
_tally = {}                     # root -> dict(at=time, senders={name: (bytes, entries)}), under _lock
LOG_THROTTLE = Throttle()       # refusals: per reason and sender (S1)


def _limits() -> tuple:
    """ (whole folder, per sender) in bytes; prp_cfg as PRP reads it, never raises """
    try:
        from cfg.popt_config import POPT_CFG
        from prp.prp_ui.obj_cfg import obj_cfg
        cfg = obj_cfg(getattr(POPT_CFG, 'prp_cfg', None))
        return int(cfg['ui_obj_in_max']), int(cfg['ui_obj_in_max_sender'])
    except Exception as ex:     # PRP objects not in this tree, or the settings not readable: the defaults
        logger.debug(f"PRP hand-over: prp_cfg limits not read ({ex!r}), defaults")
        return IN_MAX, IN_MAX_SENDER


def _min_free() -> int:
    try:
        cfg = guard.load_ft_cfg()
    except Exception as ex:     # fail-closed: the floor at least
        logger.warning(f"PRP hand-over: ft_cfg not readable ({ex!r})")
        cfg = {}
    try:
        return guard._min_free(cfg)
    except (TypeError, ValueError):
        return guard.MIN_FREE_FLOOR_MB * MIB


def _flat(folder: str) -> tuple:
    """ (bytes of the regular files, entries of any kind) directly in folder; links not followed """
    size = count = 0
    try:
        with os.scandir(folder) as it:
            for entry in it:
                count += 1
                if entry.is_file(follow_symlinks=False):
                    size += entry.stat(follow_symlinks=False).st_size
    except FileNotFoundError:
        return 0, 0
    return size, count


def _senders(root: str) -> dict:
    """ {sender folder: (bytes, entries)}; the whole tree only once per TALLY_REFRESH_S (under _lock) """
    now = time.monotonic()
    tally = _tally.get(root)
    if tally is None or now - tally['at'] > TALLY_REFRESH_S:
        senders = {}
        with os.scandir(root) as it:
            for entry in it:
                if entry.is_dir(follow_symlinks=False):
                    senders[entry.name] = _flat(entry.path)
                else:
                    senders[entry.name] = (0, 1)          # anything else there counts as one entry
        tally = _tally[root] = dict(at=now, senders=senders)
    return tally['senders']


def _real_dir(path: str, mode: int = 0o755) -> bool:
    """ creates path if missing; False if it is a link or no directory """
    if not os.path.lexists(path):
        try:
            os.mkdir(path, mode)
        except OSError as ex:       # made by someone else just now: lstat below decides
            logger.debug(f"PRP hand-over: mkdir {path!r}: {ex}")
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _create(folder: str, name: str):
    """ (path, fd) of a new file named after name (RxFile suffix scheme), (None, None) if none is free """
    stem, ext = os.path.splitext(name)
    cands = [name] + [f"{stem}_{n}{ext}" for n in range(1, guard.MAX_COLLISIONS + 1)] \
        + [f"{stem}_{os.urandom(4).hex()}{ext}" for _ in range(5)]
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    for cand in cands:
        path = os.path.join(folder, cand)
        if not guard._inside(folder, path) or os.path.lexists(path):
            continue
        try:
            return path, os.open(path, flags, 0o644)
        except FileExistsError:
            continue
    return None, None


def _refuse(sender: str, name, why: str, key: str = '') -> bool:
    log_throttled(logger, logging.WARNING, ('prp_handover', key or why, sender),
                  f"PRP hand-over: {safe_text(str(name))!r} from {sender}: not taken ({why}); stays in the store",
                  throttle=LOG_THROTTLE)
    return False


def handover(sender_base, name, data, verified, mtime) -> bool:
    try:
        return _handover(sender_base, name, data, verified, mtime)
    except Exception as ex:     # never into the hub thread; the object stays in the store
        logger.warning(f"PRP hand-over failed: {ex!r}", exc_info=True)
        return False


def _handover(sender_base, name, data, verified, mtime) -> bool:
    sender = str(sender_base or '').strip().upper().split('-')[0]
    if not _CALL.fullmatch(sender):
        return _refuse('?', name, f'sender call {safe_text(sender)[:12]!r} not usable', 'call')   # one key
    if not isinstance(data, (bytes, bytearray, memoryview)) or not len(data):
        return _refuse(sender, name, 'no data')
    data = bytes(data)
    clean = guard.sanitize_filename(name) or guard.fallback_name()
    with _lock:
        if not _real_dir(os.path.dirname(IN_DIR)) or not _real_dir(IN_DIR, 0o700):     # NIT: other accounts
            return _refuse(sender, clean, f'folder {IN_DIR!r} not usable', 'folder')
        root = os.path.realpath(IN_DIR)
        folder = os.path.join(root, sender)
        try:
            senders = _senders(root)
        except OSError as ex:
            return _refuse(sender, clean, f'folder not readable: {ex}', 'folder')
        new = not os.path.lexists(folder)
        if new and sum(1 for k in senders if k != sender) >= SENDERS_MAX:
            return _refuse(sender, clean, f'{SENDERS_MAX} sender folders reached', 'senders')
        if not _real_dir(folder) or os.path.realpath(folder) != folder:
            return _refuse(sender, clean, 'sender folder not usable')
        senders[sender] = mine = _flat(folder)          # this folder always counted now (cheap: flat)
        total_bytes = sum(v[0] for v in senders.values())
        total_files = sum(v[1] for v in senders.values())
        in_max, in_max_sender = _limits()
        if mine[1] >= FILES_MAX_SENDER:
            return _refuse(sender, clean, f'{FILES_MAX_SENDER} files per sender reached', 'files_sender')
        if total_files >= FILES_MAX:
            return _refuse(sender, clean, f'{FILES_MAX} files reached', 'files')
        if total_bytes + len(data) > in_max:
            return _refuse(sender, clean, f'folder budget {in_max // MIB} MiB reached', 'budget')
        if mine[0] + len(data) > in_max_sender:
            return _refuse(sender, clean, f'budget per sender {in_max_sender // MIB} MiB reached',
                           'budget_sender')
        try:
            free = shutil.disk_usage(folder).free
        except OSError as ex:
            return _refuse(sender, clean, f'free space unknown: {ex}', 'free')
        if free - len(data) < _min_free():
            return _refuse(sender, clean, 'not enough free space', 'free')
        path, fd = _create(folder, clean)
        if path is None:
            return _refuse(sender, clean, 'no free file name', 'name')
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as ex:
            try:
                os.unlink(path)
            except OSError as ex2:
                logger.warning(f"PRP hand-over: partial file {path!r} not removed: {ex2}")
            return _refuse(sender, clean, f'write error: {ex}', 'write')
        senders[sender] = (mine[0] + len(data), mine[1] + 1)
    now = time.time()
    try:
        when = float(mtime) if mtime is not None else 0.0
    except (TypeError, ValueError):
        when = 0.0
    if not 0 < when <= now + MTIME_SKEW_S:
        when = now
    try:
        os.utime(path, (when, when))
    except OSError as ex:
        logger.debug(f"PRP hand-over: time of {path!r} not set: {ex}")
    mark = '' if verified else 'unverified'
    logger.info(f"PRP hand-over: {os.path.basename(path)!r} ({len(data)} bytes) from {sender} stored"
                + (' (unverified: broadcast)' if mark else ''))
    from ax25.ax25_ft import ft_history
    ft_history.record_entry(sender, os.path.basename(path), PROTO, len(data), path, bool(verified), mark)
    return True
