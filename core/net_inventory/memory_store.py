"""Network inventory: store in memory with the interface DEV-DB builds in sql_db (PRIO 63 part A).

Reference for the semantics of each method (planung/NETZ_LAGEBILD/SKIZZE.md section 3) and the store of the
B1 tests. Not for production: nothing is kept across a restart. Thread-safe by one lock.
"""
import threading


class MemoryStore:
    def __init__(self):
        self._lock = threading.Lock()
        self.station = {}           # callsign -> row
        self.seen_day = {}          # (day, callsign, src, port_id) -> row
        self.link = {}              # (a, b, kind, port_id) -> row
        self.link_day = {}          # (day, a, b, kind) -> row
        self.pos_hist = {}          # (callsign, ts) -> row
        self.events = []
        self.node_profile = {}      # callsign -> row (T1)
        self.ports = {}             # port_id -> name
        self.calls = []             # method names in call order (tests)

    def _log(self, name):
        self.calls.append(name)

    _METHODS = {'net_station': 'net_station_upsert', 'net_seen_day': 'net_seen_day_add',
                'net_pos_hist': 'net_pos_hist_add', 'net_event': 'net_event_add', 'net_link': 'net_link_upsert',
                'net_link_day': 'net_link_day_add', 'net_node_profile': 'net_node_profile_upsert'}

    def net_inventory_write(self, tables: dict):
        """ One transaction: {table name: rows} for net_station, net_seen_day, net_pos_hist, net_event,
            net_link, net_link_day. All or nothing (here: checked first, then applied). """
        unknown = set(tables) - set(self._METHODS)
        if unknown:
            raise ValueError(f'unknown tables {sorted(unknown)}')
        self._log('net_inventory_write')
        written = 0
        for name in ('net_station', 'net_node_profile', 'net_seen_day', 'net_pos_hist', 'net_event', 'net_link',
                     'net_link_day'):
            if tables.get(name):
                getattr(self, self._METHODS[name])(tables[name])
                written += len(tables[name])
        return written          # like the DB methods (DB>USERDB-4): rows written, None = DB off

    def net_station_get(self, callsigns) -> dict:
        with self._lock:
            self._log('net_station_get')
            return {c: dict(self.station[c]) for c in callsigns if c in self.station}

    def net_station_upsert(self, rows):
        with self._lock:
            self._log('net_station_upsert')
            for r in rows:
                r = dict(r)
                add = r.pop('seen_n_add', 0) or 0
                old = self.station.get(r['callsign'])
                if old is None:
                    r['seen_n'] = add
                    self.station[r['callsign']] = r
                    continue
                for key in ('first_seen',):
                    if old.get(key) is not None and r.get(key) is not None:
                        r[key] = min(old[key], r[key])
                if old.get('last_seen') is not None and r.get('last_seen') is not None:
                    r['last_seen'] = max(old['last_seen'], r['last_seen'])
                r['seen_n'] = (old.get('seen_n') or 0) + add
                old.update(r)

    def net_seen_day_add(self, rows):
        with self._lock:
            self._log('net_seen_day_add')
            for r in rows:
                key = (r['day'], r['callsign'], r['src'], r['port_id'])
                old = self.seen_day.get(key)
                if old is None:
                    self.seen_day[key] = dict(r)
                    continue
                old['n'] += r['n']
                old['first_ts'] = min(old['first_ts'], r['first_ts'])
                old['last_ts'] = max(old['last_ts'], r['last_ts'])
                for k in ('frames', 'bytes'):
                    if r.get(k) is not None:
                        old[k] = (old.get(k) or 0) + r[k]

    def net_link_upsert(self, rows):
        with self._lock:
            self._log('net_link_upsert')
            for r in rows:
                key = (r['a'], r['b'], r['kind'], r['port_id'])
                old = self.link.get(key)
                if old is None:
                    self.link[key] = dict(r)
                    continue
                old['first_seen'] = min(old['first_seen'], r['first_seen'])
                old['last_seen'] = max(old['last_seen'], r['last_seen'])
                old['n'] += r['n']
                if r.get('quality') is not None:
                    old['quality'] = r['quality']
                old['src'] = r['src']

    def net_link_day_add(self, rows):
        with self._lock:
            self._log('net_link_day_add')
            for r in rows:
                key = (r['day'], r['a'], r['b'], r['kind'])
                old = self.link_day.get(key)
                if old is None:
                    self.link_day[key] = dict(r)
                    continue
                old['n'] += r['n']
                old['first_ts'] = min(old['first_ts'], r['first_ts'])
                old['last_ts'] = max(old['last_ts'], r['last_ts'])
                for k, fn in (('q_min', min), ('q_max', max)):
                    if r.get(k) is not None:
                        old[k] = r[k] if old.get(k) is None else fn(old[k], r[k])
                if r.get('q_last') is not None:
                    old['q_last'] = r['q_last']

    def net_pos_hist_add(self, rows):
        with self._lock:
            self._log('net_pos_hist_add')
            for r in rows:
                self.pos_hist[(r['callsign'], r['ts'])] = dict(r)

    def net_node_profile_upsert(self, rows):
        """ T1: the core writes the whole row (all columns 'set'), DB keeps first_seen min / last_seen max """
        with self._lock:
            self._log('net_node_profile_upsert')
            for r in rows:
                old = self.node_profile.get(r['callsign'], {})
                row = dict(old, **r)
                for col, fn in (('first_seen', min), ('last_seen', max)):
                    vals = [v for v in (old.get(col), r.get(col)) if v is not None]
                    row[col] = fn(vals) if vals else None
                self.node_profile[r['callsign']] = row

    def net_node_profile_get(self, callsigns) -> dict:
        with self._lock:
            self._log('net_node_profile_get')
            return {c: dict(self.node_profile[c]) for c in callsigns if c in self.node_profile}

    def net_event_add(self, rows):
        with self._lock:
            self._log('net_event_add')
            self.events.extend(dict(r) for r in rows)

    def net_port_sync(self, ports):
        with self._lock:
            self._log('net_port_sync')
            self.ports = dict(ports)
