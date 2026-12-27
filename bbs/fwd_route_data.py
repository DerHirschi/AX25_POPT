"""
PRIO 87 route audit: the forward routes of the BBS as one plain dict for the statistics provider
(DEV-Statistik, core/statistics/bbs_routes_provider: bbs.get_fwd_route_data()). Interface agreed in
STATISTIK>BBS-8.

Read only: nothing here writes, neither the DB nor the memory of the BBS. Saving a route is the sysop's step in
the dialog (N146). Called from the statistics hub, never from the Tk thread (two short DB reads: fwdPaths,
fwdNodes). Each section fails on its own (empty, logged throttled); the others stay.

    {
      'ts': now,
      'since_start': epoch of the BBS start | None,
      'own_call': base call of the box,
      'paths':    [{'path': [neighbour, ..., origin], 'dest', 'region', 'hops', 'seen', 'loop'}],
      'nodes':    [{'node', 'address', 'seen'}],
      'partners': {call: {'configured', 'port_id', 'state', 'blocked', 'last_ts', 'last_ok', 'last_good',
                          'errors', 'fail_since', 'runs', 'aborts', 'mails_48h': {'rx', 'tx'}}},
      'queue':    {call: {'open', 'oldest', 'max_try'}},
    }

Memory values (state, mails_48h, queue 'oldest') start again after a restart; since_start tells the reader from
when they count. fail_since, last_good and runs/aborts are kept over a restart since R70 (bbs_speed_store). 'oldest' is the first sight of the entry in the queue since
start, None if not seen yet. Paths: 'path' as stored in fwdPaths (base calls joined by '>', neighbour first, the
origin last); 'loop' is True if the own call is in it.
"""
import logging
import time
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

PATHS_MAX = 5000
NODES_MAX = 2000
HOURS_48 = 48 * 3600
QUEUE_OPEN = ('F', 'S=', 'SW', '$')
MAIL_RX_KEYS = ('mail_pn_rx', 'mail_bl_rx')
MAIL_TX_KEYS = ('mail_pn_tx', 'mail_bl_tx')        # = db_main.FWD_Q_GUI_ACTIVE_FLAGS ('H': the partner holds it)


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode('ascii', 'ignore')
    return '' if value is None else str(value)


def _base(call) -> str:
    return _text(call).strip().upper().split('-')[0]


def _epoch(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        return datetime.strptime(_text(value).strip(), SQL_TIME_FORMAT).timestamp()
    except ValueError:
        return None


def _num(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _section(name: str, fnc, empty):
    try:
        return fnc()
    except Exception as ex:     # noqa: BLE001  fail closed: this section is empty, the others stay
        log_throttled(logger, logging.ERROR, ('bbs_fwd_route_data', name, type(ex).__name__),
                      f'BBS route data: section {name} not available ({type(ex).__name__})')
        return empty


def _paths(db, own: str) -> list:
    out = []
    for row in list(db.bbs_get_fwdPaths() or [])[:PATHS_MAX]:
        row = tuple(row)
        if len(row) < 11:
            continue
        path = [_base(hop) for hop in _text(row[0]).split('>') if _base(hop)]
        if not path:
            continue
        region = '.'.join(_text(reg).strip() for reg in row[4:10] if _text(reg).strip())
        out.append({'path': path, 'dest': _base(row[1]), 'region': region, 'hops': _num(row[3]),
                    'seen': _epoch(row[10]), 'loop': bool(own) and own in path})
    return out


def _nodes(db) -> list:
    out = []
    for row in list(db.fwd_node_get() or [])[:NODES_MAX]:
        row = tuple(row)
        if len(row) < 10:
            continue
        out.append({'node': _base(row[0]), 'address': _text(row[1]).strip(), 'seen': _epoch(row[-1])})
    return out


def _mails_48h(bbs, call: str, now: float) -> dict:
    hourly = bbs.__dict__.get('fwd_hourly')
    if hourly is None:
        return {'rx': None, 'tx': None}
    start = now - HOURS_48

    def total(keys):
        return sum(hourly.total(f'{key}:{call}', start) for key in keys)
    # mails = PN + BL (core/statistics/bbs_provider.METRIC_KEYS); mail_*_no are the 'have it' answers, no mails
    return {'rx': total(MAIL_RX_KEYS), 'tx': total(MAIL_TX_KEYS)}


def _partners(bbs, now: float) -> dict:
    status = bbs._st()
    snap = {str(p.get('call')): p for p in (bbs.get_status_snapshot() or {}).get('partners') or []}
    calls = sorted(set(bbs.get_fwd_partner_calls()) | set(snap))
    configured = set(bbs.get_fwd_partner_calls())
    out = {}
    for call in calls:
        part = snap.get(call, {})
        cfg = dict(bbs.get_fwdCfg(call) or {})
        speed = status.speed(call)
        out[call] = {
            'configured': call in configured,
            'port_id': part.get('port_id', cfg.get('port_id')),
            'state': part.get('state'),
            'blocked': status.is_blocked(call),
            'last_ts': part.get('last_ts'),
            'last_ok': part.get('last_ok'),
            'last_good': status.last_good(call),
            'errors': _num(part.get('errors')),
            'fail_since': status.fail_since(call),
            'runs': speed.get('runs', 0),
            'aborts': speed.get('aborts', 0),
            'mails_48h': _mails_48h(bbs, call, now),
        }
    return out


def _queue(bbs) -> dict:
    out = {}
    for call, q_vars in dict(bbs.get_bbsQ_vars() or {}).items():
        entries = [e for e in dict((q_vars or {}).get('bbs_fwd_q') or {}).values()
                   if isinstance(e, dict) and _text(e.get('flag', 'F')) in QUEUE_OPEN]
        seen = [bbs.get_fwd_q_first_seen(e.get('fwd_id')) for e in entries]
        seen = [ts for ts in seen if ts is not None]
        out[str(call)] = {'open': len(entries), 'oldest': min(seen) if seen else None,
                          'max_try': max((_num(e.get('trys')) for e in entries), default=0)}
    return out


def queue_of(bbs) -> dict:
    """ {call: {'open', 'oldest', 'max_try'}} of the open forward entries per partner (memory); also read by
        bbs_main.get_fwd_net (spec 3.20 partners[call].queue) """
    return _queue(bbs)


def build(bbs, now=None) -> dict:
    now = time.time() if now is None else float(now)
    own = _base((bbs.get_pms_cfg() or {}).get('user', ''))
    db = bbs.get_db()
    return {
        'ts': now,
        'since_start': bbs.get_start_ts(),
        'own_call': own,
        'paths': _section('paths', lambda: _paths(db, own), []) if db is not None else [],
        'nodes': _section('nodes', lambda: _nodes(db), []) if db is not None else [],
        'partners': _section('partners', lambda: _partners(bbs, now), {}),
        'queue': _section('queue', lambda: _queue(bbs), {}),
    }
