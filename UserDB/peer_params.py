"""
Peer parameters, estimated passively (R43): record format, merge, confidence and the read/display API.

Specification: doc/protokolle/AX25_GEGENSTATION_PARAMETER.md (sections 2, 4, 6, 7). Roles: DEV-AX25 measures
in the core (ax25/ax25_l3/peer_params.py) and hands one record per finished link to PeerParamsStore.put_link();
DEV-DB owns the table (db methods below); this module is the single place of the record semantics, so the
writer, the courtesy (AX25_RNR_HOEFLICHKEIT.md 3.4a) and the display read the same thing.

Record (a plain dict, JSON-safe):
    ver 1, call (with SSID), port (port id), first_seen, last_seen (wall time, Unix s), links (count)
    samples: {param: [[value, weight, ts, link], ...]}   param in PARAMS, ring of RING_LEN (newest last)
        weight 1.0, or 0.5 for a sample with queue time in it (no TX confirmation, spec 4)
        link   number of the link inside this record that gave the sample (0 .. links-1)
    maxframe_min, paclen_min (highest seen, lower bounds), modulo (8/128/None), dama (True/False/None),
    xid (dict of decode_xid_info(), {} = none), sw (text <= SW_MAX)

A link record (from the core) has links=1 and link number 0 in every sample; merge_records() moves it behind the
links already stored. A part record of a link already written (next_part(), every 10 min on a long link) has
links=0: its samples go to the last link counted, so a link is never counted twice. Derived values (med, lo, hi, n, last, adaptive, level) are never stored as truth: they
are computed from the ring, so a merge can never leave them stale.

DB methods of DEV-DB (sql_db/db_peer_params.py; rows are dicts, see record_to_row / row_to_record):
    peer_params_get(call, port=None) -> list of rows (all ports when port is None), [] / None (DB off)
    peer_params_put(rows) -> rows written or None; one transaction; enforces the limit (evicts oldest last_seen)
    peer_params_update(call, port, fn) -> fn(old row or None) -> new row, read and write in ONE transaction
        (two links of the same peer ending at once lose nothing); put_link() uses it when the DB has it
    peer_params_delete(call, port=None) -> rows deleted or None
Thread safety: PeerParamsStore keeps no state of its own; it relies on the DB methods, which lock themselves.
No Tk, no I/O at import. Never raises on broken stored data: such a record is ignored (spec 7).
"""
import json
import math
import time

from cfg.logger_config import logger

RECORD_VER = 1
RING_LEN = 32
SW_MAX = 40
PARAMS = ('t1', 'resp', 't3', 'n2')
# plausible ranges, spec 3.7 (inclusive)
RANGES = {'t1': (0.5, 300.0), 'resp': (0.0, 30.0), 't3': (10.0, 3600.0), 'n2': (1, 50)}
PACLEN_RANGE = (1, 4096)
MAXFRAME_RANGE = {8: (1, 7), 128: (1, 127)}
AGE_DOWNGRADE_S = 180 * 86400   # spec 4: older than 180 days -> one level down
ADAPTIVE_MIN_SAMPLES = 8
ADAPTIVE_RATIO = 2.0

LEVEL_UNKNOWN = 'unknown'
LEVEL_WEAK = 'weak'
LEVEL_USABLE = 'usable'
LEVEL_SURE = 'sure'
LEVELS = (LEVEL_UNKNOWN, LEVEL_WEAK, LEVEL_USABLE, LEVEL_SURE)

# XID keys (ax25_xid.decode_xid_info) that answer one of our parameters, with the conversion to our unit
_XID_PARAM = {'t1': ('t1_ms', lambda v: v / 1000.0), 'n2': ('n2', lambda v: v)}
_XID_BOUND = {'paclen_min': 'n1_rx', 'maxframe_min': 'k_rx'}


def _num(value):
    """ float of a finite number, else None (bool is no number here) """
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _int(value):
    out = _num(value)
    return None if out is None else int(out)


def empty_record(call: str, port, now=None) -> dict:
    now = int(time.time() if now is None else now)
    return {'ver': RECORD_VER, 'call': str(call or '').upper(), 'port': _int(port) if port is not None else -1,
            'first_seen': now, 'last_seen': now, 'links': 0, 'samples': {p: [] for p in PARAMS},
            'maxframe_min': None, 'paclen_min': None, 'modulo': None, 'dama': None, 'xid': {}, 'sw': ''}


def in_range(param: str, value) -> bool:
    lo_hi = RANGES.get(param)
    value = _num(value)
    return lo_hi is not None and value is not None and lo_hi[0] <= value <= lo_hi[1]


def _clean_samples(param, samples, links):
    """ kept samples of one parameter: well formed, in range, link inside 0 .. links-1 (else 0) """
    out = []
    for smp in samples or ():
        if not isinstance(smp, (list, tuple)) or len(smp) < 3:
            continue
        value, weight, ts = _num(smp[0]), _num(smp[1]), _num(smp[2])
        link = _int(smp[3]) if len(smp) > 3 else 0
        if value is None or ts is None or not in_range(param, value):
            continue
        weight = 0.5 if weight is not None and weight < 1.0 else 1.0
        if link is None or not 0 <= link < max(1, links):
            link = 0
        out.append([value, weight, int(ts), link])
    return out


def normalize(rec) -> dict:
    """ a valid record of version 1 from stored or handed-over data, or None (unknown version, no key) """
    if not isinstance(rec, dict) or rec.get('ver') != RECORD_VER or not rec.get('call'):
        return None
    port = _int(rec.get('port'))
    out = empty_record(rec['call'], -1 if port is None else port)
    out['first_seen'] = _int(rec.get('first_seen')) or out['first_seen']
    out['last_seen'] = max(out['first_seen'], _int(rec.get('last_seen')) or out['first_seen'])
    out['links'] = max(0, _int(rec.get('links')) or 0)
    samples = rec.get('samples') if isinstance(rec.get('samples'), dict) else {}
    for p in PARAMS:
        out['samples'][p] = _clean_samples(p, samples.get(p), out['links'])[-RING_LEN:]
    modulo = _int(rec.get('modulo'))
    out['modulo'] = modulo if modulo in (8, 128) else None
    paclen = _int(rec.get('paclen_min'))
    out['paclen_min'] = paclen if paclen is not None and PACLEN_RANGE[0] <= paclen <= PACLEN_RANGE[1] else None
    maxframe = _int(rec.get('maxframe_min'))
    mf_lo, mf_hi = MAXFRAME_RANGE.get(out['modulo'] or 128)
    out['maxframe_min'] = maxframe if maxframe is not None and mf_lo <= maxframe <= mf_hi else None
    dama = rec.get('dama')
    out['dama'] = dama if isinstance(dama, bool) else None
    xid = rec.get('xid')
    out['xid'] = {k: v for k, v in xid.items() if k != 'unknown' and isinstance(v, (bool, int, float))} \
        if isinstance(xid, dict) else {}
    out['sw'] = str(rec.get('sw') or '')[:SW_MAX]
    return out


def merge_records(old, new) -> dict:
    """
    Stored record + record of one or more new links (same call and port) -> merged record (spec 7: samples
    appended, ring of 32). The link numbers of `new` are moved behind those of `old`. A broken side is
    dropped; both broken -> None.
    """
    old, new = normalize(old), normalize(new)
    if old is None or new is None:
        return old or new
    out = normalize(old)
    out['first_seen'] = min(old['first_seen'], new['first_seen'])
    out['last_seen'] = max(old['last_seen'], new['last_seen'])
    out['links'] = old['links'] + new['links']
    # a part record (links 0) continues the last link counted; a link record comes after the stored ones
    shift = old['links'] if new['links'] else max(0, old['links'] - 1)
    for p in PARAMS:
        moved = [[v, w, ts, min(link + shift, max(0, out['links'] - 1))] for v, w, ts, link in new['samples'][p]]
        out['samples'][p] = sorted(old['samples'][p] + moved, key=lambda s: s[2])[-RING_LEN:]
    for key in ('maxframe_min', 'paclen_min'):
        values = [v for v in (old[key], new[key]) if v is not None]
        out[key] = max(values) if values else None
    for key in ('modulo', 'dama'):
        if new[key] is not None:
            out[key] = new[key]
    if new['xid']:
        out['xid'] = dict(new['xid'])
    if new['sw']:
        out['sw'] = new['sw']
    return out


def next_part(rec) -> dict:
    """ record to go on measuring after a part of a link was written (spec 5, every 10 min): same call and port,
        links 0 and no samples (they are stored), bounds and identifiers kept. None for a broken record. """
    rec = normalize(rec)
    if rec is None:
        return None
    part = empty_record(rec['call'], rec['port'], now=rec['last_seen'])
    for key in ('maxframe_min', 'paclen_min', 'modulo', 'dama', 'sw'):
        part[key] = rec[key]
    part['xid'] = dict(rec['xid'])
    return part


def _percentile(sorted_values, frac):
    """ nearest rank on sorted values """
    idx = min(len(sorted_values) - 1, max(0, int(math.ceil(frac * len(sorted_values))) - 1))
    return sorted_values[idx]


def _median(sorted_values):
    k = len(sorted_values)
    mid = k // 2
    return sorted_values[mid] if k % 2 else (sorted_values[mid - 1] + sorted_values[mid]) / 2.0


def _ratio(lo, hi):
    if hi <= 0:
        return 1.0
    return hi / lo if lo > 0 else math.inf


def param_stats(rec, param) -> dict:
    """ {'med', 'lo', 'hi', 'n', 'count', 'links', 'last', 'all_marked'} of the kept samples, or None """
    samples = (rec or {}).get('samples', {}).get(param) or []
    if not samples:
        return None
    values = sorted(s[0] for s in samples)
    return {'med': _median(values), 'lo': _percentile(values, 0.1), 'hi': _percentile(values, 0.9),
            'n': sum(s[1] for s in samples), 'count': len(samples), 'links': len({s[3] for s in samples}),
            'last': max(s[2] for s in samples), 'all_marked': all(s[1] < 1.0 for s in samples)}


def t1_adaptive(rec) -> bool:
    """ spec 3.1: hi / lo > 2 over at least 8 samples """
    st = param_stats(rec, 't1')
    return bool(st and st['count'] >= ADAPTIVE_MIN_SAMPLES and _ratio(st['lo'], st['hi']) > ADAPTIVE_RATIO)


def xid_value(rec, param):
    """ value the peer gave by XID for a parameter (t1 in s, n2, paclen_min, maxframe_min), else None """
    xid = (rec or {}).get('xid') or {}
    if param in _XID_PARAM:
        key, conv = _XID_PARAM[param]
        value = _num(xid.get(key))
        return None if value is None else conv(value)
    if param in _XID_BOUND:
        return _int(xid.get(_XID_BOUND[param]))
    return None


def level(rec, param, now=None) -> str:
    """ confidence of a timer parameter, spec 4 (XID -> sure; ageing one level down after 180 days) """
    if xid_value(rec, param) is not None:
        return LEVEL_SURE
    st = param_stats(rec, param)
    if st is None:
        return LEVEL_UNKNOWN
    ratio = _ratio(st['lo'], st['hi'])
    if st['all_marked']:
        lvl = LEVEL_WEAK
    elif st['n'] >= 8 and st['links'] >= 3 and ratio <= 1.5:
        lvl = LEVEL_SURE
    elif st['n'] >= 3 and st['links'] >= 2 and ratio <= 3:
        lvl = LEVEL_USABLE
    else:
        lvl = LEVEL_WEAK
    now = time.time() if now is None else now
    if now - st['last'] > AGE_DOWNGRADE_S and lvl in (LEVEL_SURE, LEVEL_USABLE):
        lvl = LEVELS[LEVELS.index(lvl) - 1]
    return lvl


def level_at_least(lvl: str, minimum: str) -> bool:
    return lvl in LEVELS and LEVELS.index(lvl) >= LEVELS.index(minimum)


def value(rec, param, now=None) -> dict:
    """
    Display/usage value of one parameter:
        {'param', 'value', 'level', 'source' ('xid' | 'estimate' | 'bound' | None), 'lower_bound' (bool),
         'estimate' (median, also when XID wins, for comparison), 'lo', 'hi', 'n', 'last', 'adaptive'}
    value None = unknown. Timer values in seconds.
    """
    out = {'param': param, 'value': None, 'level': LEVEL_UNKNOWN, 'source': None, 'lower_bound': False,
           'estimate': None, 'lo': None, 'hi': None, 'n': 0, 'last': None, 'adaptive': False}
    if rec is None:
        return out
    if param in _XID_BOUND:
        xid = xid_value(rec, param)
        if xid is not None:
            out.update(value=xid, level=LEVEL_SURE, source='xid', estimate=rec.get(param))
        elif rec.get(param) is not None:
            out.update(value=rec[param], level=LEVEL_WEAK, source='bound', lower_bound=True,
                       estimate=rec[param])
        return out
    st = param_stats(rec, param)
    if st:
        out.update(estimate=st['med'], lo=st['lo'], hi=st['hi'], n=st['n'], last=st['last'])
    out['adaptive'] = param == 't1' and t1_adaptive(rec)
    out['level'] = level(rec, param, now)
    xid = xid_value(rec, param)
    if xid is not None:
        out.update(value=xid, source='xid')
    elif st:
        out.update(value=st['med'], source='estimate')
    return out


def display_rows(rec, now=None) -> list:
    """ all fields of a record for station info (GUI, node CLI): list of value() dicts, then the plain ones
        {'param': 'modulo'|'dama'|'sw'|'links'|'first_seen'|'last_seen', 'value': ...}. Strings: caller. """
    if rec is None:
        return []
    rows = [value(rec, p, now) for p in PARAMS + ('maxframe_min', 'paclen_min')]
    modulo = (rec.get('xid') or {}).get('modulo') or rec.get('modulo')
    for key, val in (('modulo', modulo), ('dama', rec.get('dama')), ('sw', rec.get('sw') or None),
                     ('links', rec.get('links')), ('first_seen', rec.get('first_seen')),
                     ('last_seen', rec.get('last_seen'))):
        rows.append({'param': key, 'value': val})
    return rows


# ---- DB rows -----------------------------------------------------------------------------------------------
ROW_COLUMNS = ('callsign', 'port_id', 'ver', 'first_seen', 'last_seen', 'links', 't1_med', 'resp_med', 't3_med',
               'n2_med', 'maxframe_min', 'paclen_min', 'modulo', 'dama', 'sw', 'data')


def record_to_row(rec) -> dict:
    """ record -> table row; the summary columns are for queries and lists, `data` (JSON) is the truth """
    rec = normalize(rec)
    if rec is None:
        return None
    row = {'callsign': rec['call'], 'port_id': rec['port'], 'ver': RECORD_VER, 'first_seen': rec['first_seen'],
           'last_seen': rec['last_seen'], 'links': rec['links'], 'maxframe_min': rec['maxframe_min'],
           'paclen_min': rec['paclen_min'], 'modulo': rec['modulo'],
           'dama': None if rec['dama'] is None else int(rec['dama']), 'sw': rec['sw'] or None}
    for p in PARAMS:
        st = param_stats(rec, p)
        row[f'{p}_med'] = None if st is None else st['med']
    row['data'] = json.dumps({'samples': rec['samples'], 'xid': rec['xid']}, separators=(',', ':'))
    return row


def row_to_record(row) -> dict:
    """ table row -> record, None when broken or of an unknown version (spec 7: ignored and rebuilt) """
    if not isinstance(row, dict):
        return None
    try:
        data = json.loads(row.get('data') or '{}')
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    dama = row.get('dama')
    return normalize({'ver': _int(row.get('ver')), 'call': row.get('callsign'), 'port': row.get('port_id'),
                      'first_seen': row.get('first_seen'), 'last_seen': row.get('last_seen'),
                      'links': row.get('links'), 'samples': data.get('samples'), 'xid': data.get('xid'),
                      'maxframe_min': row.get('maxframe_min'), 'paclen_min': row.get('paclen_min'),
                      'modulo': row.get('modulo'), 'dama': None if dama is None else bool(dama),
                      'sw': row.get('sw')})


class PeerParamsStore:
    """
    Read/display API over the DB (DEV-DB table). `db` is the PoPT DB object or anything with the three
    peer_params_* methods; None or a DB without them -> every read gives None, every write None.
    Not for the port thread: the core collects per link and writes bundled (spec 5).
    """

    def __init__(self, db, max_rows=None):
        """ max_rows: limit of the table (setting peer_params_max, DEV-Config), an int or a function that
            returns it (read at every write, so a changed setting counts at once); None or not a number >= 1
            -> the DB default (5000) """
        self._db = db
        self._max_rows = max_rows

    def max_rows(self):
        value = self._max_rows
        if callable(value):
            try:
                value = value()
            except Exception as ex:     # noqa: a broken setting must not stop the write
                logger.warning(f'peer_params: peer_params_max not readable: {ex!r}')
                return None
        value = _int(value)
        return value if value is not None and value >= 1 else None

    def close(self):
        """ End of PoPT (shutdown step 'peer_params', before the DB closes): later reads give None, writes are
            dropped - a link ending during the exit never writes into a closing DB. The store keeps no data of
            its own, so nothing is lost here. """
        self._db = None

    @property
    def closed(self) -> bool:
        return self._db is None

    def _call(self, name, *args, **kwargs):
        fnc = getattr(self._db, name, None)
        if fnc is None:
            return None
        try:
            return fnc(*args, **kwargs)
        except Exception as ex:     # noqa: a DB error must not reach the link or the GUI
            logger.warning(f'peer_params: {name}: {ex}')
            return None

    def available(self) -> bool:
        return all(callable(getattr(self._db, n, None))
                   for n in ('peer_params_get', 'peer_params_put', 'peer_params_delete'))

    def get(self, call: str, port) -> dict:
        """ record of call (with SSID) on port id, None when unknown or broken """
        rows = self._call('peer_params_get', str(call or '').upper(), port) or []
        for row in rows:
            rec = row_to_record(row)
            if rec is not None and rec['port'] == _int(port):
                return rec
        return None

    def get_all_ports(self, call: str) -> list:
        """ records of call on every port, newest first """
        recs = [row_to_record(r) for r in self._call('peer_params_get', str(call or '').upper(), None) or []]
        return sorted((r for r in recs if r is not None), key=lambda r: -r['last_seen'])

    def put_link(self, link_rec) -> dict:
        """ merge a finished link's record into the stored one and write it; returns the merged record or None """
        link_rec = normalize(link_rec)
        if link_rec is None:
            return None
        limit = self.max_rows()
        kw = {} if limit is None else {'max_rows': limit}
        if callable(getattr(self._db, 'peer_params_update', None)):
            done = []

            def _merge(old_row):
                old = row_to_record(old_row) if old_row else None
                if old is not None and old['port'] != link_rec['port']:
                    old = None
                done.append(merge_records(old, link_rec))
                return record_to_row(done[-1])
            if self._call('peer_params_update', link_rec['call'], link_rec['port'], _merge, **kw) is None \
                    or not done:
                return None
            return done[-1]
        merged = merge_records(self.get(link_rec['call'], link_rec['port']), link_rec)
        if self._call('peer_params_put', [record_to_row(merged)], **kw) is None:
            return None
        return merged

    def delete(self, call: str, port=None):
        """ station info 'delete' (spec 5): one port or all ports of call """
        return self._call('peer_params_delete', str(call or '').upper(), port)

    def courtesy_t3(self, call: str, port, now=None):
        """ peer T3 for the RNR courtesy (AX25_RNR_HOEFLICHKEIT.md 3.4a): median, only with confidence usable or
            better, else None. The caller keeps 'never below our own T3'. """
        val = value(self.get(call, port), 't3', now)
        return val['value'] if val['value'] is not None and level_at_least(val['level'], LEVEL_USABLE) else None


# ---------------------------------------------------------------- runtime (KOORDINATION, R43)
def max_rows_from_cfg():
    """ setting db_maint_cfg.peer_params_max (page 'Database', DEV-DB/DEV-Config); None = DB default (5000).
        Read at every write, so a change counts at once. """
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_db_maint_cfg().get('peer_params_max')


def start_peer_params(handler, shutdown=None):
    """ Core start: the store over the PoPT DB (handler.get_database()) with the limit of the settings; with a
        shutdown coordinator, the step 'peer_params' closes it at the end of PoPT. Never raises: None on error. """
    try:
        store = PeerParamsStore(handler.get_database(), max_rows=max_rows_from_cfg)
    except Exception as ex:     # noqa: never stops the core start
        logger.error(f'peer_params: store not started: {ex!r}')
        return None
    if shutdown is not None:
        try:
            shutdown.register(_shutdown_step(store))
        except Exception as ex:
            logger.warning(f'peer_params: shutdown step not registered: {ex!r}')
    logger.info(f"peer_params: store {'ready' if store.available() else 'without DB methods (reads None)'}")
    return store


def _shutdown_step(store):
    from core.shutdown_steps import ShutdownStep

    class PeerParamsShutdownStep(ShutdownStep):
        name = 'peer_params'

        def begin(self, port_id=None):
            if port_id is None:             # PoPT exit only; a port reinit keeps the store
                store.close()

        def force(self, port_id=None):
            self.begin(port_id)

    return PeerParamsShutdownStep()
