"""UDS1 case (b), the data side of UDB GET (S3d, doc/protokolle/userdb_sync.md 2.5, 3.3, 5.1, 6): a user fetches
the public user DB of a PoPT BBS as a file `<BBS>_udb_<YYMMDD>.uds`. The CLI command, its switch and right and the
transfer (DIDADIT / AutoBIN) are DEV-CLI's and DEV-FileTransfer's; they call:

    build_file(db, sender, now, since_ts=0) -> (data, records, truncated)   the file (UDS1 FILE, unsigned)
    file_name(sender, now)                                                 '<BBS>_udb_<YYMMDD>.uds'
    GATE.begin(call, now) -> '' | error key  /  GATE.end(call)              one fetch per call and day, 2 at once
    set_private(db, call, on) -> '' | 'none' | 'save'                      UDB PRIVAT: never in a file again
    read_file(data, link_call) -> uds1.Message                             receiving PoPT: checks it, UDSError
    hub.file_review(msg, link_call)                                        -> preview, rank cap C

Privacy (6): only fields whose source is the person (U), the sysop (M) or WP (W); never e-mail / info (they have no
code here), never the station type SYSOP, never an entry that objected (udb_private). Tk-free.
"""
import threading
import time

from cfg.logger_config import logger
from UserDB import userdb_meta as udb_meta
from UserDB.sync import merge, uds1

FILE_SOURCES = frozenset('UMW')
FETCHES_AT_ONCE = 2
RUN_MAX_S = 1800                # a fetch that never ended frees its slot after 30 min
E_DAY = 'udb_day'               # this call fetched today already
E_BUSY = 'udb_busy'             # FETCHES_AT_ONCE running
_EXPORT_ALL = 10 ** 6


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def file_name(sender, now) -> str:
    return f"{_base(sender)}_udb_{time.strftime('%y%m%d', time.gmtime(int(now)))}.uds"


def set_private(db, call, on: bool) -> str:
    """ UDB PRIVAT on the base call's entry (never makes one). '' = done; 'none' = no entry; 'save' = ON is in
        effect in this run but the user DB could not be written: the caller tells the user it is NOT kept
        (SECURITY-334 SOLL 2: an objection is a withdrawal and is saved at once, not with the next autosave) """
    ent = db.get_entry(_base(call), add_new=False)
    if ent is None:
        return 'none'
    ent.udb_private = bool(on)
    if on:
        try:
            ok = db.save_data() is not False
        except Exception as ex:                 # a save that raises is a failed save
            logger.error(f"User-DB: UDB PRIVAT not saved ({type(ex).__name__})")
            ok = False
        if not ok:
            return 'save'
    return ''


def _records(db, since_ts: int) -> list:
    rows, _more, _rev = db.export_changes(0, _EXPORT_ALL)
    out = []
    for call, _rev, fields in rows:
        ent = db.get_entry(call, add_new=False)
        base = db.get_entry(_base(call), add_new=False)
        if getattr(ent, 'udb_private', False) is True or getattr(base, 'udb_private', False) is True:
            continue
        keep = tuple(uds1.Field(key, value, ts, src, hops, origin)
                     for key, (value, ts, src, origin, hops) in sorted(fields.items())
                     if key in uds1.KEYS and src in FILE_SOURCES and value and ts >= since_ts
                     and key not in udb_meta.NOT_RELAYED                      # PRIO 122 S2: never in UDB GET
                     and not (key == 'typ' and value in merge.LOCAL_TYPS))
        if keep:
            out.append(uds1.Record(call, keep))
    # newest first, so a cut (too many records / too large) drops the oldest
    out.sort(key=lambda r: max(f.ts for f in r.fields), reverse=True)
    return out


def build_file(db, sender, now, since_ts: int = 0):
    """ (data, records in it, truncated): UDS1 FILE of the public fields (FILE_SOURCES) changed at or after
        since_ts, at most FILE_MAX_RECORDS and FILE_MAX_WIRE bytes (newest kept, m=1 when cut). Unsigned (2.5). """
    sender = str(sender or '').strip().upper()
    if not uds1.valid_call(sender):
        raise uds1.UDSError('header')
    records = _records(db, int(since_ts or 0))
    truncated = len(records) > uds1.FILE_MAX_RECORDS
    records = records[:uds1.FILE_MAX_RECORDS]

    def make(n, cut):
        return uds1.encode('FILE', sender, int(now), {'m': '1'} if cut else {}, records[:n])
    data = make(len(records), truncated)
    if len(data) <= uds1.FILE_MAX_WIRE:
        return data, len(records), truncated
    low, high = 0, len(records)              # largest n whose file fits
    while low < high:
        mid = (low + high + 1) // 2
        if len(make(mid, True)) <= uds1.FILE_MAX_WIRE:
            low = mid
        else:
            high = mid - 1
    return make(low, True), low, True


def read_file(data, link_call) -> uds1.Message:
    """ a received UDS1 FILE: decoded with the file limits; the header call must be the call of the connection the
        file came over (5.3) - else UDSError('header') """
    msg = uds1.decode(data)
    if msg.kind != 'FILE':
        raise uds1.UDSError('header')
    if not link_call or _base(msg.sender) != _base(link_call):
        raise uds1.UDSError('header')
    return msg


class FetchGate:
    """ UDB GET limits (5.1): one fetch per base call and UTC day, at most FETCHES_AT_ONCE at the same time
        (memory only: a restart forgets the day - harmless, the right UDB and the switch still apply) """

    def __init__(self):
        self._lock = threading.Lock()
        self._day = {}
        self._running = {}                  # base call -> start; a fetch without end() frees itself (RUN_MAX_S)

    def begin(self, call, now) -> str:
        base, day = _base(call), int(now) // 86400
        with self._lock:
            # FILETRANSFER>KOORDINATION-131: end_connection can drop the transfer without ft_end -> no end()
            self._running = {k: t for k, t in self._running.items() if 0 <= now - t < RUN_MAX_S}
            if self._day.get(base) == day:
                return E_DAY
            if len(self._running) >= FETCHES_AT_ONCE:
                return E_BUSY
            self._running[base] = now
            self._day = {k: v for k, v in self._day.items() if v == day}
            self._day[base] = day
        return ''

    def end(self, call):
        with self._lock:
            self._running.pop(_base(call), None)


GATE = FetchGate()
