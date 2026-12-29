"""UDS1 delta, preview and apply (A3 S1), doc/protokolle/userdb_sync.md sections 3 and 5.2.

    export_delta(db, since)         -> records for a DATA answer (+ more, rev_to)
    preview(db, msg, ...)           -> one Item per field: what would happen; changes nothing
    apply(db, items, selected)      -> writes the chosen items through UserDB.update() (rank rule checked again)

Tk-free. The receiver never trusts the sender: every value goes through userdb_meta.check_value, every call through
the AX.25 check, sources are capped to the partner's rank cap, a foreign M never becomes M here.
"""
from typing import Iterable, List, NamedTuple, Optional, Set, Tuple

from UserDB import userdb_meta as udb_meta
from UserDB.sync import axip_pub
from UserDB.sync import uds1

DEFAULT_CAP = 'W'               # rank cap of a partner (sketch N3)
FILE_CAP = 'C'                  # case (b): file of a BBS
UNKNOWN_FILE_CAP = 'I'          # case (b): file without known origin
MAX_NEW = 500                   # new entries per sync
FUTURE_SLACK = 600              # times more than 10 minutes ahead are set to now (rule 7, decided 2026-12-22)
MIN_TS = 1577836800             # 2020-01-01: older times are set to this (they could not be sent on, TESTWACHE>USERDB-1)
LOCAL_TYPS = frozenset(('SYSOP',))  # local key in STATION_TYPS: never sent, never taken (SECURITY>USERDB-3 SOLL-1)

# Item.action
NEW = 'new'                     # field empty here, value comes in
REPLACE = 'replace'             # value here, the incoming one wins
CLEAR = 'clear'                 # originator cleared it, ours is from the same origin
SAME = 'same'                   # nothing to do (same value, no better source)
TOMB = 'tomb'                   # field empty here too: the winning clearing is kept and passed on (rule 5a, 2.2)
LOSE = 'lose'                   # the value here wins by the rank rule
INVALID = 'invalid'             # value or call refused by the checks
CHECK = 'check'                 # home BBS of a local user: check list, never applied directly (rule 6)
LIMIT = 'limit'                 # would make a new entry over MAX_NEW
APPLY_ACTIONS = (NEW, REPLACE, CLEAR, TOMB)


class Item(NamedTuple):
    call: str
    key: str
    value: str
    ts: int
    src: str                    # already capped
    origin: str                 # '' = this station
    hops: int
    old_value: str
    old_src: str
    action: str
    new_entry: bool = False


def _base(call) -> str:
    return str(call or '').upper().split('-', 1)[0]


def _sendable(key: str, value):
    """ the value as a partner takes it (udb_meta.check_value, as preview does): cut to the field limit, None if
        it is refused there (a too long address or link, NEVER_CUT). '' stays '' (tombstone). Old entries may hold
        longer values than the limits of today - sent as they are one record could pass the 2048 B of a frame on
        the line, and every fetch would end with NAK size at the same place (KOORDINATION 26.12., F6) """
    if value == '':
        return ''
    return udb_meta.check_value(key, value)


def _not_relayed_ok(key: str, call: str, origin: str, own: Set[str]) -> bool:
    """ PRIO 122 S2: a NOT_RELAYED field (A) goes out only in the own record, recorded here (origin '') """
    if key not in udb_meta.NOT_RELAYED:
        return True
    if key == G_KEY:
        return False            # S3a: G only from the own observation (g_rows), never what a partner reported
    return not origin and _base(call) in own


G_KEY = 'heard_reported'


def g_takes(record_call: str, sender: str, origin: str, hops: int) -> bool:
    """ receiver (binding, SECURITY>USERDB-56): G only as the sender's own observation - origin the sender,
        first hop - and never in the sender's own record (an own call is no infrastructure) """
    base = _base(sender)
    if not base or _base(record_call) == base:
        return False
    if origin and _base(origin) != base:
        return False
    return int(hops or 0) == 0


def export_delta(db, since: int, limit: int = uds1.MAX_RECORDS, skip_origin: str = '', own_calls=(), g_rows=None) \
        -> Tuple[List[uds1.Record], bool, int]:
    """ Records of all entries changed after since (local origin '' stays '': the codec writes the sender).
        skip_origin: fields that came from this station (its base call) are left out - it has them already, no
        echo back to the partner (interop TEST02/03, B3). own_calls: the station's calls - field A only in their
        records (PRIO 122 S2); without them A never goes out """
    rows, more, rev_to = db.export_changes(since, limit)
    skip = _base(skip_origin)
    own = {_base(c) for c in own_calls or () if c}
    records = []
    for call, _rev, fields in rows:
        out = tuple(uds1.Field(key, _sendable(key, value), ts, src, hops, origin)
                    for key, (value, ts, src, origin, hops) in sorted(fields.items())
                    if key in uds1.KEYS and not (key == 'typ' and value in LOCAL_TYPS)
                    and _not_relayed_ok(key, call, origin, own)
                    and not (skip and origin and _base(origin) == skip) and _sendable(key, value) is not None)
        if out:
            records.append(uds1.Record(call, out))
    if g_rows is not None:
        add_g(records, g_rows, own, limit)
    return records, more, rev_to


def add_g(records: list, g_rows: list, own: Set[str], limit: int = uds1.MAX_RECORDS) -> list:
    """ S3a: append G (call, 'YYMMDD') of the own observation - src M, hops 0, origin '' (the codec writes the
        sender); to the call's record if it is in the answer, else a record of its own, never past limit and
        never for an own call. Returns the (call, day) that went in; the caller sends the rest next time. """
    taken = []
    index = {r.call: i for i, r in enumerate(records)}
    for call, day in g_rows:
        if not own or _base(call) in own or not uds1.valid_call(call):
            continue
        ts = _day_ts(day)
        if ts is None:
            continue
        field = uds1.Field(G_KEY, day, ts, 'M', 0, '')
        if call in index:
            rec = records[index[call]]
            records[index[call]] = uds1.Record(call, tuple(f for f in rec.fields if f.key != G_KEY) + (field,))
        elif len(records) < limit:
            index[call] = len(records)
            records.append(uds1.Record(call, (field,)))
        else:
            continue
        taken.append((call, day))
    return taken


def _day_ts(day: str):
    import calendar
    import datetime
    try:
        return calendar.timegm(datetime.datetime.strptime(str(day), '%y%m%d').timetuple())
    except ValueError:
        return None


def effective_cap(cap: Optional[str]) -> str:
    """ Never above U: a foreign M is no sysop decision here. Unknown = default. """
    if not isinstance(cap, str) or cap not in udb_meta.RANKS:
        return DEFAULT_CAP
    return 'U' if cap == 'M' else cap


def _bbs_base(address: str) -> str:
    """ 'MD1ABC@MD1BBS.#AA.DEU.EU' or 'MD1BBS.#AA.DEU.EU' -> 'MD1BBS' """
    host = address.rsplit('@', 1)[-1]
    return host.split('.', 1)[0].split('-', 1)[0].upper()


def preview(db, msg: uds1.Message, own_calls: Iterable[str] = (), cap: Optional[str] = DEFAULT_CAP,
            now: Optional[int] = None, dropped: Optional[list] = None) -> List[Item]:
    """ What applying msg would change, field by field. own_calls: base calls of this station (values that
        come back from us get origin '', home BBS pointing to us go to the check list). Fields of an entry of
        the own station (own base calls with any SSID) are left out before anything else: a partner never
        changes them, not even through the preview (KOORDINATION MUSS, interop F3); their number is appended to
        dropped (the caller audits it). """
    now = udb_meta.now() if now is None else int(now)
    cap = effective_cap(cap)
    own: Set[str] = {str(c).upper().split('-', 1)[0] for c in own_calls if c}
    me = tie_call(own_calls)
    items: List[Item] = []
    new_bases: Set[str] = set()
    for record in msg.records:
        if _base(record.call) in own:
            if dropped is not None:
                dropped.append(len(record.fields))
            continue
        for f in record.fields:
            ts = min(int(f.ts), now) if int(f.ts) > now + FUTURE_SLACK else max(int(f.ts), MIN_TS)
            src = udb_meta.capped(f.src if f.src in udb_meta.RANKS else 'I', cap)
            origin = (f.origin or msg.sender).upper()
            origin = '' if origin.split('-', 1)[0] in own else origin[:udb_meta.ORIGIN_MAX]
            hops = min(int(f.hops) + 1, uds1.MAX_HOPS)
            if f.key not in udb_meta.FIELDS or not uds1.valid_call(record.call):
                items.append(Item(record.call, f.key, f.value, ts, src, origin, hops, '', '', INVALID))
                continue
            value = udb_meta.check_value(f.key, f.value)
            if f.key == 'typ' and value in LOCAL_TYPS:
                value = None
            if f.key == G_KEY:
                if not g_takes(record.call, msg.sender, f.origin, f.hops):
                    value = None        # PRIO 122 S3a: G only the sender's own observation, first hop
            elif f.key in udb_meta.NOT_RELAYED and not axip_pub.takes(record.call, msg.sender, f.origin, f.hops):
                value = None            # PRIO 122 S2: A only from the sender's own record, first hop
            old_value, cur, exists = db.peek_field(record.call, f.key)
            old_value = old_value if isinstance(old_value, str) else str(old_value)
            old_src = cur[1] if cur else ''
            if value is None:
                items.append(Item(record.call, f.key, f.value, ts, src, origin, hops, old_value, old_src, INVALID))
                continue
            if value == '' and origin == '':
                # 'cleared at your own station' from outside: we cleared nothing (else it is empty here). Rule 5
                # would let any partner clear our own values, even a self entry (U), by naming our call as origin.
                action = LOSE if old_value else SAME
            else:
                action = _decide(cur, old_value, value, src, ts, origin, me)
            new_entry = False
            if action == TOMB and not exists:
                action = SAME           # no new entry only to hold a clearing
            if action in APPLY_ACTIONS and not exists:
                base = record.call.split('-', 1)[0] if f.key in udb_meta.PERSONAL_KEYS else record.call
                new_entry = True
                if base not in new_bases and len(new_bases) >= MAX_NEW:
                    action = LIMIT
                else:
                    new_bases.add(base)
            if action in (REPLACE, CLEAR) and f.key == 'home_bbs' and old_value \
                    and _bbs_base(old_value) in own and _bbs_base(value or '') not in own:
                action = CHECK
            items.append(Item(record.call, f.key, value, ts, src, origin, hops, old_value, old_src, action,
                              new_entry))
    return items


def tie_call(own_calls) -> str:
    """ the call our origin '' stands for in a tie (userdb_meta.wins): the first own base call """
    for c in own_calls or ():
        if c:
            return str(c).upper().split('-', 1)[0]
    return ''


def _decide(cur, old_value: str, value: str, src: str, ts: int, origin: str, me: str = '') -> str:
    if value == '':
        if not old_value:
            return TOMB if udb_meta.keeps_tombstone(cur, src, ts, origin) else SAME
        return CLEAR if udb_meta.wins(cur, src, ts, origin, True, me) else LOSE
    if value == old_value:
        return SAME             # the same value is no action, also from a better source (interop B2)
    if not old_value:
        # a tombstone here (rule 5a) keeps an old value of the cleared origin out
        return NEW if udb_meta.wins(cur, src, ts, origin, False, me) else LOSE
    return REPLACE if udb_meta.wins(cur, src, ts, origin, False, me) else LOSE


def apply(db, items: Iterable[Item], selected: Optional[Iterable[int]] = None, own_calls: Iterable[str] = ()) -> int:
    """ Write the items with an apply action (all, or the indexes in selected). update() checks the rank rule
        again, so a preview that got old in the meantime cannot overwrite newer values. Returns fields changed. """
    items = list(items)
    chosen = range(len(items)) if selected is None else sorted(set(i for i in selected if 0 <= i < len(items)))
    changed = 0
    me = tie_call(own_calls)
    own = {_base(c) for c in own_calls or () if c}
    for i in chosen:
        it = items[i]
        if it.action not in APPLY_ACTIONS or _base(it.call) in own:
            continue                # an entry of the own station never (F3; preview leaves them out already)
        done = db.update(it.call, {it.key: it.value}, it.src, ts=it.ts, origin=it.origin, hops=it.hops,
                         create=it.new_entry, keep_tombstone=it.action == TOMB, own=me)
        changed += len(done)
    return changed


def summary(items: Iterable[Item]) -> dict:
    """ Counts per action (for logs and the preview header; no calls, no values). """
    out: dict = {}
    for it in items:
        out[it.action] = out.get(it.action, 0) + 1
    return out
