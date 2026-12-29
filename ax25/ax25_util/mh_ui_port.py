"""
S2 facade of the MH list (core/ui_port/REGISTRIEREN.md; Fern-S2 order 8 a-f/h, KOORDINATION>STATISTIK-63,
GUI-2>KOORDINATION-118): what the MH window, its plots and the DAMA window read from the living MH object.

    query   mh.list(sort, reverse, port_id, offset, limit)   operator  one page of the MH list, plain rows with the
                                                                       UserDB and APRS fields of the window
    query   mh.axip(port_id)                                 admin     AXIP address and fail counter per station,
                                                                       direct (route empty), last_seen (epoch/None)
                                                                       (the leak scan counts axip* as address)
    query   mh.conn_hist(since)                              operator  connection history as a stream (sequence)
    query   mh.conn_hist_page(before_id, limit)              operator  older history from the database (slow):
                                                                       {entries newest first, each with 'id',
                                                                       next, more}; before_id 0 = below memory
                                                                       (CONN_HIST_MEM_MAX), then next; limit
                                                                       <= HIST_PAGE_MAX, cut to HIST_PAGE_BYTES
    query   mh.dx_alarm_history                              operator  the DX alarm list (CLI DX list)
    query   mh.station(call, port_id)                        operator  one MH entry, None if not heard
    query   mh.alarm_cfg                                     operator  the DX alarm settings
    command mh.set_alarm_cfg(cfg)                            admin     sets them (MHList.set_alarm_cfg rules)
    command mh.reset(what)                                   admin     main | dx_history | dx_alarm | conn_hist
    query   mh.by_port(port_id, offset, limit)               operator  the stations of one port (plot), as mh.list
                                                                       plus last_dest, to_calls {to: {route: epoch}}
    query   mh.paths(port_id, search, offset, limit)         operator  last route per station (path plot)
    query   mh.netplan(port_id)                              operator  netplan paths {port_id: {node: [[hops]]}}
    query   mh.dama_masters                                  operator  {port_id: [calls]} heard DAMA masters
    command mh.netplan_add(port_id, paths)                   operator  merges {node: [hop, ...]} into the netplan
                                                                       of a port (one hop list per node, limits);
                                                                       result {added, dropped}

Big answers come in pages: {'total', 'offset', 'rows', 'next'} with at most LIST_MAX rows and at most PAGE_BYTES in
the wire form (TW-P147-1: 1000 rows of mh.list or mh.by_port were 320-500 KB, over wire.MAX_TEXT_BYTES); next is the
offset of the following page, None at the end - a page cut by bytes is shorter than limit, read on from next.
Times are epoch seconds; the connection history entries are streams.pack()ed (datetimes as {'__time__': epoch},
duration in s). AXIP addresses only in
mh.axip (admin). Everything local_only (S3: DEV-Security). The logic stays in ax25/ax25_util (MHList, MH).
Tk-free, Python >= 3.8.
"""
import datetime
import json
import threading
import time

from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES, query
from core.ui_port.streams import pack as _pack


def pack(value, _depth: int = 0):
    """ streams.pack after turning timedeltas (conn history: duration) into seconds (float) """
    if _depth > 16:
        raise TypeError('nested too deep')
    if isinstance(value, datetime.timedelta):
        return value.total_seconds()
    if isinstance(value, dict):
        return _pack({k: pack(v, _depth + 1) if isinstance(v, (dict, list, tuple, datetime.timedelta)) else v
                      for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return _pack([pack(v, _depth + 1) if isinstance(v, (dict, list, tuple, datetime.timedelta)) else v
                      for v in value])
    return _pack(value)

SORTS = ('last', 'first', 'port', 'call', 'loc', 'dist', 'pack', 'rej', 'proto', 'route', 'axip', 'axipfail')
LIST_MAX = 1000                 # rows per page
LIST_DEFAULT = 500
HIST_MAX = 500                  # connection history entries per read
HIST_PAGE_MAX = 250             # mh.conn_hist_page: entries per page (R69, DEV-GUI V1)
HIST_PAGE_BYTES = RESULT_MAX_BYTES - 4096   # ... and their wire form at most (frame of the answer)
PAGE_BYTES = RESULT_MAX_BYTES - 4096        # mh.list, mh.by_port, mh.paths: rows of one page in the wire form at most
DEST_MAX = 50                   # mh.by_port: destinations per station (newest)
DEST_ROUTES_MAX = 20            # ... and routes per destination (newest)
RESETS = ('main', 'dx_history', 'dx_alarm', 'conn_hist')
ANY_PORT = -1
NETPLAN_NODES_MAX = 64          # mh.netplan_add: nodes per call
NETPLAN_HOPS_MAX = 32           # ... hops per path
NETPLAN_NAME_MAX = 16           # ... characters per node / hop ('HOME' and calls with SSID)
# KOORDINATION>CORE-179 (GUI-516): the UserDB fields of a row (locator, distance, qth, lat/lon, typ - 5 lookups
# under the UserDB lock) are kept per call this long; the MH window reads the whole list every 1-10 s. A change in
# the UserDB shows in the MH list after at most this time (the UserDB has no change counter: its fields are set in
# many places). Bounded; a new UserDB object (import, reload) starts empty.
USERDB_ROW_TTL_S = 5.0
USERDB_ROW_MAX = 20000


def _mh(core):
    get = getattr(core, 'get_mh', None)
    mh = get() if callable(get) else None
    if mh is None:
        raise JobFailed('no MH list')
    return mh


def _opt(core, getter):
    get = getattr(core, getter, None)
    try:
        return get() if callable(get) else None
    except Exception:       # noqa: BLE001  a missing UserDB/APRS only empties its columns
        return None


def _epoch(value):
    if isinstance(value, datetime.datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _num(value, default=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return value


def _text(value) -> str:
    return '' if value is None else str(value)


def _page(offset, limit):
    if offset < 0:
        raise ValueError('offset must be >= 0')
    if not 1 <= limit <= LIST_MAX:
        raise ValueError(f'limit 1..{LIST_MAX}')
    return offset, limit


def _port_ok(port_id):
    if port_id < ANY_PORT:
        raise ValueError('port_id -1 (all) or >= 0')


def _call_of(core, getter, method, call, default):
    obj = _opt(core, getter)
    fnc = getattr(obj, method, None)
    if not callable(fnc):
        return default
    try:
        return fnc(call)
    except Exception:       # noqa: BLE001  one unreadable entry: empty cell, as in the window
        return default


def _lat_lon_of(loc):
    """ (lat, lon) of a UserDB location or (None, None); 0/0 is UserDB's 'unknown' """
    if not isinstance(loc, (list, tuple)) or len(loc) < 2:
        return None, None
    lat, lon = _num(loc[0], None), _num(loc[1], None)
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None, None
    return float(lat), float(lon)


class _UserRows:
    """ CORE-179: the UserDB fields of MH rows per call, USERDB_ROW_TTL_S long (monotonic clock) """
    def __init__(self, ttl=USERDB_ROW_TTL_S, max_n=USERDB_ROW_MAX, clock=time.monotonic):
        self.ttl, self.max_n, self._clock = ttl, max_n, clock
        self._db_ref = None
        self._rows = {}
        self._lock = threading.Lock()
        self.lookups = 0            # calls read from the UserDB (tests, measurement)

    def fields(self, core, call: str, fresh: bool = False) -> dict:
        """ fresh: read the UserDB now (one station shown alone) and keep that """
        user_db = _opt(core, 'get_userDB')
        now = self._clock()
        with self._lock:
            if user_db is not self._db_ref:
                self._db_ref, self._rows = user_db, {}
            hit = None if fresh else self._rows.get(call)
            if hit is not None and 0 <= now - hit[0] < self.ttl:
                return hit[1]
        out = _user_fields(user_db, call)
        self.lookups += 1
        with self._lock:
            if user_db is self._db_ref:
                if len(self._rows) >= self.max_n:
                    self._rows = {k: v for k, v in self._rows.items() if 0 <= now - v[0] < self.ttl}
                    if len(self._rows) >= self.max_n:
                        self._rows.clear()
                self._rows[call] = (now, out)
        return out

    def clear(self):
        with self._lock:
            self._rows = {}


def _user_get(user_db, method, call, default):
    fnc = getattr(user_db, method, None)
    if not callable(fnc):
        return default
    try:
        return fnc(call)
    except Exception:       # noqa: BLE001  one unreadable entry: empty cell, as in the window
        return default


def _user_fields(user_db, call) -> dict:
    """ the five UserDB cells of a row; no UserDB: the empty cells as before """
    lat, lon = _lat_lon_of(_user_get(user_db, 'get_location', call, None))
    return {'locator': _text(_user_get(user_db, 'get_locator', call, '')),
            'distance': _num(_user_get(user_db, 'get_distance', call, -1), -1),
            'qth': _text(_user_get(user_db, 'get_qth', call, '')),
            'lat': lat, 'lon': lon,
            'typ': _text(_user_get(user_db, 'get_typ', call, ''))}


USER_ROWS = _UserRows()


def dest_routes(ent) -> dict:
    """ to_calls of an entry as {to_call: {route_text: epoch}}: the newest DEST_MAX destinations with their newest
        DEST_ROUTES_MAX routes each """
    raw = getattr(ent, 'to_calls', None)
    if not isinstance(raw, dict):
        return {}
    dests = []
    for to_call, routes in raw.items():
        if not isinstance(routes, dict):
            continue
        rts = sorted(((_text(r), _epoch(ts) or 0.0) for r, ts in routes.items()), key=lambda x: x[1])
        rts = rts[-DEST_ROUTES_MAX:]
        dests.append((max((ts for _, ts in rts), default=0.0), _text(to_call), dict(rts)))
    dests.sort(key=lambda x: x[0])
    return {to_call: rts for _, to_call, rts in dests[-DEST_MAX:]}


def _rx_live(core) -> dict:
    """ PRIO 162: the live receive quality cells of the Dire Wolf ports, {(call, port): cell}; {} without the
        service (no Dire Wolf instance) or when unreadable """
    try:
        from core.ext_process.core_setup import get_rx_quality
        from core.ext_process.rx_quality import RXQ_MAX_CALLS
        svc = get_rx_quality()
        if svc is None:
            return {}
        _version, cells = svc.aggregate.cells(None, RXQ_MAX_CALLS)
    except Exception as ex:     # noqa: BLE001  the MH list without live cells: the stored ones
        logger.warning(f"MH: live receive quality not read ({type(ex).__name__})")
        return {}
    return {(c.get('call'), c.get('port')): c for c in cells or () if isinstance(c, dict)}


def _rxq_fields(ent, live: dict) -> dict:
    """ PRIO 162 (skizze 4): the MH cell 'Signal' formatted by rx_quality_view.mh_cell - the live cell while
        PoPT hears the station, else the stored 'rxq' (grey when older than 24 h) """
    from core.ext_process.rx_quality_view import mh_cell
    stored = getattr(ent, 'rxq', None)
    key = (_text(getattr(ent, 'own_call', '')), getattr(ent, 'port_id', None))
    cell = mh_cell(live.get(key), stored if isinstance(stored, dict) else None)
    sort = cell.get('sort')
    return {'rxq_cell': _text(cell.get('text')), 'rxq_sort': list(sort) if sort is not None else None,
            'rxq_old': bool(cell.get('old'))}


def rxq_column(ents, live: dict, port_id) -> bool:
    """ PRIO 162: show the MH column 'Signal' (rx_quality_view.column_shown: a Dire Wolf port or a value; a
        filter on a port that is none hides it) """
    from cfg.popt_config import POPT_CFG
    from core.ext_process.rx_quality_view import column_shown
    any_value = bool(live) or any(isinstance(getattr(e, 'rxq', None), dict) for e in ents)
    return column_shown(POPT_CFG.get_port_CFGs() or {}, any_value, None if port_id == ANY_PORT else port_id)


def _groups(core) -> dict:
    """ B24: port id -> {name, primary} of the running port groups; {} without port manager """
    from ax25.ax25_ports.port_group import group_of_ports
    pm = getattr(core, 'port_manager', None)
    return group_of_ports(getattr(pm, 'ax25_ports', None) or {})


def row(core, mh, ent, fresh: bool = False, live: dict = None, groups: dict = None) -> dict:
    """ one MH entry as the window shows it (without AXIP address); fresh: UserDB cells read now (else kept up
        to USERDB_ROW_TTL_S, CORE-179); live: the live receive quality cells (_rx_live, read here if None); groups:
        _groups (read here if None), group: None or {name, primary} of the receiving port (B24) """
    call = _text(getattr(ent, 'own_call', ''))
    proto = ''
    if callable(getattr(mh, 'proto_label', None)):
        try:
            proto = _text(mh.proto_label(ent))
        except Exception:   # noqa: BLE001  label of an odd entry: empty, as in the window
            proto = ''
    symbol = _call_of(core, 'get_aprs_ais', 'get_symbol_fm_node_tab', call, None)
    dx = mh.is_dx_alarm_f_call(call) if callable(getattr(mh, 'is_dx_alarm_f_call', None)) else False
    user = USER_ROWS.fields(core, call, fresh)  # CORE-179: kept per call USERDB_ROW_TTL_S
    port_id = int(_num(getattr(ent, 'port_id', 0)))
    group = (_groups(core) if groups is None else groups).get(port_id)
    return {'call': call,
            'port_id': port_id,
            'group': dict(group) if group else None,
            'port': _text(getattr(ent, 'port', '')),
            'locator': user['locator'],
            'distance': user['distance'],
            'qth': user['qth'],
            'lat': user['lat'],
            'lon': user['lon'],
            'typ': user['typ'],
            'aprs_symbol': [_text(s) for s in symbol] if isinstance(symbol, (list, tuple)) else [],
            'pac_n': int(_num(getattr(ent, 'pac_n', 0))),
            'rej_n': int(_num(getattr(ent, 'rej_n', 0))),
            'proto': proto,
            'route': [_text(d) for d in (getattr(ent, 'route', None) or [])],
            'first_seen': _epoch(getattr(ent, 'first_seen', None)),
            'last_seen': _epoch(getattr(ent, 'last_seen', None)),
            'dx_alarm': bool(dx),
            **_rxq_fields(ent, _rx_live(core) if live is None else live)}


def _entries(mh, sort, reverse, port_id):
    ents = list(mh.get_sort_mh_entry(flag_str=sort, reverse=reverse).values())
    return ents if port_id == ANY_PORT else [e for e in ents if getattr(e, 'port_id', None) == port_id]


def _row_bytes(out) -> int:
    """ the wire size of a plain row: the C encoder of json (rows have str keys and JSON values; 40000 rows through
        wire.dumps took seconds on the core thread), wire.dumps only for anything else """
    try:
        return len(json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8'))
    except (TypeError, ValueError):
        from core.ui_port import wire
        return len(wire.dumps(out).encode('utf-8'))


def _cut(items, offset, limit, total) -> dict:
    """ TW-P147-1: one page of at most limit rows and PAGE_BYTES in the wire form; items: (row, build) pairs or rows
        from offset on. The first row always (next must move on) """
    rows, size = [], 0
    for item in items:
        if len(rows) >= limit:
            break
        out = item() if callable(item) else item
        size += _row_bytes(out) + 1
        if size > PAGE_BYTES and rows:
            break
        rows.append(out)
    end = offset + len(rows)
    return {'total': total, 'offset': offset, 'rows': rows, 'next': end if end < total else None}


_ORDER = {'mh': None, 'key': None, 'at': 0.0, 'ents': []}
_ORDER_LOCK = threading.Lock()
ORDER_KEEP_S = 10.0             # mh.list: the sorted order is kept this long for the next pages (offset > 0)


def _list_entries(mh, sort, reverse, port_id, offset):
    """ TW-P147-1: pages cut by bytes are about half as long, a remote window reads twice as many - and each page
        sorted the whole list again (100000 entries: 0.9 s a page). Page 0 sorts anew (a window that reads again
        sees the list as it is now); the following pages of the same order within ORDER_KEEP_S take that order -
        one read of all pages is one order, no station twice or lost when one is heard meanwhile (it is in the
        next read). One order kept (the last), only references """
    key = (sort, bool(reverse), port_id)
    now = time.monotonic()
    with _ORDER_LOCK:
        if offset > 0 and _ORDER['mh'] is mh and _ORDER['key'] == key and now - _ORDER['at'] <= ORDER_KEEP_S:
            _ORDER['at'] = now
            return _ORDER['ents']
    ents = _entries(mh, sort, reverse, port_id)
    with _ORDER_LOCK:
        _ORDER.update(mh=mh, key=key, at=now, ents=ents)
    return ents


def _paged(core, mh, ents, offset, limit, extra=None) -> dict:
    """ extra(row, ent): more fields of a row, before its size counts """
    live = _rx_live(core)           # PRIO 162: once per page
    groups = _groups(core)          # B24: once per page

    def build(ent):
        def one():
            out = row(core, mh, ent, live=live, groups=groups)
            if extra is not None:
                extra(out, ent)
            return out
        return one
    return _cut((build(e) for e in ents[offset:offset + limit]), offset, limit, len(ents))


@query('mh.list', role='operator', local_only=True,
       args={'sort': (str, 'last'), 'reverse': (bool, False), 'port_id': (int, ANY_PORT), 'offset': (int, 0),
             'limit': (int, LIST_DEFAULT)})
def _list(core, sort, reverse, port_id, offset, limit):
    """ one page of the MH list sorted like the window (reverse False: descending), port_id -1 = all ports:
        {total, offset, next, rxq_column, rows: [{call, port_id, group, port, locator, distance, qth, lat, lon, typ,
        aprs_symbol, pac_n, rej_n, proto, route, first_seen, last_seen, dx_alarm, rxq_cell, rxq_sort, rxq_old}]};
        AXIP in mh.axip. PRIO 162: rxq_cell the cell 'Signal' ('' without a value), rxq_sort [stage, level] or None
        (empty last), rxq_old grey; rxq_column: show the column. B24: group None or {name, primary}, the port
        group the receiving port belongs to """
    if sort not in SORTS:
        raise ValueError(f'sort one of {", ".join(SORTS)}')
    _port_ok(port_id)
    offset, limit = _page(offset, limit)
    mh = _mh(core)
    ents = _list_entries(mh, sort, reverse, port_id, offset)
    out = _paged(core, mh, ents, offset, limit)
    try:
        out['rxq_column'] = rxq_column(ents, _rx_live(core), port_id)
    except Exception as ex:     # noqa: BLE001  the list without the column hint: hidden
        logger.warning(f"MH: column 'Signal' not decided ({type(ex).__name__})")
        out['rxq_column'] = False
    return out


@query('mh.axip', role='admin', local_only=True, args={'port_id': (int, ANY_PORT)})
def _axip(core, port_id):
    """ AXIP address and fail counter of the stations heard over AXIP: [{call, port_id, addr, fail, direct,
        last_seen}]; direct: heard without digipeaters (route empty), last_seen epoch or None (BBS-116) """
    _port_ok(port_id)
    mh = _mh(core)
    out = []
    for ent in _entries(mh, 'call', True, port_id):
        addr = getattr(ent, 'axip_add', None) or ('', 0)
        if not addr or not addr[0]:
            continue
        out.append({'call': _text(getattr(ent, 'own_call', '')), 'port_id': int(_num(getattr(ent, 'port_id', 0))),
                    'addr': [_text(addr[0]), int(_num(addr[1]))], 'fail': int(_num(getattr(ent, 'axip_fail', 0))),
                    'direct': not (getattr(ent, 'route', None) or []),
                    'last_seen': _epoch(getattr(ent, 'last_seen', None))})
        if len(out) >= LIST_MAX:
            break
    return out


@query('mh.conn_hist', role='operator', local_only=True, args={'since': (int, 0)})
def _conn_hist(core, since):
    """ the connection history as a stream: {gen, seq, entries, more, store}. Pass seq as since at the next
        read; a new gen (reset) means: read again from 0. Entries pack()ed, at most 500 per read """
    if since < 0:
        raise ValueError('since must be >= 0')
    mh = _mh(core)
    gen, nxt, entries = mh.get_conn_hist_seq(since)
    more = len(entries) > HIST_MAX
    if more:
        nxt -= len(entries) - HIST_MAX
        entries = entries[:HIST_MAX]
    store = mh.conn_hist_store_state() if callable(getattr(mh, 'conn_hist_store_state', None)) else {}
    return {'gen': int(gen), 'seq': int(nxt), 'entries': [pack(dict(e)) for e in entries], 'more': more,
            'store': pack(dict(store))}


@query('mh.conn_hist_page', role='operator', local_only=True, slow=True,
       args={'before_id': (int, 0), 'limit': (int, HIST_PAGE_MAX)})
def _conn_hist_page(core, before_id, limit):
    """ older connection history from the database, for a list going back in time (DEV-GUI V1, R69):
        {entries, next, more}. entries newest first, pack()ed, each with its database 'id'. before_id 0: below
        the entries in memory (mh.conn_hist), then pass next. At most limit entries and HIST_PAGE_BYTES in the
        wire form (cut earlier: more stays True). Without database: no entries """
    from core.ui_port import wire
    if before_id < 0:
        raise ValueError('before_id must be >= 0')
    if not 1 <= limit <= HIST_PAGE_MAX:
        raise ValueError(f'limit 1..{HIST_PAGE_MAX}')
    mh = _mh(core)
    older = getattr(mh, 'conn_hist_older', None)
    page = older(before_id or None, limit + 1) if callable(older) else []
    more = len(page) > limit
    entries, size, nxt = [], 0, None
    for rid, ent in page[:limit]:
        item = pack(dict(ent))
        item['id'] = int(rid)
        size += len(wire.dumps(item).encode('utf-8')) + 1
        if size > HIST_PAGE_BYTES and entries:     # the first one always: next must move on
            more = True
            break
        entries.append(item)
        nxt = int(rid)
    return {'entries': entries, 'next': nxt if more else None, 'more': more}


@query('mh.dx_alarm_history', role='operator', local_only=True, args={})
def _dx_alarm_history(core):
    """ the DX alarm list of the CLI (newest last), entries pack()ed """
    hist = _mh(core).get_dx_alarm_perma_his() or {}
    return [pack(dict(ent)) for _k, ent in sorted(hist.items())][-LIST_MAX:]


@query('mh.station', role='operator', local_only=True, args={'call': str, 'port_id': (int, ANY_PORT)})
def _station(core, call, port_id):
    """ one heard station as a mh.list row plus all_routes, to_calls and the DX alarm flag; None if not heard """
    _port_ok(port_id)
    if not call or len(call) > 12:
        raise ValueError('call 1..12 characters')
    mh = _mh(core)
    ent = mh.mh_get_data_fm_call(call.upper(), port_id)
    if not ent:
        return None
    out = row(core, mh, ent, fresh=True)
    out['all_routes'] = [[_text(h) for h in r] for r in (getattr(ent, 'all_routes', None) or [])][:50]
    out['to_calls'] = sorted(_text(c) for c in (getattr(ent, 'to_calls', None) or {}))[:100]
    return out


@query('mh.rxq', role='operator', local_only=True, args={'call': str, 'port_id': int})
def _rxq(core, call, port_id):
    """ PRIO 162 (skizze 3.1): the stored receive quality of a station on a Dire Wolf port for the station view
        'days': {ts, last, fec, dec, days: [[date ordinal, med, min, max, frames, fx25, il2p], ...] oldest first};
        None without one. The run marks of the merge (sid, base) stay in the core """
    if port_id < 0:
        raise ValueError('port_id must be >= 0')
    if not call or len(call) > 12:
        raise ValueError('call 1..12 characters')
    getter = getattr(_mh(core), 'get_rxq', None)
    rxq = getter(call.upper(), port_id) if callable(getter) else None
    if not isinstance(rxq, dict):
        return None
    days = [list(d) for d in rxq.get('days') or () if isinstance(d, (list, tuple)) and len(d) == 7]
    return {'ts': rxq.get('ts'), 'last': rxq.get('last'), 'fec': rxq.get('fec'), 'dec': rxq.get('dec'),
            'days': days}


@query('mh.alarm_cfg', role='operator', local_only=True, args={})
def _alarm_cfg(core):
    """ the DX alarm settings (MHList.get_alarm_cfg): distance, last seen, auto reset, new call, ports ... """
    return pack(dict(_mh(core).get_alarm_cfg()))


@command('mh.set_alarm_cfg', role='admin', local_only=True, args={'cfg': dict}, key='')
def _set_alarm_cfg(core, cfg):
    """ sets the given keys of mh.alarm_cfg; invalid values change nothing """
    if len(cfg) > 32:
        raise ValueError('at most 32 keys')
    if not _mh(core).set_alarm_cfg(dict(cfg)):
        raise JobFailed('invalid alarm settings')


@command('mh.reset', role='admin', local_only=True, args={'what': str}, key='what')
def _reset(core, what):
    """ clears a list of the MH: main (MH list), dx_history, dx_alarm (the alarm marks) or conn_hist """
    if what not in RESETS:
        raise ValueError(f'what one of {", ".join(RESETS)}')
    mh = _mh(core)
    {'main': mh.reset_mainMH, 'dx_history': mh.reset_dxHistory, 'dx_alarm': mh.reset_dx_alarm_his,
     'conn_hist': mh.reset_conn_hist}[what]()


@query('mh.by_port', role='operator', local_only=True,
       args={'port_id': int, 'offset': (int, 0), 'limit': (int, LIST_DEFAULT)})
def _by_port(core, port_id, offset, limit):
    """ the stations of one port (plot), newest first, as mh.list rows: {total, offset, rows, next} """
    if port_id < 0:
        raise ValueError('port_id must be >= 0')
    offset, limit = _page(offset, limit)
    mh = _mh(core)
    ents = sorted(list(mh.get_mh_db_by_port(port_id).values()),
                  key=lambda e: _epoch(getattr(e, 'last_seen', None)) or 0.0, reverse=True)

    def extra(out, ent):
        out['last_dest'] = _text(getattr(ent, 'last_dest', ''))
        out['to_calls'] = dest_routes(ent)
    return _paged(core, mh, ents, offset, limit, extra)


@query('mh.paths', role='operator', local_only=True,
       args={'port_id': (int, ANY_PORT), 'search': (str, ''), 'offset': (int, 0), 'limit': (int, LIST_DEFAULT)})
def _paths(core, port_id, search, offset, limit):
    """ the last route of every station with one (path plot): {total, offset, next, rows: [{call, port_id, route}]} """
    _port_ok(port_id)
    offset, limit = _page(offset, limit)
    if len(search) > 12:
        raise ValueError('search at most 12 characters')
    search = search.upper()
    mh = _mh(core)
    rows = []
    for ent in _entries(mh, 'call', True, port_id):
        call = _text(getattr(ent, 'own_call', ''))
        route = [_text(d) for d in (getattr(ent, 'route', None) or [])]
        if route and (not search or search in call.upper()):
            rows.append({'call': call, 'port_id': int(_num(getattr(ent, 'port_id', 0))), 'route': route})
    return _cut(rows[offset:offset + limit], offset, limit, len(rows))


@query('mh.netplan', role='operator', local_only=True, args={'port_id': (int, ANY_PORT)})
def _netplan(core, port_id):
    """ the netplan paths of the PacMan data: {port_id: {node: [[hop, ...], ...]}} """
    _port_ok(port_id)
    mh = _mh(core)
    data = mh.get_netplan_data() if callable(getattr(mh, 'get_netplan_data', None)) else {}
    out, n = {}, 0
    for pid, nodes in sorted((data or {}).items()):
        if port_id != ANY_PORT and pid != port_id:
            continue
        for node, paths in sorted((nodes or {}).items()):
            if n >= LIST_MAX:
                return out
            out.setdefault(int(pid), {})[_text(node)] = [[_text(h) for h in p] for p in (paths or [])
                                                         if isinstance(p, (list, tuple))][:20]
            n += 1
    return out


def _netplan_name(value):
    """ the name in capitals, None if not valid (1..16 printable ASCII characters, no space) """
    if not isinstance(value, str):
        return None
    name = value.strip().upper()
    ok = 0 < len(name) <= NETPLAN_NAME_MAX and name.isprintable() and name.isascii() and ' ' not in name
    return name if ok else None


@command('mh.netplan_add', role='operator', local_only=True, args={'port_id': int, 'paths': dict}, key='',
         result=True)
def _netplan_add(core, port_id, paths):
    """ merges paths {node: [hop, ...]} into the netplan of port_id (MH.add_netplan_paths: one hop list per node,
        each hop once, within the limits); what the GUI's pacman window fed into the MH so far. An invalid node,
        hop or hop list is dropped by itself and counted, the rest is taken (Pacman review P3).
        -> {'added': new hops, 'dropped': entries dropped (invalid or over the limits)} """
    if port_id < 0:
        raise ValueError('port_id must be >= 0')
    if len(paths) > NETPLAN_NODES_MAX:
        raise ValueError(f'paths: at most {NETPLAN_NODES_MAX} nodes')
    clean, dropped = {}, 0
    for node, hops in paths.items():
        name = _netplan_name(node)
        if name is None or not isinstance(hops, list):
            dropped += 1
            continue
        good = [h for h in (_netplan_name(h) for h in hops) if h is not None]
        dropped += len(hops) - len(good)
        if len(good) > NETPLAN_HOPS_MAX:            # the newest, as the GUI keeps them
            dropped += len(good) - NETPLAN_HOPS_MAX
            good = good[-NETPLAN_HOPS_MAX:]
        clean[name] = good
    mh = _mh(core)
    add = getattr(mh, 'add_netplan_paths', None)
    if not callable(add):
        raise JobFailed('MH list without netplan')
    res = add(int(port_id), clean) if clean else {'added': 0, 'dropped': 0}
    res = res if isinstance(res, dict) else {}
    return {'added': int(res.get('added', 0) or 0), 'dropped': dropped + int(res.get('dropped', 0) or 0)}


@query('mh.dama_masters', role='operator', local_only=True, args={})
def _dama_masters(core):
    """ the DAMA masters the MH list heard: {port_id: [calls]} """
    from ax25.ax25_ports.dama_diag import mh_masters_by_port
    mh = _mh(core)
    flags = getattr(mh, 'proto_flags', None)
    if not callable(flags):
        return {}
    return {int(k): v for k, v in mh_masters_by_port(getattr(mh, 'MH_db', {}),
                                                    lambda ent: flags(ent)['dama_master']).items()}
