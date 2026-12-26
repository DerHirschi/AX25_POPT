"""
PRIO 58 rest L2 (R70, spec bbs_forward.md 3.18): the measured speed and the down time of the forward partners over a
restart. Before, they lived in memory only: after every restart the PN distribution chose by rule order and a
partner down for days counted as fine again.

One small JSON file in the BBS data folder (like bl_7plus_day.json), written atomically by the BBS cron (never the
Tk thread), read once at start. Bounded: at most PARTNERS_MAX partners, the values per partner as bbs_status
keeps them (SPEED_SESSIONS), the file at most FILE_MAX bytes. A missing, damaged or too big file means: start
empty, one log line, go on. Partners not updated for KEEP_DAYS days go when read.
Tk-free, stdlib and the BBS log only.
"""
import json
import os

from cfg.logger_config import BBS_LOG

FILE_NAME = 'fwd_speed.json'
FILE_MAX = 256 * 1024
PARTNERS_MAX = 200
KEEP_DAYS = 30
SAVE_S = 300                    # the BBS cron writes at most this often (and once at the stop)
VERSION = 1


def load(folder: str) -> dict:
    """ {partner: entry} of the file as written by save(); {} when there is none or it is not usable """
    path = os.path.join(folder, FILE_NAME)
    try:
        if os.path.getsize(path) > FILE_MAX:
            BBS_LOG.warning(f'BBS speed store: {path} larger than {FILE_MAX} bytes, starting empty')
            return {}
        with open(path, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        BBS_LOG.warning(f'BBS speed store: {path} not readable, starting empty: {ex!r}')
        return {}
    if not isinstance(data, dict) or data.get('v') != VERSION or not isinstance(data.get('partners'), dict):
        BBS_LOG.warning(f'BBS speed store: {path} not in the known form, starting empty')
        return {}
    return data['partners']


def save(folder: str, partners: dict) -> bool:
    """ write {partner: entry} atomically; False (and one log line) when that fails """
    from cfg.cfg_fnc import write_file_atomic
    path = os.path.join(folder, FILE_NAME)
    data = json.dumps({'v': VERSION, 'partners': partners}, sort_keys=True).encode('utf-8')
    if len(data) > FILE_MAX:
        BBS_LOG.warning(f'BBS speed store: {len(data)} bytes, over {FILE_MAX}: not written')
        return False
    try:
        os.makedirs(folder or '.', exist_ok=True)
        write_file_atomic(path, lambda fh: fh.write(data))
    except OSError as ex:
        BBS_LOG.warning(f'BBS speed store: {path} not written: {ex!r}')
        return False
    return True
