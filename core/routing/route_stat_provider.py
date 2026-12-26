"""
    PoPT - route audit provider 'netrom_routes': NET/ROM routes per destination (PRIO 73 R3,
    planung/ROUTEN_AUDIT/PLAN.md, spec doc/specs/route_audit_spec.txt section 1).

    One row per (destination, neighbour) the routing knows: the best route and the alternatives.
    Sources, all read only and without the routing db.lock (NETROM-50):
      * the snapshot the routing worker publishes (engine.latest_snapshot(), parts nodes and check)
      * the last good NRR path per destination (engine.check.paths, copied)
      * the routing history (core/routing/history.load_history, file I/O, statistics hub thread):
        'best' events (E2: change of the best neighbour), node+/node-, link and check events
    Rows: core/statistics/provider.ROUTE_COLUMNS. NET/ROM counts no connects per route: connects and ok
    are None; quality is the NET/ROM quality of the route (0..255) in percent.
    Table NEIGHBOUR_TABLE (B14, live findings of the route audit, columns route_findings.NEIGHBOUR_COLUMNS):
    per neighbour the counters of the hour records (history.py, B14 fields) of the hours that overlap the
    range: files, the closed hours in memory and the running hour; pingpong from the 'best' events.
    Core module: no Tk, Python >= 3.8.
"""
import time

from core.routing.history import LINK_KINDS, NEIGHBOUR_KINDS, load_history, parse_best
from core.statistics.route_findings import NEIGHBOUR_COLUMNS, NEIGHBOUR_TABLE
from core.statistics.types import ColumnDef, Kpi, Table, TableDef

try:
    from core.statistics.provider import RouteProvider
except ImportError:                     # tree without route audit R1 (DEV-Statistik 7c83f4cc)
    from core.statistics.provider import StatProvider as RouteProvider

DETAIL_MAX = 100            # events listed in route_detail
FLAP_DAY = 6                # best neighbour changes per destination in 24 h that count as flapping (rule N1)
DAY = 86400.0
SNAP_NEED = ('nodes', 'check')     # snapshot parts the route audit reads
SNAP_WAIT_S = 2.5           # wait at most this long for a snapshot with them (hub thread)
SNAP_POLL_S = 0.05
DEAD = 'dead'               # route_check state
HOUR = 3600.0
PINGPONG_MIN = 3            # changes of a destination's best neighbour within one hour, only between two


# NEIGHBOUR_COLUMNS: (column, title key, unit, CLI label)
NEIGHBOUR_DEFS = (('nbr', 'ra_lb_c_nbr', 'text', 'Neighbour'), ('port', 'ra_c_port', 'text', 'Port'),
                  ('tries', 'ra_lb_c_tries', 'count', 'Tries'), ('tries_failed', 'ra_lb_c_failed', 'count', 'Failed'),
                  ('ups', 'ra_lb_c_ups', 'count', 'Ups'), ('downs', 'ra_lb_c_downs', 'count', 'Downs'),
                  ('flaps', 'ra_lb_c_flaps', 'count', 'Flaps'), ('echo', 'ra_lb_c_echo', 'count', 'Echo'),
                  ('pingpong', 'ra_lb_c_pingpong', 'count', 'Ping-pong'), ('p11', 'ra_lb_c_p11', 'count', 'P11'),
                  ('last', 'ra_c_last', 'time', 'Last'), ('peak_h', 'ra_lb_c_flaps', 'count', 'Flaps/h max'),
                  # PRIO 96 9.3 (ROUTING_STABILITAET.md): stability counters, '-' (None) for hours without a record
                  ('tnn64', 'ra_lb_c_tnn64', 'count', 'TNN64'), ('p3', 'ra_lb_c_p3', 'count', 'P3'),
                  ('p4', 'ra_lb_c_p4', 'count', 'P4'), ('p5', 'ra_lb_c_p5', 'count', 'P5'),
                  ('out_refused', 'ra_lb_c_out_refused', 'count', 'Refused'),
                  ('flood', 'ra_lb_c_flood', 'count', 'Flood'),
                  ('hold_unreach', 'ra_lb_c_hold_unreach', 'count', 'Held'),
                  ('hold_s', 'ra_lb_c_hold_s', 'count', 'Held s'),
                  ('demoted_h', 'ra_lb_c_demoted_h', 'count', 'Demoted h'))
assert tuple(d[0] for d in NEIGHBOUR_DEFS) == NEIGHBOUR_COLUMNS


def route_id(dest: str, peer: str, port_id) -> str:
    return f'{dest}|{peer}|{port_id}'


def split_id(rid: str):
    """ 'dest|peer|port' -> (dest, peer, port_id or None) """
    parts = str(rid or '').split('|')
    if len(parts) != 3:
        return '', '', None
    try:
        port_id = int(parts[2])
    except ValueError:
        port_id = None
    return parts[0], parts[1], port_id


def percent(quality) -> float:
    return round(max(0, min(255, int(quality or 0))) / 255.0 * 100.0, 1)


class NetRomRoutesProvider(RouteProvider):
    id = 'netrom_routes'
    title_key = 'ra_kind_netrom'
    order = 30
    public = False                  # call signs of nodes and neighbours
    area = 'routes'
    route_kind = 'netrom'

    def __init__(self, get_engine, get_ports=None, clock=time.time, loader=load_history):
        """get_engine() -> RoutingEngine or None; loader(path, since, until, events) -> dict."""
        self._get_engine = get_engine
        self._get_ports = get_ports or (lambda: {})
        self._clock = clock
        self._load = loader

    # ---------------------------------------------------------------- helpers
    def _engine(self):
        try:
            return self._get_engine()
        except Exception:  # no routing / no snapshot: the window shows nothing, hub logs provider errors
            return None

    def _snapshot(self):
        """Worker snapshot with nodes and check (no lock), None if the worker published none in time.
        The worker builds only the parts asked for within SNAP_WANT_TTL (3 s); the window asks every 60 s, so
        the last snapshot mostly lacks the nodes ('nodes' is then an empty list, snap['parts'] tells). Wait up
        to SNAP_WAIT_S for one with them (hub thread, never the core thread) instead of answering 'no routes'
        (user find 24.12.: the route audit emptied its NET/ROM tables on refresh)."""
        engine = self._engine()
        if engine is None:
            return {}
        deadline = time.monotonic() + SNAP_WAIT_S
        try:
            while True:
                engine.want_snapshot(*SNAP_NEED)
                snap = engine.latest_snapshot()
                parts = (snap or {}).get('parts')
                if snap is not None and (parts is None or set(SNAP_NEED) <= set(parts)):
                    return snap             # parts None: an engine without the marker (tests, older ones)
                if time.monotonic() >= deadline:
                    return None
                time.sleep(SNAP_POLL_S)
        except Exception:  # no routing / no snapshot: the window shows nothing, hub logs provider errors
            return {}

    def _paths(self) -> dict:
        """{dest: [hop, ...]} last good NRR paths (copy without lock; the worker replaces entries)."""
        engine = self._engine()
        paths = getattr(getattr(engine, 'check', None), 'paths', None) or {}
        for _ in range(3):
            try:
                return {dest: list(path) for dest, path in list(paths.items())}
            except RuntimeError:            # changed by the worker meanwhile
                continue
        return {}

    def _events(self, start, end) -> list:
        engine = self._engine()
        history = getattr(engine, 'history', None) if engine is not None else None
        path = getattr(history, 'path', '')
        if not path:
            return []
        try:
            data = self._load(path, start, end, events=True)
        except Exception:  # no routing / no snapshot: the window shows nothing, hub logs provider errors
            return []
        return [e for e in data.get('events', []) or [] if start <= e.get('t', 0) < end]

    def _port_name(self, port_id) -> str:
        if port_id is None or port_id < 0:
            return ''
        try:
            port = (self._get_ports() or {}).get(port_id)
        except Exception:  # no routing / no snapshot: the window shows nothing, hub logs provider errors
            port = None
        name = getattr(port, 'portname', '') or ''
        return f'{port_id} {name}'.strip()

    def _check_states(self, snap) -> dict:
        """{(dest, neighbour): route_check state} of the pairs that are not ok"""
        pairs = (snap.get('check') or {}).get('pairs', []) or []
        return {(p.get('dest', ''), p.get('nbr', '')): p.get('state', '') for p in pairs}

    @staticmethod
    def best_changes(events) -> dict:
        """{dest: changes of the best neighbour} of 'best' events (+n counts the ones not logged)"""
        out = {}
        for ev in events:
            if ev.get('k') != 'best':
                continue
            dest, _old, _new, more = parse_best(ev.get('x', ''))
            if dest:
                out[dest] = out.get(dest, 0) + 1 + more
        return out

    # ---------------------------------------------------------------- description
    def available(self):
        engine = self._engine()
        if engine is None:
            return False, 'stat_no_routing'
        return True, ''

    def tables(self):
        return [TableDef('routes', 'ra_t_routes', [
            ColumnDef('target', 'ra_c_target', 'text', cli_label='Target'),
            ColumnDef('path', 'ra_c_path', 'text', cli_label='Path'),
            ColumnDef('port', 'ra_c_port', 'text', cli_label='Port'),
            ColumnDef('last', 'ra_c_last', 'time', cli_label='Last'),
            ColumnDef('heard', 'ra_c_heard', 'time', cli_label='Heard'),
            ColumnDef('connects', 'ra_c_connects', 'count', cli_label='Connects'),
            ColumnDef('ok', 'ra_c_ok', 'count', cli_label='OK'),
            ColumnDef('quality', 'ra_c_quality', 'percent', cli_label='Quality')], public=False),
            TableDef(NEIGHBOUR_TABLE, 'ra_t_suspect_neighbours', [
                ColumnDef(col, key, unit, cli_label=label) for col, key, unit, label in NEIGHBOUR_DEFS],
                default_sort='nbr', public=False)]

    # ---------------------------------------------------------------- reading
    def _rows(self, filters=None):
        """ route rows of the snapshot, None without one (the window keeps what it shows) """
        snap = self._snapshot()
        if snap is None:
            return None
        filters = filters or {}
        want_port = str(filters.get('port') or '')
        needle = str(filters.get('search') or '').strip().upper()
        rows = []
        for node in snap.get('nodes', []) or []:
            dest = node.get('call', '')
            for route in node.get('routes', []) or []:
                peer, port_id = route.get('peer', ''), route.get('port_id')
                path = [peer] if peer and peer != dest else []
                port = self._port_name(port_id)
                if want_port and want_port != str(port_id) and want_port != port:
                    continue
                if needle and needle not in dest and needle not in peer and needle not in str(node.get('alias', '')):
                    continue
                updated = route.get('updated') or None
                rows.append([route_id(dest, peer, port_id), dest, path, port, updated, updated, None, None,
                             percent(route.get('quality'))])
        rows.sort(key=lambda r: (r[1], -(r[8] or 0)))
        return rows

    # ---------------------------------------------------------------- RouteProvider
    def routes(self, start, end, filters=None):
        if self._engine() is None:
            return None
        rows = self._rows(filters)
        return None if rows is None else Table('routes', rows)

    def route_detail(self, rid, start, end):
        dest, peer, port_id = split_id(rid)
        if not dest or self._engine() is None:
            return None
        snap = self._snapshot()
        if snap is None:
            return None
        node = next((n for n in snap.get('nodes', []) or [] if n.get('call') == dest), None)
        route = next((r for r in (node or {}).get('routes', []) or [] if r.get('peer') == peer), None)
        nrr = self._paths().get(dest, [])
        hops = nrr if nrr and nrr[0] == peer else ([peer] if peer and peer != dest else [])
        if hops and hops[-1] == dest:
            hops = hops[:-1]
        rows = []
        for ev in self._events(start, end):
            kind, text, link = ev.get('k', ''), str(ev.get('x', '')), ev.get('l', '')
            if kind == 'best' and parse_best(text)[0] == dest:
                _d, old, new, more = parse_best(text)
                rows.append([ev.get('t'), 'ra_d_nr_best', {'old': old or '-', 'new': new or '-', 'more': more}])
            elif kind in ('node+', 'node-') and text.split(' ', 1)[0] == dest:
                rows.append([ev.get('t'), 'ra_d_nr_node_up' if kind == 'node+' else 'ra_d_nr_node_down', {}])
            elif kind == 'link' and peer and link == peer:
                rows.append([ev.get('t'), 'ra_d_nr_link', {'text': text}])
            elif kind == 'check' and dest in text.split():
                rows.append([ev.get('t'), 'ra_d_nr_check', {'text': text}])
        rows.sort(key=lambda r: r[0] or 0)
        changes = self.best_changes(self._events(max(start, end - DAY), end)).get(dest, 0)
        facts = {'port': self._port_name(port_id), 'hops': (route or {}).get('lt', 0),
                 'best': bool(node and node.get('best_peer') == peer),
                 'quality': (route or {}).get('quality'), 'reported': (route or {}).get('route_quality'),
                 'check': self._check_states(snap).get((dest, peer), 'ok'),
                 'best_changes_24h': changes, 'alias': (node or {}).get('alias', '')}
        return {'chain': ['*'] + list(hops) + [dest], 'rows': rows[-DETAIL_MAX:], 'facts': facts}

    # ---------------------------------------------------------------- neighbour table (B14)
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != NEIGHBOUR_TABLE or self._engine() is None:
            return None
        return Table(NEIGHBOUR_TABLE, self.neighbour_rows(start, end)[:max(1, int(limit or 200))])

    def _hour_records(self, start, end) -> tuple:
        """(hour records overlapping [start, end) by hour start, events in [start, end)): files, then the
        closed hours in memory, then the running hour (its neighbour counters only)."""
        engine = self._engine()
        history = getattr(engine, 'history', None)
        records, events = {}, []
        path = getattr(history, 'path', '')
        if path and getattr(history, 'enabled', False):
            try:
                data = self._load(path, start - HOUR, end, events=True) or {}
            except Exception:  # unreadable history: the table shows the hours in memory
                data = {}
            for rec in data.get('hours', []) or []:
                records[rec.get('t', 0)] = rec
            events = [e for e in data.get('events', []) or [] if start <= e.get('t', 0) < end]
        for _ in range(3):
            try:
                recent = list(getattr(history, 'recent', None) or [])
                break
            except RuntimeError:            # the worker closed an hour meanwhile
                recent = []
        for rec in recent:
            records[rec.get('t', 0)] = rec
        hour = getattr(history, 'hour', None)
        if hour is not None and hasattr(hour, 'neighbour_counts'):
            live = hour.neighbour_counts()
            records[hour.start] = dict(t=hour.start, links=live,
                                       echo={k: v.get('echo', 0) for k, v in live.items() if v.get('echo')})
        out = [r for t, r in sorted(records.items()) if t + HOUR > start and t < end]
        return out, events

    def _peers(self) -> dict:
        """{call: port_id} of the configured / known neighbours (snapshot part 'peers', no lock)."""
        engine = self._engine()
        try:
            engine.want_snapshot('peers')
            snap = engine.latest_snapshot() or {}
        except Exception:  # no routing / no snapshot: only the neighbours in the history
            snap = {}
        return {p.get('call'): p.get('port_id') for p in snap.get('peers', []) or [] if p.get('call')}

    @staticmethod
    def pingpong_counts(events) -> dict:
        """{neighbour: target-hours}: per destination and clock hour, the best neighbour changed at least
        PINGPONG_MIN times ('+n' included) and only between the same two neighbours (never unreachable)."""
        per = {}
        for ev in events:
            if ev.get('k') != 'best':
                continue
            dest, old, new, more = parse_best(ev.get('x', ''))
            if not dest:
                continue
            entry = per.setdefault((dest, int(ev.get('t', 0) // HOUR)), [set(), 0])
            entry[0].update((old, new))
            entry[1] += 1 + more
        out = {}
        for calls, changes in per.values():
            if changes >= PINGPONG_MIN and len(calls) == 2 and '' not in calls:
                for call in calls:
                    out[call] = out.get(call, 0) + 1
        return out

    def neighbour_rows(self, start, end) -> list:
        """Rows in NEIGHBOUR_COLUMNS order, sorted by neighbour."""
        records, events = self._hour_records(start, end)
        peers = self._peers()
        sums, peak, failed = {}, {}, {}
        for rec in records:
            links = rec.get('links', {}) or {}
            echo = rec.get('echo', {}) or {}
            for call in set(links) | set(echo):
                kinds = links.get(call, {}) or {}
                if not any(kinds.get(k) for k in NEIGHBOUR_KINDS) and not echo.get(call) and call not in peers:
                    continue            # a link of other counters only (rtt, flap of nodes), not a neighbour
                total = sums.setdefault(call, dict.fromkeys(NEIGHBOUR_KINDS + ('echo',), 0))
                for k in NEIGHBOUR_KINDS:
                    total[k] += int(kinds.get(k, 0) or 0)
                total['echo'] += int(echo.get(call, 0) or 0)
                peak[call] = max(peak.get(call, 0), int(kinds.get('l_flap', 0) or 0))
                failed[call] = failed.get(call, 0) + max(0, int(kinds.get('l_try', 0) or 0)
                                                         - int(kinds.get('l_up_out', 0) or 0))
        last, port_seen = {}, {}
        for ev in events:
            link = ev.get('l', '')
            if ev.get('k') in LINK_KINDS and link:
                last[link] = max(last.get(link, 0), ev.get('t', 0))
                text = str(ev.get('x', ''))
                if ' port ' in text:
                    port_seen[link] = text.split(' port ', 1)[1].split(' ', 1)[0].rstrip(':')
        pingpong = self.pingpong_counts(events)
        stab = self._stab_sums(records)
        rows = []
        for call in sorted(set(sums) | set(peers) | set(pingpong)):
            total = sums.get(call) or dict.fromkeys(NEIGHBOUR_KINDS + ('echo',), 0)
            port_id = peers.get(call)
            if port_id is None:
                try:
                    port_id = int(port_seen.get(call, ''))
                except ValueError:
                    port_id = None
            rows.append([call, self._port_name(port_id), total['l_try'], failed.get(call, 0), total['l_up'],
                         total['l_down'], total['l_flap'], total['echo'], pingpong.get(call, 0), None,
                         last.get(call) or None, peak.get(call, 0)] + stab(call, port_id))
        return rows

    def _stab_sums(self, records):
        """ PRIO 96 9.3: fn(call, port_id) -> the STAB_COLUMNS values summed over the hours with a stability
        record; all None ('-') when no hour of the range has one (before R68, mode off) """
        from core.statistics.route_findings import STAB_COLUMNS
        rows = [rec.get('stability') for rec in records]
        rows = [r for r in rows if isinstance(r, dict) and r]
        live = getattr(self._engine(), 'stability', None)
        if live is not None and records:
            try:
                cur = live.record_for(int(records[-1].get('t', 0) // HOUR))
                if cur and not isinstance(records[-1].get('stability'), dict):
                    rows.append(cur)        # the running hour
            except Exception:  # noqa: BLE001  stability: counting never acts, send checks fail closed
                pass
        if not rows:
            return lambda call, port_id: [None] * len(STAB_COLUMNS)
        sums = {}
        for rec in rows:
            for key, row in (rec.get('nbr') or {}).items():
                c, _sep, p = str(key).rpartition('|')
                total = sums.setdefault(c, {})
                for col in STAB_COLUMNS:
                    src = 'demoted' if col == 'demoted_h' else col
                    total[col] = total.get(col, 0) + int((row or {}).get(src, 0) or 0)

        def values(call, port_id):
            total = sums.get(call, {})
            return [total.get(col, 0) for col in STAB_COLUMNS]
        return values

    def kpis(self, start, end):
        if self._engine() is None:
            return []
        snap = self._snapshot()
        if snap is None:
            return None                 # no snapshot in time: the window keeps its tiles
        nodes = snap.get('nodes', []) or []
        alt = [n for n in nodes if sum(1 for r in n.get('routes', []) or [] if r.get('quality')) >= 2]
        changes = self.best_changes(self._events(start, end))
        dead = [k for k, state in self._check_states(snap).items() if state == DEAD]
        return [Kpi('destinations', 'ra_k_nr_destinations', float(len(nodes)), 'count', cli_label='Dest',
                    public=False),
                Kpi('alternatives', 'ra_k_nr_alternatives', float(len(alt)), 'count', cli_label='Alt',
                    public=False),
                Kpi('best_changes', 'ra_k_nr_best_changes', float(sum(changes.values())), 'count',
                    cli_label='Best chg', public=False),
                Kpi('dead', 'ra_k_nr_dead', float(len(dead)), 'count', severity='warn' if dead else 'ok',
                    cli_label='Dead', public=False)]

    def facts(self):
        """Rules (R6): N1 flapping (best changes in 24 h >= FLAP_DAY), N3 dead pairs ('check': state, since
        when, blocked), N4 'suspects' (per neighbour: changes in 24 h it took part in, destinations), N5
        'pingpong' (destinations whose changes in 24 h ran only between two neighbours, with their current
        quality). Memory only: best changes kept by the worker (engine.best, since the start), no file I/O.
        Read only diagnosis: the routing does not act on it."""
        now = self._clock()
        best = getattr(self._engine(), 'best', None)
        history, changes = {}, {}
        try:
            if best is not None and hasattr(best, 'changes'):
                history = best.changes(now - DAY)
                changes = {dest: len(items) for dest, items in history.items()}
            elif best is not None:
                changes = best.counts(now - DAY)        # tracker without neighbours: N4/N5 stay empty
        except Exception:  # no routing / no snapshot: the window shows nothing, hub logs provider errors
            history, changes = {}, {}
        snap = self._snapshot()
        if snap is None:
            return None                 # no snapshot in time: the engine keeps its last NET/ROM findings
        return {'kind': self.route_kind,
                'best_changes_24h': changes,
                'flapping': sorted(d for d, n in changes.items() if n >= FLAP_DAY),
                'check': self._check_facts(snap),
                'suspects': self.suspects(history),
                'pingpong': self.pingpong(history, snap)}

    @staticmethod
    def _check_facts(snap) -> dict:
        """{'dest|neighbour': {'state', 'since' (epoch the state began), 'blocked'}} of the route check pairs"""
        out = {}
        for p in (snap.get('check') or {}).get('pairs', []) or []:
            out[f"{p.get('dest', '')}|{p.get('nbr', '')}"] = {
                'state': p.get('state', ''), 'since': float(p.get('since') or 0.0), 'blocked': bool(p.get('blocked'))}
        return out

    @staticmethod
    def suspects(history: dict) -> dict:
        """{neighbour: {'changes': n, 'dests': m}}: changes of the best neighbour it took part in (from or to
        it) and the number of destinations they concern."""
        out = {}
        for dest, items in history.items():
            for _t, old, new in items:
                for call in {old, new} - {''}:
                    entry = out.setdefault(call, {'changes': 0, 'dests': set()})
                    entry['changes'] += 1
                    entry['dests'].add(dest)
        return {call: {'changes': e['changes'], 'dests': len(e['dests'])} for call, e in sorted(out.items())}

    @staticmethod
    def pingpong(history: dict, snap) -> list:
        """[{'dest', 'a', 'qa', 'b', 'qb', 'changes'}]: destinations with at least two changes, all between the
        same two neighbours (never unreachable); qa / qb their current route quality (0..255, None unknown)."""
        nodes = {n.get('call'): n for n in snap.get('nodes', []) or []}
        out = []
        for dest, items in sorted(history.items()):
            calls = set()
            for _t, old, new in items:
                calls.update((old, new))
            if len(items) < 2 or '' in calls or len(calls) != 2:
                continue
            a, b = sorted(calls)
            quality = {r.get('peer'): r.get('quality') for r in (nodes.get(dest) or {}).get('routes', []) or []}
            out.append({'dest': dest, 'a': a, 'qa': quality.get(a), 'b': b, 'qb': quality.get(b),
                        'changes': len(items)})
        return out


def make(popt_core):
    if popt_core is None:
        return None

    def ports():
        return dict(popt_core.port_manager.ax25_ports)
    return NetRomRoutesProvider(get_engine=lambda: popt_core.get_routing_engine(), get_ports=ports)
