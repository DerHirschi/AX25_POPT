"""
    PoPT - route audit provider 'ax25_routes': AX.25 digipeater routes (PRIO 73 R1, planung/ROUTEN_AUDIT/PLAN.md).

    Two sources, both read only:
      * MH list (ax25/ax25_util/ax25MHList.py): per station and port the last heard route and all heard
        routes (without time or count - the route counter E1 follows in R2)
      * connect history (MH.get_conn_hist_range): every connect with its via path; the disconnect entry tells
        whether it worked (duration > OK_MIN_S and data)
    A heard route comes as the station sent it (station -> digis -> us); it is turned round, so every path
    here reads from us to the station, like a connect path. Rows: core/statistics/provider.ROUTE_COLUMNS.
    Core module: no Tk, Python >= 3.8.
"""
import time
from datetime import datetime

from core.statistics.provider import RouteProvider, log_source_error
from core.statistics.types import ColumnDef, Kpi, Table, TableDef

OK_MIN_S = 30.0             # a connect counts as successful with at least this duration and some data
DETAIL_MAX = 50             # connects listed in route_detail
WEAK_MIN = 3                # routes with at least this many connects and quality below WEAK_PCT are 'weak'
WEAK_PCT = 30.0


def clean_call(call) -> str:
    return str(call or '').replace('*', '').strip().upper()


def route_id(port_id, target, path) -> str:
    return f'{port_id}|{target}|{",".join(path)}'


def split_id(rid: str):
    """ 'port|target|D1,D2' -> (port_id or None, target, [hops]) """
    parts = str(rid or '').split('|')
    if len(parts) != 3:
        return None, '', []
    try:
        port_id = int(parts[0])
    except ValueError:
        port_id = None
    return port_id, parts[1], [p for p in parts[2].split(',') if p]


def _ts(value):
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _duration_s(ent) -> float:
    dur = ent.get('duration', 0)
    try:
        return dur.total_seconds() if hasattr(dur, 'total_seconds') else float(dur or 0)
    except (TypeError, ValueError):
        return 0.0


def connect_ok(disco_entry) -> bool:
    data = int(disco_entry.get('rx_bytes_n', 0) or 0) + int(disco_entry.get('tx_bytes_n', 0) or 0)
    return _duration_s(disco_entry) >= OK_MIN_S and data > 0


class Ax25RoutesProvider(RouteProvider):
    id = 'ax25_routes'
    title_key = 'ra_kind_ax25'
    order = 10
    route_kind = 'ax25'

    def __init__(self, get_mh, get_ports=None, clock=time.time):
        self._get_mh = get_mh
        self._get_ports = get_ports or (lambda: {})
        self._clock = clock

    def _mh(self):
        try:
            return self._get_mh()
        except Exception:
            log_source_error(self.id, 'MH list')
            return None

    def available(self):
        return (True, '') if self._mh() is not None else (False, 'stat_no_mh')

    def tables(self):
        return [TableDef('routes', 'ra_t_routes', [
            ColumnDef('target', 'ra_c_target', 'text', cli_label='Target'),
            ColumnDef('path', 'ra_c_path', 'text', cli_label='Path'),
            ColumnDef('port', 'ra_c_port', 'text', cli_label='Port'),
            ColumnDef('last', 'ra_c_last', 'time', cli_label='Last'),
            ColumnDef('heard', 'ra_c_heard', 'time', cli_label='Heard'),
            ColumnDef('connects', 'ra_c_connects', 'count', cli_label='Connects'),
            ColumnDef('ok', 'ra_c_ok', 'count', cli_label='OK'),
            ColumnDef('quality', 'ra_c_quality', 'percent', cli_label='Quality')], public=False)]

    # ---------------------------------------------------------------- reading
    def _port_name(self, port_id) -> str:
        try:
            port = (self._get_ports() or {}).get(port_id)
        except Exception:
            log_source_error(self.id, 'port list')
            port = None
        name = getattr(port, 'portname', '') or ''
        return f'{port_id} {name}'.strip() if port_id is not None else ''

    def _heard(self, mh) -> dict:
        """ {(port_id, target, path tuple): heard time or None} from the MH list (copies) """
        out = {}
        try:
            ports = list((getattr(mh, 'MH_db', None) or {}).items())
        except Exception:
            log_source_error(self.id, 'MH list')
            return out
        for port_id, port_db in ports:
            for call, ent in list((port_db or {}).items()):
                target = clean_call(getattr(ent, 'own_call', '') or call)
                last = _ts(getattr(ent, 'last_seen', None))
                current = tuple(reversed([clean_call(c) for c in list(getattr(ent, 'route', None) or [])]))
                for route in list(getattr(ent, 'all_routes', None) or []):
                    path = tuple(reversed([clean_call(c) for c in list(route or [])]))
                    out.setdefault((port_id, target, path), None)
                out[(port_id, target, current)] = last          # the last route was heard last_seen
        return out

    def _connects(self, mh, start, end) -> dict:
        """ {(port_id, target, path tuple): [connects, ok, last time, [(time, incoming, ok or None)]]} """
        out = {}
        getter = getattr(mh, 'get_conn_hist_range', None)
        if not callable(getter):
            return out
        try:
            entries = getter(datetime.fromtimestamp(start), datetime.fromtimestamp(end)) or []
        except Exception:
            log_source_error(self.id, 'connect history')
            return out
        for ent in entries:
            if ent.get('inter_connect'):
                continue
            port_id = ent.get('port_id')
            target = clean_call(ent.get('from_call', ''))
            path = tuple(clean_call(v) for v in (ent.get('via') or []) if clean_call(v))
            when = _ts(ent.get('time'))
            row = out.setdefault((port_id, target, path), [0, 0, None, []])
            if ent.get('disco'):
                ok = connect_ok(ent)
                row[1] += 1 if ok else 0
                if row[3]:
                    row[3][-1] = row[3][-1][:2] + (ok,)
            else:
                row[0] += 1
                row[3].append((when, bool(ent.get('conn_incoming')), None))
            if when is not None and (row[2] is None or when > row[2]):
                row[2] = when
        for row in out.values():
            row[1] = min(row[1], row[0])
        return out

    def _rows(self, start, end, filters=None) -> list:
        mh = self._mh()
        if mh is None:
            return []
        heard = self._heard(mh)
        conns = self._connects(mh, start, end)
        filters = filters or {}
        want_port = str(filters.get('port') or '')
        needle = str(filters.get('search') or '').strip().upper()
        rows = []
        for key in set(heard) | set(conns):
            port_id, target, path = key
            port = self._port_name(port_id)
            if want_port and want_port != str(port_id) and want_port != port:
                continue
            if needle and needle not in target and not any(needle in hop for hop in path):
                continue
            c = conns.get(key)
            heard_t = heard.get(key)
            last = max([t for t in (heard_t, c[2] if c else None) if t is not None], default=None)
            connects = c[0] if c else None
            ok = c[1] if c else None
            quality = round(ok / connects * 100.0, 1) if connects else None
            rows.append([route_id(port_id, target, path), target, list(path), port, last, heard_t, connects, ok,
                         quality])
        rows.sort(key=lambda r: (-(r[4] or 0), r[1], len(r[2])))
        return rows

    # ---------------------------------------------------------------- RouteProvider
    def routes(self, start, end, filters=None):
        if self._mh() is None:
            return None
        return Table('routes', self._rows(start, end, filters))

    def route_detail(self, rid, start, end):
        port_id, target, path = split_id(rid)
        if not target:
            return None
        mh = self._mh()
        if mh is None:
            return None
        key = (port_id, target, tuple(path))
        conns = self._connects(mh, start, end).get(key)
        heard = self._heard(mh)
        rows = []
        for when, incoming, ok in (conns[3] if conns else [])[-DETAIL_MAX:]:
            state = 'ra_d_open' if ok is None else ('ra_d_ok' if ok else 'ra_d_failed')
            rows.append([when, 'ra_d_connect_in' if incoming else 'ra_d_connect_out', {'state': state}])
        if key in heard:
            rows.append([heard[key], 'ra_d_heard', {}])
        rows.sort(key=lambda r: r[0] or 0)
        return {'chain': ['*'] + list(path) + [target], 'rows': rows,
                'facts': {'port': self._port_name(port_id), 'hops': len(path),
                          'connects': conns[0] if conns else 0, 'ok': conns[1] if conns else 0,
                          'heard': heard.get(key)}}

    def kpis(self, start, end):
        if self._mh() is None:
            return []
        rows = self._rows(start, end)
        used = [r for r in rows if r[6]]
        via = [r for r in rows if r[2]]
        weak = [r for r in used if r[6] >= WEAK_MIN and (r[8] or 0) < WEAK_PCT]
        return [Kpi('routes', 'ra_k_routes', float(len(rows)), 'count', cli_label='Routes', public=False),
                Kpi('used', 'ra_k_used', float(len(used)), 'count', cli_label='Used', public=False),
                Kpi('via_digi', 'ra_k_via_digi', float(len(via)), 'count', cli_label='Via digi', public=False),
                Kpi('weak', 'ra_k_weak', float(len(weak)), 'count', severity='warn' if weak else 'ok',
                    cli_label='Weak', public=False)]

    def facts(self):
        return {'kind': self.route_kind}


def make(popt_core):
    if popt_core is None:
        return None

    def ports():
        return dict(popt_core.port_manager.ax25_ports)
    return Ax25RoutesProvider(get_mh=lambda: popt_core.get_MH, get_ports=ports)
