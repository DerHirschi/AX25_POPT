"""
PRIO 122 S4: the user DB side of FBB WP (doc/protokolle/bbs_netx.md 3.8, 3.9.2, 3.9.4; BBS>USERDB-10/13,
SECURITY>USERDB-61). DEV-BBS parses and formats the lines, here the data and the rules.

    wp_rows(db, own_box, cursor, limit=100) -> (rows, new_cursor)
        WP out: users whose home BBS is the own box, fields of source U or M only, changed (by U/M) after cursor,
        oldest change first. Row: {call, haddr, changed_date, zip, name, qth} ('' = not there). Never an entry
        that objected (udb_private), a blocked entry, the station type SYSOP, an own call, field A, G or a locator.
        A change from a sync (C, W, ...) never makes a row (else a box sends foreign data as its own).
    wp_apply(db, rows, rank, partner, now) -> {taken, skipped, hints, dropped, own}
        WP in: rank W (a WP PN from the partner's WP) or B (a WP bulletin). Never over U/M (update's rank rule),
        never an own call (rule 0, fail closed); B never sets PRmail and is no origin; W fills an empty PRmail,
        changes a W value only when two different partners (base calls) said the same new home within 30 days -
        else a hint. At most LINES_MAX rows per call, name/QTH cleaned again. Never raises.
Tk-free.
"""
import calendar
import datetime
import json
import os
import re
import threading
import time

from cfg.logger_config import logger

LINES_MAX = 1000                    # per call (SOLL 1); DEV-BBS reads at most 1000 lines a mail as well
NAME_MAX, QTH_MAX = 12, 30
HINT_DAYS = 30
HINTS_PER_CALL = 4
HINTS_MAX = 5000
HINT_FILE = 'UserDB_wp_hints.json'
HINT_FILE_MAX = 1024 * 1024         # KANN 2: a bigger file is not read (the hints start anew)
B_NEW_MAX = 200                     # KANN 3: entries a run of rank B may make new (a bulletin of 1000 calls)
WP_KEYS = ('home_bbs', 'name', 'qth', 'zip')
_ZIP = re.compile(r'^[A-Za-z0-9-]{1,10}\Z')
_HADDR = re.compile(r'^[A-Z0-9]{1,6}(\.[A-Z0-9#]{1,8}){0,6}\Z')
_LOCK = threading.Lock()


def _base(call) -> str:
    return str(call or '').strip().upper().split('-', 1)[0]


def _seven_bit(text, max_len: int) -> str:
    """ printable 7-bit ASCII, no control characters, cut - as the WP line wants it """
    out = ''.join(ch for ch in str(text or '') if 32 <= ord(ch) < 127)
    return ' '.join(out.split())[:max_len]


def _box_of(home: str) -> str:
    """ 'MD1BBS.#R1.DEU.EU' / 'MD2ABC@MD1BBS.#R1.DEU.EU' -> 'MD1BBS' """
    host = str(home or '').rsplit('@', 1)[-1]
    return _base(host.split('.', 1)[0])


def _own_bases():
    """ the own base calls; None when not known (fail closed: nothing is written, nothing sent) """
    try:
        from UserDB.sync.hub import _own_calls
        calls = [c for c in (_own_calls() or ()) if c]
    except Exception:     # noqa: BLE001 - OwnCallsUnknown or a reader error
        return None
    return {_base(c) for c in calls} or None


# ------------------------------------------------------------------------------------------------- WP out
def wp_rows(db, own_box: str, cursor: int = 0, limit: int = 100):
    """ (rows, new_cursor); new_cursor an int (the user DB revision of the last U/M change looked at) """
    from UserDB import userdb_meta as udb_meta
    own_box = _base(own_box)
    try:
        cursor = max(int(cursor or 0), 0)
    except (TypeError, ValueError):
        cursor = 0
    limit = max(1, min(int(limit or 100), 1000))
    own = _own_bases()
    if not own_box or own is None:
        return [], cursor
    with _db_lock(db):
        ents = [(getattr(e, 'wp_rev', 0), k, e) for k, e in list(getattr(db, 'db', {}).items())
                if isinstance(getattr(e, 'wp_rev', 0), int) and getattr(e, 'wp_rev', 0) > cursor]
        ents.sort(key=lambda t: (t[0], t[1]))
        rows, new_cursor = [], cursor
        for wp_rev, key, ent in ents:
            if len(rows) >= limit:
                break
            new_cursor = wp_rev
            row = _row(ent, key, own_box, own, udb_meta)
            if row is not None:
                rows.append(row)
    return rows, new_cursor


def _db_lock(db):
    lock = getattr(db, '_lock', None)
    return lock if lock is not None and hasattr(lock, '__enter__') else threading.Lock()


def _row(ent, key, own_box, own, udb_meta):
    call = str(key or '').upper()
    if '-' in call or _base(call) in own:
        return None                         # personal fields live on the base call; never an own call
    if getattr(ent, 'udb_private', False) is True or getattr(ent, 'blocked', False) is True:
        return None
    if str(getattr(ent, 'TYP', '') or '').upper() == 'SYSOP':
        return None
    meta = udb_meta.clean_meta(getattr(ent, 'meta', None))

    def mine(fkey):
        item = meta.get(fkey)
        if not item or item[1] not in ('U', 'M') or udb_meta.is_tombstone(item):
            return ''
        return str(getattr(ent, udb_meta.FIELDS[fkey][0], '') or '')
    home = mine('home_bbs').strip().upper().lstrip('@')
    if not home or _box_of(home) != own_box:
        return None
    home = home.rsplit('@', 1)[-1]
    stamps = [meta[k][0] for k in WP_KEYS if k in meta and meta[k][1] in ('U', 'M')]
    day = datetime.datetime.utcfromtimestamp(max(stamps)).date() if stamps else datetime.datetime.utcnow().date()
    zip_ = mine('zip').strip()
    return {'call': call, 'haddr': home, 'changed_date': day,
            'zip': zip_ if _ZIP.match(zip_) else '',
            'name': _seven_bit(mine('name').split(' ')[0] if mine('name') else '', NAME_MAX),
            'qth': _seven_bit(mine('qth'), QTH_MAX)}


# -------------------------------------------------------------------------------------------------- WP in
def _ts_of(date, now: float) -> int:
    try:
        if isinstance(date, datetime.datetime):
            ts = calendar.timegm(date.utctimetuple())
        elif isinstance(date, datetime.date):
            ts = calendar.timegm(date.timetuple()) + 12 * 3600
        else:
            ts = int(float(date))
    except (TypeError, ValueError, OverflowError):
        return int(now)
    return min(ts, int(now))


def wp_apply(db, rows, rank: str, partner: str, now=None) -> dict:
    out = {'taken': 0, 'skipped': 0, 'hints': 0, 'dropped': 0, 'own': 0}
    try:
        return _apply(db, rows, rank, partner, time.time() if now is None else float(now), out)
    except Exception as ex:     # noqa: BLE001 - the reader of DEV-BBS goes on
        logger.error(f"User-DB WP: lines from {_base(partner)} not taken ({type(ex).__name__})")
        out['error'] = type(ex).__name__
        return out


def _apply(db, rows, rank, partner, now, out):
    from UserDB import userdb_meta as udb_meta
    rank = str(rank or '')
    partner = _base(partner)
    rows = list(rows or ())
    if rank not in ('W', 'B') or not partner:
        out['skipped'] = len(rows)
        return out
    if len(rows) > LINES_MAX:
        out['dropped'] = len(rows) - LINES_MAX
        logger.info(f"User-DB WP: {out['dropped']} lines from {partner} over {LINES_MAX} dropped")
        rows = rows[:LINES_MAX]
    own = _own_bases()
    if own is None:
        out['skipped'] += len(rows)
        logger.warning("User-DB WP: own calls not known - nothing taken (rule 0)")
        return out
    hints = _Hints()
    from UserDB.sync.uds1 import valid_call
    made = 0
    for row in rows:
        if not isinstance(row, dict):
            out['skipped'] += 1
            continue
        call = _base(row.get('call'))
        if not call or not valid_call(call):          # SOLL A: checked before update(create=True) makes it
            out['skipped'] += 1
            continue
        if call in own:
            out['own'] += 1
            continue
        ts = _ts_of(row.get('date'), now)
        changes = {}
        name = _seven_bit(str(row.get('name') or '').split(' ')[0], NAME_MAX)
        qth = _seven_bit(row.get('qth'), QTH_MAX)
        zip_ = str(row.get('zip') or '').strip()
        if name and name != '?':
            changes['name'] = name
        if qth and qth != '?':
            changes['qth'] = qth
        if zip_ and zip_ != '?' and _ZIP.match(zip_):
            changes['zip'] = zip_
        taken = 0
        new = db.get_entry(call, add_new=False) is None
        if new and rank == 'B' and made >= B_NEW_MAX:
            out['skipped'] += 1
            continue
        # origin = the partner it came through: the echo mark of the sync (export_delta skip_origin) - so the
        # value is never sent on as an own one. It is no origin of the home BBS rule: B never reaches _home
        if changes:
            got = db.update(call, changes, rank, ts=ts, origin=partner, create=True)
            taken += len(got)
            made += bool(new and got)
        haddr = str(row.get('haddr') or '').strip().upper()
        if rank == 'W' and haddr and _HADDR.match(haddr):
            taken += _home(db, call, haddr, partner, ts, now, hints, out, udb_meta)
        out['taken'] += taken
    hints.save()
    return out


def _home(db, call, haddr, partner, ts, now, hints, out, udb_meta) -> int:
    """ rank W only: PRmail filled when empty, a W value changed by two partners, else a hint """
    value, cur, _exists = db.peek_field(call, 'home_bbs')
    value = str(value or '').strip().upper()
    if value == haddr:
        return 0
    if cur and cur[1] in ('M', 'U'):
        return 0                            # never over the user or the sysop
    if value and cur and cur[1] == 'W':
        if not hints.confirmed(call, haddr, partner, now):
            out['hints'] += 1
            return 0
        ts = max(ts, int(cur[0]) + udb_meta.TS_RESOLUTION)     # confirmed by two: newer than the kept W (rule 3)
    return len(db.update(call, {'home_bbs': haddr}, 'W', ts=ts, origin=partner, create=True))


class _Hints:
    """ open "new home BBS" candidates (30 days): {call: [[home, partner base, ts], ...]}, at most 4 per call and
        5000 in all, the oldest go first; data/UserDB_wp_hints.json, 0600, atomic """

    def __init__(self, path: str = ''):
        if not path:
            from cfg.constant import CFG_data_path
            path = os.path.join(CFG_data_path, HINT_FILE)
        self.path = path
        self.dirty = False
        self.data = self._load()

    def _load(self) -> dict:
        try:
            if os.path.getsize(self.path) > HINT_FILE_MAX:
                logger.warning(f"User-DB WP: {HINT_FILE} too big, hints start anew")
                return {}
            with open(self.path, encoding='utf-8') as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return {}
        out = {}
        for call, items in (raw.items() if isinstance(raw, dict) else ()):
            if not isinstance(items, list):
                continue
            good = [i for i in items if isinstance(i, list) and len(i) == 3 and all(isinstance(x, str) for x in i[:2])
                    and isinstance(i[2], (int, float))]
            if good:
                out[str(call)[:9]] = good[-HINTS_PER_CALL:]
        self.data = out
        self._bound()
        return self.data

    def confirmed(self, call, home, partner, now) -> bool:
        """ notes (home, partner); True when another partner (base call) said the same home within 30 days """
        items = [i for i in self.data.get(call, []) if now - i[2] <= HINT_DAYS * 86400]
        others = {i[1] for i in items if i[0] == home and i[1] != partner}
        if others:
            self.data[call] = [i for i in items if i[0] != home]
            if not self.data[call]:
                del self.data[call]
            self.dirty = True
            return True
        items = [i for i in items if not (i[0] == home and i[1] == partner)] + [[home, partner, now]]
        self.data[call] = items[-HINTS_PER_CALL:]
        self.dirty = True
        self._bound()
        return False

    def _bound(self):
        total = sum(len(v) for v in self.data.values())
        if total <= HINTS_MAX:
            return
        flat = sorted((i[2], c, n) for c, v in self.data.items() for n, i in enumerate(v))
        drop = {}
        for _ts, c, n in flat[:total - HINTS_MAX]:
            drop.setdefault(c, set()).add(n)
        for c, idx in drop.items():
            self.data[c] = [i for n, i in enumerate(self.data[c]) if n not in idx]
            if not self.data[c]:
                del self.data[c]

    def save(self):
        if not self.dirty:
            return
        from cfg.cfg_fnc import write_file_atomic
        data = json.dumps(self.data, sort_keys=True).encode('utf-8')
        try:
            with _LOCK:
                write_file_atomic(self.path, lambda f: f.write(data), mode=0o600)
        except OSError as ex:
            logger.error(f"User-DB WP: hints not saved ({type(ex).__name__})")
