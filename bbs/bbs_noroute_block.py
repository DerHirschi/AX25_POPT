"""
A7 / bbs_forward.md 3.8.3 b 2 (SECURITY>BBS-127 MUSS 1, SOLL 1): the block list of the no-route reaction.

A recognised no-route report of a partner about a PN we really handed to it blocks that recipient (call@target
box) for the forward to that partner: the PN lookup skips the partner for that recipient. Per partner at most
ENTRIES_MAX entries; a full list blocks nothing new and pushes nothing out (SOLL 1). Each entry expires after
noroute_block_days (1..365, K1 box key, 30). The sysop lifts an entry (BBS window, CLI). The list is a data
file <bbs data>/bbs_noroute_block.json (0600, atomic), never part of the config, so a config import never
writes it.

    key(call, box) -> 'CALL@BOX' or ''          base calls, upper case
    Blocks(folder, clock, persist)
        .add(partner, key, bid, reason, days) -> 'added' | 'known' | 'full' | 'bad'
        .partners_for(key) -> set                 the partners that have a live entry for this recipient
        .lift(partner, key) -> bool
        .entries(partner='') -> [{partner, key, until, bid, reason, time}]
No Tk, no DB.
"""
import json
import os
import re
import threading
import time

from cfg.logger_config import BBS_LOG

FILE_NAME = 'bbs_noroute_block.json'
FILE_MODE = 0o600
ENTRIES_MAX = 200
DAYS_DEFAULT = 30
DAYS_RANGE = (1, 365)
PARTNERS_MAX = 500
REASONS = ('bcm_unknown', 'fbb_undelivered')
_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}\Z')
_KEY_RE = re.compile(r'^[A-Z0-9]{1,6}@[A-Z0-9]{1,6}\Z')
_BID_RE = re.compile(r'^[A-Za-z0-9_\-$]{1,12}\Z')
LOG_TAG = 'BBS no route block: '


def _base(value) -> str:
    return str(value or '').strip().upper().split('.')[0].split('-')[0]


def key(call, box) -> str:
    out = f'{_base(call)}@{_base(box)}'
    return out if _KEY_RE.match(out) else ''


def days_of(value) -> int:
    ok = isinstance(value, int) and not isinstance(value, bool) and DAYS_RANGE[0] <= value <= DAYS_RANGE[1]
    return value if ok else DAYS_DEFAULT


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def _clean(raw) -> dict:
    """ the file as it must be, else ValueError (then nothing is blocked: the next report blocks again) """
    if not isinstance(raw, dict) or raw.get('v') != 1 or not isinstance(raw.get('partners'), dict):
        raise ValueError('form')
    out = {}
    for partner, ents in raw['partners'].items():
        if not (isinstance(partner, str) and _CALL_RE.match(partner) and isinstance(ents, dict)
                and len(ents) <= ENTRIES_MAX):
            raise ValueError('partner')
        clean = {}
        for k, e in ents.items():
            if not (isinstance(k, str) and _KEY_RE.match(k) and isinstance(e, dict) and _num(e.get('until'))
                    and _num(e.get('time')) and isinstance(e.get('bid'), str) and _BID_RE.match(e['bid'])
                    and e.get('reason') in REASONS):
                raise ValueError('entry')
            clean[k] = dict(until=float(e['until']), time=float(e['time']), bid=e['bid'], reason=e['reason'])
        out[partner] = clean
    if len(out) > PARTNERS_MAX:
        raise ValueError('partners')
    return out


class Blocks:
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
            with open(self._path, encoding='utf-8') as f:
                self._data = _clean(json.load(f))
        except FileNotFoundError:
            self._data = {}
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(LOG_TAG + f'{FILE_NAME} not read ({type(ex).__name__}): no block in force')
            self._data = {}

    def _purge(self, now: float) -> bool:
        gone = False
        for partner in list(self._data):
            ents = self._data[partner]
            for k in [k for k, e in ents.items() if e['until'] <= now]:
                del ents[k]
                gone = True
            if not ents:
                del self._data[partner]
        return gone

    def add(self, partner, rkey: str, bid: str, reason: str, days=DAYS_DEFAULT) -> str:
        partner, now = _base(partner), self._clock()
        if not _CALL_RE.match(partner) or not _KEY_RE.match(str(rkey or '')) or reason not in REASONS \
                or not _BID_RE.match(str(bid or '')):
            return 'bad'
        with self._lock:
            self._purge(now)
            ents = self._data.get(partner, {})
            if rkey in ents:
                return 'known'
            if len(ents) >= ENTRIES_MAX:
                return 'full'               # SOLL 1: nothing new, nothing pushed out
            if partner not in self._data and len(self._data) >= PARTNERS_MAX:
                return 'full'
            self._data.setdefault(partner, {})[rkey] = dict(until=now + days_of(days) * 86400, time=now, bid=bid,
                                                            reason=reason)
        self.save()
        return 'added'

    def partners_for(self, rkey: str) -> set:
        now = self._clock()
        with self._lock:
            return {p for p, ents in self._data.items() if rkey in ents and ents[rkey]['until'] > now}

    def lift(self, partner, rkey: str) -> bool:
        partner = _base(partner)
        with self._lock:
            ents = self._data.get(partner, {})
            if rkey not in ents:
                return False
            del ents[rkey]
            if not ents:
                self._data.pop(partner, None)
        self.save()
        BBS_LOG.info(LOG_TAG + f'{rkey} lifted for {partner}')
        return True

    def entries(self, partner: str = '') -> list:
        partner, now = _base(partner), self._clock()
        with self._lock:
            rows = [dict(partner=p, key=k, **e) for p, ents in self._data.items() if not partner or p == partner
                    for k, e in ents.items() if e['until'] > now]
        return sorted(rows, key=lambda r: (r['partner'], -r['time'], r['key']))

    def save(self) -> bool:
        if not self._persist:
            return True
        with self._lock:
            text = json.dumps({'v': 1, 'partners': self._data}, sort_keys=True)
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(text)
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self._path)
            return True
        except OSError as ex:
            BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not written: {ex!r}')
            try:
                os.remove(tmp)
            except OSError:
                pass                        # nothing to clean up: the old file stays
            return False
