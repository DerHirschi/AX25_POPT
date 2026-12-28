"""
NETX T1 (bbs_netx.md 3.8, 3.9.4): WP out - standard FBB WP update lines of the own users to forward partners.

Per partner `wp_out` off / on / auto (K1 key, missing = off) and `wp_out_interval` daily / weekly (for on). auto
sends (daily at most) while this partner sent a WP PN to us in the last AUTO_DAYS days. Content: /U lines of the
users whose home BBS is the own box, fields of source U or M, changed since the partner's cursor, oldest first,
at most LINES_MAX a mail, at most one mail a day per partner; never a private entry, never the field A, never a
locator (the user DB's wp_rows decides which rows; this module only formats and cuts). A PoPT partner with the NETX
kind udb on gets no WP lines. No line: no mail. The cursor moves when the mail is queued.

State: <bbs data>/bbs_wp_out.json {call: {cursor, last, rx}} (mode 0600, atomic, only configured partners).
    WpOut(folder).due(call, pcfg, now, netx_udb=False) -> bool
    WpOut.note_rx(call, now)                        a WP PN of this partner came in (for auto)
    WpOut.lines(rows) -> [str]                      the /U lines (3.8)
    WpOut.sent(call, cursor, now)                   the mail is queued
"""
import datetime
import json
import os
import re
import threading
import time

from bbs.bbs_cfg_compat import new_key
from cfg.logger_config import BBS_LOG

FILE_NAME = 'bbs_wp_out.json'
FILE_MODE = 0o600
FILE_MAX = 256 * 1024
PARTNERS_MAX = 500
LINES_MAX = 100
AUTO_DAYS = 30
NAME_MAX = 12
QTH_MAX = 30
ZIP_MAX = 10
DAY_S = 86400
INTERVAL_S = {'daily': DAY_S, 'weekly': 7 * DAY_S}
SUBJECT = 'WP Update'
_CALL_RE = re.compile(r'^[A-Z0-9]{1,2}[0-9][A-Z0-9]{0,4}\Z')
_HADDR_RE = re.compile(r'^[A-Z0-9]{1,2}[0-9][A-Z0-9]{0,4}(?:\.#?[A-Z0-9-]{1,8}){0,6}\Z')
_ZIP_RE = re.compile(r'^[A-Za-z0-9-]{1,10}\Z')
_ASCII = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', 'é': 'e', 'è': 'e',
          'à': 'a', 'ç': 'c', 'ñ': 'n', 'ø': 'o', 'å': 'a', 'Æ': 'Ae', 'æ': 'ae'}


def _call(value) -> str:
    call = str(value or '').strip().upper().split('-')[0]
    return call if _CALL_RE.match(call) else ''


def ascii7(text) -> str:
    """ 7-bit printable ASCII: common letters spelled out, anything else dropped, no '?' (that means unknown) """
    out = ''.join(_ASCII.get(ch, ch) for ch in str(text or ''))
    return ' '.join(''.join(ch for ch in out if ' ' <= ch <= '~' and ch != '?').split())


def wp_line(row: dict) -> str:
    """ one /U line (3.8) or '' when the row has no valid call or home BBS """
    call = _call(row.get('call'))
    haddr = str(row.get('haddr', '') or '').strip().upper()
    if not call or not _HADDR_RE.match(haddr) or len(haddr) > 64:
        return ''
    when = row.get('changed_date')
    if isinstance(when, (int, float)) and not isinstance(when, bool):
        when = datetime.datetime.fromtimestamp(when).date()
    if not isinstance(when, datetime.date):
        return ''
    zip_code = ascii7(row.get('zip', ''))[:ZIP_MAX]
    zip_code = zip_code if _ZIP_RE.match(zip_code) else '?'
    name = ascii7(row.get('name', '')).split(' ')[0][:NAME_MAX] or '?'
    qth = ascii7(row.get('qth', ''))[:QTH_MAX].strip() or '?'
    return f'On {when:%y%m%d} {call}/U @ {haddr} zip {zip_code} {name} {qth}'


class WpOut:
    def __init__(self, folder: str, clock=time.time, persist: bool = True):
        self._path = os.path.join(folder, FILE_NAME)
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {}
        if persist:
            self._load()

    # ------------------------------------------------------------------ state
    def _load(self):
        try:
            if os.path.getsize(self._path) > FILE_MAX:
                BBS_LOG.warning(f'BBS WP out: {FILE_NAME} too big, not read')
                return
            with open(self._path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for call, entry in list(data.items())[:PARTNERS_MAX]:
            if _call(call) == call and isinstance(entry, dict):
                self._data[call] = {k: entry[k] for k in ('cursor', 'last', 'rx')
                                    if isinstance(entry.get(k), (int, float)) and not isinstance(entry.get(k), bool)}

    def _save(self):
        if not self._persist:
            return
        data = {c: dict(e) for c, e in self._data.items()}
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, self._path)
        except OSError as ex:
            BBS_LOG.error(f'BBS WP out: {FILE_NAME} not written: {ex!r}')
            if os.path.exists(tmp):
                os.remove(tmp)

    def _entry(self, call: str, create: bool = False):
        entry = self._data.get(call)
        if entry is None and create and len(self._data) < PARTNERS_MAX:
            entry = self._data[call] = {}
        return entry

    def get(self, call) -> dict:
        with self._lock:
            return dict(self._data.get(_call(call)) or {})

    def cursor(self, call):
        return self.get(call).get('cursor', 0)

    # ------------------------------------------------------------------ events
    def note_rx(self, call, now=None):
        """ a WP PN of this partner came in (service intake): auto may send """
        call = _call(call)
        if not call:
            return
        with self._lock:
            entry = self._entry(call, create=True)
            if entry is None:
                return
            entry['rx'] = float(self._clock() if now is None else now)
            self._save()

    def sent(self, call, cursor, now=None):
        """ the mail is queued: the cursor moves, the day is used """
        call = _call(call)
        with self._lock:
            entry = self._entry(call, create=True)
            if entry is None:
                return
            entry['cursor'] = cursor
            entry['last'] = float(self._clock() if now is None else now)
            self._save()

    # ------------------------------------------------------------------ decisions
    def due(self, call, pcfg: dict, now=None, netx_udb: bool = False) -> bool:
        """ may a WP mail go to this partner now? (switch, interval, auto, one a day, never with NETX udb) """
        call = _call(call)
        if not call or not isinstance(pcfg, dict) or netx_udb:
            return False
        mode = new_key(pcfg, 'wp_out')
        if mode == 'off':
            return False
        now = self._clock() if now is None else now
        entry = self.get(call)
        last = entry.get('last', 0)
        if mode == 'auto':
            if now - entry.get('rx', -AUTO_DAYS * DAY_S - 1) > AUTO_DAYS * DAY_S:
                return False
            return now - last >= DAY_S
        return now - last >= INTERVAL_S[new_key(pcfg, 'wp_out_interval')]

    @staticmethod
    def lines(rows) -> list:
        """ the /U lines of the rows (oldest change first, as the user DB gives them), at most LINES_MAX """
        out = []
        for row in rows or ():
            line = wp_line(row) if isinstance(row, dict) else ''
            if line:
                out.append(line)
            if len(out) >= LINES_MAX:
                break
        return out
