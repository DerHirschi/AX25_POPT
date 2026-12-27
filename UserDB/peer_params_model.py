"""
The record semantics of the peer parameters, pure (split from UserDB/peer_params.py, KOORDINATION>USERDB-72 R58):
record format, merge, ranges, confidence, display values and the DB row conversion. No logging, no I/O, no state -
the GUI (UserDB/peer_params_view.py) imports it without the core (tests/test_import_allowed_pure.py).
UserDB/peer_params.py imports every name back: the writer, the store and the tests keep using peer_params.
Specification: doc/protokolle/AX25_GEGENSTATION_PARAMETER.md (sections 2, 4, 6, 7).
"""
import json
import math
import time

# P99 (DW_EMPFANGSGUETE 5): the reception quality kinds came as further sample lists of the same record. The
# version stays 1: the change only adds keys inside `data`, 2.127.88 and older read such a row and drop the new
# lists (normalize); a version 2 would make them ignore and rebuild every record after a downgrade
RECORD_VER = 1
RING_LEN = 32
SW_MAX = 40
PARAMS = ('t1', 'resp', 't3', 'n2')
# reception quality of the peer as heard by us (Direwolf, P99): audio level 0-999, FEC kind 0 = AX.25 / 1 = FX.25.
# Samples [value, 1.0, ts, link] like PARAMS; they come in part records (links 0) from core/ext_process/rx_quality,
# also for stations heard only in UI frames. Not in PARAMS: no timer, no confidence level, no summary column
RX_PARAMS = ('rx_level', 'rx_fec')
SAMPLE_KINDS = PARAMS + RX_PARAMS
# plausible ranges, spec 3.7 (inclusive)
RANGES = {'t1': (0.5, 300.0), 'resp': (0.0, 30.0), 't3': (10.0, 3600.0), 'n2': (1, 50),
          'rx_level': (0, 999), 'rx_fec': (0, 1)}
_INT_KINDS = ('rx_level', 'rx_fec')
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
            'first_seen': now, 'last_seen': now, 'links': 0, 'samples': {p: [] for p in SAMPLE_KINDS},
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
        if param in _INT_KINDS:
            if value != int(value):
                continue
            value = int(value)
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
    for p in SAMPLE_KINDS:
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
    for p in SAMPLE_KINDS:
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


def rx_part(call: str, port, rx_level=(), rx_fec=(), now=None) -> dict:
    """ P99 (DW_EMPFANGSGUETE 5): part record (links 0, as next_part) with reception samples [(ts, value), ...]
        per kind - for PeerParamsStore.put_link() at most every 10 min per entry and at the end of PoPT. Samples
        out of range or None (FEC unknown) are dropped; None when nothing is left or the call is empty. """
    if not str(call or '').strip():
        return None
    rec = empty_record(call, port, now=now)
    kept = 0
    for kind, samples in (('rx_level', rx_level), ('rx_fec', rx_fec)):
        rows = []
        for smp in samples or ():
            if isinstance(smp, (list, tuple)) and len(smp) >= 2:
                rows.append([smp[1], 1.0, smp[0], 0])
        rec['samples'][kind] = _clean_samples(kind, rows, 0)[-RING_LEN:]
        kept += len(rec['samples'][kind])
    if not kept:
        return None
    stamps = [s[2] for k in RX_PARAMS for s in rec['samples'][k]]
    rec['first_seen'] = min(stamps)
    rec['last_seen'] = max(stamps)
    return normalize(rec)


def rx_stats(rec) -> dict:
    """ derived reception values, never stored: {'rx_level': param_stats() or None, 'rx_fec_share': share of
        FX.25 over the kept FEC samples (0.0 .. 1.0) or None, 'rx_fec_n': number of FEC samples} """
    fec = [s[0] for s in ((rec or {}).get('samples') or {}).get('rx_fec') or ()]
    return {'rx_level': param_stats(rec, 'rx_level'),
            'rx_fec_share': (sum(1 for v in fec if v == 1) / len(fec)) if fec else None,
            'rx_fec_n': len(fec)}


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
