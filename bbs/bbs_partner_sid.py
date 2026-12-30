"""
NETX S1 (bbs_netx.md 2.1, 3.9.1): the SID of each forward partner from its last forward session, for "only to PoPT
boxes" and bbs_netx_software.NETX_SOFTWARE - only a hint for NETX and WP out, never for rights (SECURITY>BBS-94 SOLL 2). One JSON file <bbs data>/bbs_partner_sid.json, mode 0600, written atomically when a value
changes. Only configured partners write here (the forward session exists only with one); at most PARTNERS_MAX.
Read only by NETX and WP out: nothing else changes with it.
"""
import json
import os
import re
import threading
import time

from cfg.logger_config import BBS_LOG

FILE_NAME = 'bbs_partner_sid.json'
FILE_MODE = 0o600
FILE_MAX = 128 * 1024
PARTNERS_MAX = 500
POPT_SOFTWARE = 'POPTBOX'
_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}\Z')
SOFT_MAX = 16
VER_MAX = 24


def _call(value) -> str:
    call = str(value or '').strip().upper().split('-')[0]
    return call if _CALL_RE.match(call) else ''


def _clean(value, limit: int) -> str:
    """ SECURITY>BBS-94 SOLL 2: the values come from the partner - printable ASCII only, cut """
    text = str(value or '').strip()
    return ''.join(ch for ch in text if ' ' < ch <= '~')[:limit]


def version_tuple(text) -> tuple:
    """ '2.127.90' -> (2, 127, 90); anything not numeric counts as 0 """
    out = []
    for part in str(text or '').split('.')[:4]:
        digits = re.match(r'\d+', part)
        out.append(int(digits.group()) if digits else 0)
    return tuple(out)


class PartnerSid:
    def __init__(self, folder: str, clock=time.time, persist: bool = True):
        self._path = os.path.join(folder, FILE_NAME)
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {}
        if persist:
            self._load()

    def _load(self):
        try:
            if os.path.getsize(self._path) > FILE_MAX:
                BBS_LOG.warning(f'BBS partner SID: {FILE_NAME} too big, not read')
                return
            with open(self._path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for call, entry in list(data.items())[:PARTNERS_MAX]:
            if _call(call) == call and isinstance(entry, dict):
                soft, ver = _clean(entry.get('software'), SOFT_MAX), _clean(entry.get('version'), VER_MAX)
                ts = entry.get('ts')
                if soft and isinstance(ts, (int, float)) and not isinstance(ts, bool):
                    self._data[call] = {'software': soft, 'version': ver, 'ts': float(ts)}

    def note(self, call, software, version) -> bool:
        """ the SID of a forward session with this partner; True when stored (changed or first) """
        call = _call(call)
        soft = _clean(software, SOFT_MAX)
        ver = _clean(version, VER_MAX)
        if not call or not soft:
            return False
        with self._lock:
            old = self._data.get(call)
            if old is None and len(self._data) >= PARTNERS_MAX:
                return False
            self._data[call] = {'software': soft, 'version': ver, 'ts': float(self._clock())}
            changed = old is None or (old['software'], old['version']) != (soft, ver)
            data = dict(self._data)
        if changed:
            if old is not None:
                BBS_LOG.info(f'BBS partner SID: {call} now {soft}-{ver or "?"} (was {old["software"]}-'
                             f'{old["version"] or "?"})')
            self._save(data)
        return True

    def _save(self, data: dict):
        if not self._persist:
            return
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, self._path)
        except OSError as ex:
            BBS_LOG.error(f'BBS partner SID: {FILE_NAME} not written: {ex!r}')
            if os.path.exists(tmp):
                os.remove(tmp)

    def get(self, call) -> dict:
        with self._lock:
            return dict(self._data.get(_call(call)) or {})

    def is_popt(self, call) -> bool:
        return self.get(call).get('software', '').upper() == POPT_SOFTWARE

    def popt_version(self, call) -> tuple:
        """ the PoPT version of the partner, () when its last SID was not PoPT """
        entry = self.get(call)
        return version_tuple(entry.get('version')) if entry.get('software', '').upper() == POPT_SOFTWARE else ()
