"""
    PoPT - route audit provider 'ax25_routes': AX.25 digipeater routes (PRIO 73 R1, planung/ROUTEN_AUDIT/PLAN.md).

    Two sources, both read only:
      * MH list (ax25/ax25_util/ax25MHList.py): per station and port the last heard route, all heard
        routes and the route counter E1 (MHList.path_stats(): first/last heard and frames per path, at most
        8 paths per station). A path a station is heard over later than its first one is an event
        'path_new' (derived from E1, no extra storage).
      * connect history (MH.get_conn_hist_range): every connect with its via path; the disconnect entry tells
        whether it worked (duration > OK_MIN_S and data)
    A heard route comes as the station sent it (station -> digis -> us); it is turned round, so every path
    here reads from us to the station, like a connect path. Rows: core/statistics/provider.ROUTE_COLUMNS.
    Core module: no Tk, Python >= 3.8.
"""
import threading
import time
from datetime import datetime

from core.statistics.provider import RouteProvider, log_source_error
from core.statistics.types import ColumnDef, Event, Kpi, Table, TableDef

OK_MIN_S = 30.0             # a connect counts as successful with more than this duration and some data (E5 alike)
DETAIL_MAX = 50             # connects listed in route_detail
WEAK_MIN = 3                # routes with at least this many connects and quality below WEAK_PCT are 'weak'
WEAK_PCT = 30.0
GROUPED_KEEP_S = 5.0        # TW-P147-8: kpis and routes of one reload share the grouped connects (one SQL)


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
    return _duration_s(disco_entry) > OK_MIN_S and data > 0


class Ax25RoutesProvider(RouteProvider):
    id = 'ax25_routes'
    title_key = 'ra_kind_ax25'
    order = 10
    route_kind = 'ax25'

    def __init__(self, get_mh, get_ports=None, clock=time.time):
        self._get_mh = get_mh
        self._get_ports = get_ports or (lambda: {})
        self._clock = clock
        self._grouped_memo = None           # (mh id, start, end, monotonic time, result)
        self._memo_lock = threading.Lock()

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

    def _path_stats(self, mh, only=None) -> dict:
        """ E1: {(port_id, target, path tuple): (first, last, frames)}, times as epoch s; {} without E1.
        only: (port_id, target) - just that station (route detail: one click went over every station) """
        getter = getattr(mh, 'path_stats', None)
        if not callable(getter):
            return {}
        try:
            stats = getter() or {}
        except Exception:
            log_source_error(self.id, 'MH route counter')
            return {}
        out = {}
        for (port_id, call), paths in stats.items():
            if only is not None and port_id != only[0]:
                continue
            target = clean_call(call)
            if only is not None and target != only[1]:
                continue
            for key, row in (paths or {}).items():
                try:
                    first, last, frames = row
                except (TypeError, ValueError):
                    continue
                path = tuple(reversed([clean_call(c) for c in str(key or '').split(',') if clean_call(c)]))
                out[(port_id, target, path)] = (_ts(first), _ts(last), int(frames or 0))
        return out

    def _heard(self, mh, stats=None, only=None) -> dict:
        """ {(port_id, target, path tuple): heard time or None} from the MH list (copies); with E1 every
        counted path has its own last heard time. only: (port_id, target) - just that station """
        out = {}
        try:
            ports = list((getattr(mh, 'MH_db', None) or {}).items())
            if only is not None:
                ports = [(p, db) for p, db in ports if p == only[0]]
        except Exception:
            log_source_error(self.id, 'MH list')
            return out
        for port_id, port_db in ports:
            for call, ent in list((port_db or {}).items()):
                target = clean_call(getattr(ent, 'own_call', '') or call)
                if only is not None and target != only[1]:
                    continue
                last = _ts(getattr(ent, 'last_seen', None))
                current = tuple(reversed([clean_call(c) for c in list(getattr(ent, 'route', None) or [])]))
                for route in list(getattr(ent, 'all_routes', None) or []):
                    path = tuple(reversed([clean_call(c) for c in list(route or [])]))
                    out.setdefault((port_id, target, path), None)
                out[(port_id, target, current)] = last          # the last route was heard last_seen
        for key, (_first, last, _frames) in (self._path_stats(mh, only) if stats is None else stats).items():
            if last is not None and (out.get(key) or 0) < last:
                out[key] = last
        return out

    def _connects(self, mh, start, end, target=None) -> dict:
        """ {(port_id, target, path tuple): [connects, ok, last time, [(time, incoming, ok or None)]]}.
        Without target: grouped in the database (E5, MH.get_conn_hist_route_stats) if there is one - no list of
        single connects then; else (and for one target, route_detail) from the single entries. """
        if target is None:
            grouped = self._grouped(mh, start, end)
            if grouped is not None:
                return grouped
        out = {}
        by_call = getattr(mh, 'get_conn_hist_by_call', None) if target else None
        getter = by_call if callable(by_call) else getattr(mh, 'get_conn_hist_range', None)
        if not callable(getter):
            return out
        try:
            if getter is by_call:           # one station: index on the call instead of the whole range
                since, until = datetime.fromtimestamp(start), datetime.fromtimestamp(end)
                entries = [e for e in getter(target) or [] if clean_call(e.get('from_call', '')) == target
                           and isinstance(e.get('time'), datetime) and since <= e['time'] < until]
            else:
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

    def _grouped(self, mh, start, end):
        """ E5: connects per way from the database, None without it (MH.get_conn_hist_route_stats). The same
            period again within GROUPED_KEEP_S (kpis and routes of one reload) takes the last answer """
        now = time.monotonic()
        with self._memo_lock:
            memo = self._grouped_memo
            if memo is not None and memo[:3] == (id(mh), start, end) and now - memo[3] < GROUPED_KEEP_S:
                return {k: [v[0], v[1], v[2], list(v[3])] for k, v in memo[4].items()}
        out = self._grouped_read(mh, start, end)
        if out is not None:
            with self._memo_lock:
                self._grouped_memo = (id(mh), start, end, now, out)
            out = {k: [v[0], v[1], v[2], list(v[3])] for k, v in out.items()}
        return out

    def _grouped_read(self, mh, start, end):
        getter = getattr(mh, 'get_conn_hist_route_stats', None)
        if not callable(getter):
            return None
        try:
            rows = getter(datetime.fromtimestamp(start), datetime.fromtimestamp(end))
        except Exception:
            log_source_error(self.id, 'connect history (grouped)')
            return None
        if rows is None:
            return None
        out = {}
        for row in rows:
            path = tuple(clean_call(v) for v in str(row.get('via') or '').split(',') if clean_call(v))
            key = (row.get('port_id'), clean_call(row.get('from_call', '')), path)
            item = out.setdefault(key, [0, 0, None, []])
            item[0] += int(row.get('connects') or 0)
            item[1] += int(row.get('ok') or 0)
            when = _ts(row.get('last'))
            if when is not None and (item[2] is None or when > item[2]):
                item[2] = when
        for item in out.values():
            item[1] = min(item[1], item[0])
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
        conns = self._connects(mh, start, end, target=target).get(key)
        stats = self._path_stats(mh, only=(port_id, target))
        heard = self._heard(mh, stats, only=(port_id, target))
        first, _last, frames = stats.get(key, (None, None, None))
        rows = []
        for when, incoming, ok in (conns[3] if conns else [])[-DETAIL_MAX:]:
            state = 'ra_d_open' if ok is None else ('ra_d_ok' if ok else 'ra_d_failed')
            rows.append([when, 'ra_d_connect_in' if incoming else 'ra_d_connect_out', {'state': state}])
        if first is not None:
            rows.append([first, 'ra_d_path_first', {}])
        if key in heard and frames:
            rows.append([heard[key], 'ra_d_heard_n', {'n': frames}])
        elif key in heard:
            rows.append([heard[key], 'ra_d_heard', {}])
        rows.sort(key=lambda r: r[0] or 0)
        return {'chain': ['*'] + list(path) + [target], 'rows': rows,
                'facts': {'port': self._port_name(port_id), 'hops': len(path),
                          'connects': conns[0] if conns else 0, 'ok': conns[1] if conns else 0,
                          'heard': heard.get(key), 'first_heard': first, 'frames': frames}}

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

    def _alarm_events(self, mh, start, end):
        """ R41 S2: the station alarms of the MH history (dx_alarm_perma_hist, at most 500) as events """
        out = []
        for ent in list(dict(getattr(mh, 'dx_alarm_perma_hist', None) or {}).values()):
            ts = ent.get('ts') if isinstance(ent, dict) else None
            if not isinstance(ts, datetime):
                continue
            ts = ts.timestamp()
            if not start <= ts < end:
                continue
            call = str(ent.get('call_str', '') or '')
            args = {'target': call, 'reason': str(ent.get('reason', '') or '?'), 'port': ent.get('port_id'),
                    'source': str(ent.get('typ', '') or '')}
            for key, name in (('unseen_days', 'days'), ('dist', 'km'), ('pattern', 'pattern')):
                if ent.get(key):
                    args[name] = ent.get(key)
            out.append(Event(ts, 'station_alarm', 'ra_e_station_alarm', args, call, 'warn'))
        return out

    def events(self, start, end, kinds=None):
        """ E1: a station heard over a path it was not heard over before (first heard of every path but the
        oldest one; a direct path is its own kind). R41 S2: station alarms ('station_alarm'). """
        if kinds and not set(kinds) & {'path_new', 'path_direct', 'station_alarm'}:
            return []
        mh = self._mh()
        if mh is None:
            return []
        alarms = self._alarm_events(mh, start, end) if not kinds or 'station_alarm' in kinds else []
        if kinds and not set(kinds) & {'path_new', 'path_direct'}:
            return sorted(alarms, key=lambda ev: ev.ts)
        by_station = {}
        for (port_id, target, path), (first, _last, _frames) in self._path_stats(mh).items():
            if first is not None:
                by_station.setdefault((port_id, target), []).append((first, path))
        out = []
        for (port_id, target), paths in by_station.items():
            paths.sort()
            for first, path in paths[1:]:
                if not start <= first < end:
                    continue
                kind = 'path_new' if path else 'path_direct'
                if kinds and kind not in kinds:
                    continue
                title = 'ra_e_path_new' if path else 'ra_e_path_direct'
                out.append(Event(first, kind, title,
                                 {'target': target, 'path': '>'.join(path), 'port': port_id}, target, 'info'))
        return sorted(out + alarms, key=lambda ev: ev.ts)

    def facts(self):
        """ rules (R6, core/route_audit/rules.py): last_heard {call: epoch} = last time the MH heard a call
        itself (any port, every SSID on its own); A3 adds the heard paths of the rows. Memory only. """
        out = {'kind': self.route_kind, 'last_heard': {}}
        mh = self._mh()
        if mh is None:
            return out
        last = out['last_heard']
        for port_db in list((getattr(mh, 'MH_db', None) or {}).values()):
            for call, ent in list(port_db.items()):
                seen = getattr(ent, 'last_seen', None)
                if isinstance(seen, datetime):
                    ts = seen.timestamp()
                    key = str(call).replace('*', '')
                    if ts > last.get(key, 0.0):
                        last[key] = ts
        return out


def make(popt_core):
    if popt_core is None:
        return None

    def ports():
        return dict(popt_core.port_manager.ax25_ports)
    return Ax25RoutesProvider(get_mh=lambda: popt_core.get_MH, get_ports=ports)
