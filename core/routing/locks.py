"""All routing locks in one list for the GUI/CLI (PRIO 10: export/transit locks visible).

Sources (where a lock comes from), all read under db.lock by the worker:
  link_cfg   link config no_export_via / no_transit_with           (Peer)
  auto       autorouting switch lock_export / lock_transit, against all other links
             (Peer.lock_export_all / lock_transit_all; internal links are never locked)
  manual     manual lock of a way dest via neighbour (config check.blocked)
  check      route check: way found dead, locked until `until` (RouteCheck pairs)
  probation  route check: way counts `factor` times worse (RoutingDB.route_penalty)
  flap       flap damping (NETROM-110): ways over `link` count `factor` times worse until the link is calm

Kinds (what is locked):
  export   nodes learned via `other` are not announced to `link`
           (other '*' = via any other link; both=True: also the reverse direction)
  transit  no L3/NRR/IP frames between `link` and `other` (symmetric; '*' = any other link)
  route    the way to `dest` via neighbour `via` has local quality 0
  penalty  the way to `dest` via `via` counts `factor` times worse
  flap     every way over `link` counts `factor` times worse (only where another way exists), `until` = next halving

`since` is when PoPT first saw the lock (None: it already existed when PoPT started, e.g.
from the config); route check locks carry their own state time. The result is plain data
(dicts/lists/str/float), safe to hand to another thread.
"""
import time

ALL = '*'
EXPORT, TRANSIT, ROUTE, PENALTY, FLAP = 'export', 'transit', 'route', 'penalty', 'flap'
KINDS = (EXPORT, TRANSIT, ROUTE, PENALTY, FLAP)
SRC_LINK_CFG, SRC_AUTO, SRC_MANUAL, SRC_CHECK, SRC_PROBATION = 'link_cfg', 'auto', 'manual', 'check', 'probation'
SRC_FLAP = 'flap_damp'
SOURCES = (SRC_LINK_CFG, SRC_AUTO, SRC_MANUAL, SRC_CHECK, SRC_PROBATION, SRC_FLAP)
SEEN_MAX = 2000           # remembered first-seen times (old keys go first)


class LockSeen:
    """When each lock was first seen (worker, every 10 s and on every build)."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self.started = clock()
        self.first = True             # first observation: locks that exist now are older than PoPT
        self._seen = {}               # key -> time or None

    def observe(self, keys) -> dict:
        now = self._clock()
        keys = list(keys)
        current = {}
        for key in keys:
            if key in self._seen:
                current[key] = self._seen[key]
            else:
                current[key] = None if self.first else now
        self.first = False
        self._seen = current          # a lock that went away starts anew when it comes back
        if len(self._seen) > SEEN_MAX:
            self._seen = dict(list(self._seen.items())[-SEEN_MAX:])
        return dict(self._seen)

    def peek(self, keys) -> dict:
        """Like observe() but changes nothing (readers other than the worker, e.g. the CLI under
        db.lock): a lock the worker has not seen yet counts as new (now)."""
        now = self._clock()
        seen = dict(self._seen)
        return {key: seen[key] if key in seen else (None if self.first else now) for key in keys}


def _key(entry: dict) -> tuple:
    return (entry['kind'], entry['source'], entry['link'], entry['other'], entry['dest'], entry['via'])


def _entry(kind, source, link='', other='', dest='', via='', **extra) -> dict:
    out = dict(kind=kind, source=source, link=link, other=other, dest=dest, via=via, both=False,
               since=None, until=0.0, factor=0, state='')
    out.update(extra)
    return out


def collect(peers, check=None, db=None) -> list:
    """Entries without times, sorted. peers: Peer objects (or dicts with the same keys)."""
    def get(p, name, default=None):
        return p.get(name, default) if isinstance(p, dict) else getattr(p, name, default)

    out = []
    for peer in peers:
        call = get(peer, 'call', '')
        if not call:
            continue
        internal = bool(get(peer, 'internal', False))
        if get(peer, 'lock_export_all', False) and not internal:
            out.append(_entry(EXPORT, SRC_AUTO, call, ALL, both=True))
        if get(peer, 'lock_transit_all', False) and not internal:
            out.append(_entry(TRANSIT, SRC_AUTO, call, ALL, both=True))
        for other in sorted(get(peer, 'no_export_via', ()) or ()):
            out.append(_entry(EXPORT, SRC_LINK_CFG, call, other))
        if get(peer, 'export_self_only', False):
            out.append(_entry(EXPORT, SRC_LINK_CFG, ALL, call, self_only=True))
        if get(peer, 'transit_self_only', False):
            out.append(_entry(TRANSIT, SRC_LINK_CFG, call, ALL, both=True, self_only=True))
        for other in sorted(get(peer, 'no_transit_with', ()) or ()):
            out.append(_entry(TRANSIT, SRC_LINK_CFG, call, other, both=True))
    manual = set()
    if check is not None:
        manual = {tuple(pair) for pair in (check.cfg.get('blocked', []) or [])}
        for dest, nbr in sorted(manual):
            out.append(_entry(ROUTE, SRC_MANUAL, dest=dest, via=nbr))
        for (dest, nbr), state in list(check.pairs.items()):
            if state.blocked and (dest, nbr) not in manual:
                until = state.since + state.lock if state.lock else 0.0
                out.append(_entry(ROUTE, SRC_CHECK, dest=dest, via=nbr, since=state.since, until=until,
                                  state=state.state, level=state.level))
    if db is not None:
        listed = {(e['dest'], e['via']) for e in out if e['kind'] == ROUTE}
        for (dest, nbr), penalty in sorted(getattr(db, 'route_penalty', {}).items()):
            state = check.pairs.get((dest, nbr)) if check is not None else None
            out.append(_entry(PENALTY, SRC_PROBATION, dest=dest, via=nbr, factor=int(penalty[0]),
                              since=(state.step_since or None) if state is not None else None))
        for (dest, nbr) in sorted(getattr(db, 'route_blocks', {})):
            if (dest, nbr) not in listed:   # block without a known cause (e.g. check effect off)
                out.append(_entry(ROUTE, SRC_CHECK, dest=dest, via=nbr))
        damp = getattr(db, 'flap_damp', None)
        for row in (damp.rows() if damp is not None and getattr(damp, 'damped', None) else ()):
            out.append(_entry(FLAP, SRC_FLAP, link=row['call'], factor=int(row['factor']), since=row['since'],
                              until=row['next'], port=row['port']))
    return out


def summarize(entries: list) -> dict:
    """Per link and per destination: what is locked (codes readable without colour).
    links[call]: export_in (gets not all nodes), export_out (its nodes not announced everywhere),
                 transit, routes (blocked ways via this link), penalties, codes
    dests[call]: routes, penalties, vias (neighbours with a lock), codes"""
    links, dests = {}, {}

    def link(call):
        return links.setdefault(call, dict(export_in=False, export_out=False, transit=False,
                                           routes=0, penalties=0, flap=0, codes=''))

    for e in entries:
        if e['kind'] == EXPORT and e.get('self_only'):
            link(e['other'])['export_out'] = True      # only the neighbour itself goes out
        elif e['kind'] == EXPORT:
            link(e['link'])['export_in'] = True
            if e['both']:
                link(e['link'])['export_out'] = True
            if e['other'] != ALL:
                link(e['other'])['export_out'] = True
        elif e['kind'] == TRANSIT:
            link(e['link'])['transit'] = True
            if e['other'] != ALL:
                link(e['other'])['transit'] = True
        elif e['kind'] == FLAP:
            link(e['link'])['flap'] = max(link(e['link'])['flap'], int(e.get('factor', 0)))
        elif e['kind'] in (ROUTE, PENALTY):
            name = 'routes' if e['kind'] == ROUTE else 'penalties'
            link(e['via'])[name] += 1
            dest = dests.setdefault(e['dest'], dict(routes=0, penalties=0, vias=[], codes=''))
            dest[name] += 1
            if e['via'] not in dest['vias']:
                dest['vias'].append(e['via'])
    for item in links.values():
        item['codes'] = codes(item)
    for item in dests.values():
        item['codes'] = codes(item)
    return dict(links=links, dests=dests)


def codes(item: dict) -> str:
    """Short text marks, e.g. 'E< E> T R2 P1' (E< gets not all nodes, E> its nodes are held back,
    T transit lock, R blocked ways, P ways on probation, Fx flap-damped link with its factor)."""
    parts = []
    if item.get('export_in'):
        parts.append('E<')
    if item.get('export_out'):
        parts.append('E>')
    if item.get('transit'):
        parts.append('T')
    if item.get('routes'):
        parts.append(f'R{item["routes"]}')
    if item.get('penalties'):
        parts.append(f'P{item["penalties"]}')
    if item.get('flap'):
        parts.append(f'Fx{item["flap"]}')
    return ' '.join(parts)


def build(peers, check=None, db=None, seen: LockSeen = None, observe: bool = True) -> dict:
    """Snapshot part 'locks': {entries, links, dests, started}. observe=False: read the
    first-seen times only (any reader under db.lock; the worker keeps them up to date)."""
    entries = collect(peers, check, db)
    if seen is not None:
        keys = [_key(e) for e in entries]
        times = seen.observe(keys) if observe else seen.peek(keys)
        for e in entries:
            if e['since'] is None:
                e['since'] = times.get(_key(e))
    out = summarize(entries)
    out['entries'] = entries
    out['started'] = seen.started if seen is not None else 0.0
    return out


def for_link(locks: dict, call: str) -> list:
    """Entries that concern this link (as link, other side or neighbour of a way)."""
    return [e for e in (locks or {}).get('entries', [])
            if call in (e['link'], e['other'], e['via']) or (e['other'] == ALL and e['link'] != call
                                                             and e['kind'] in (EXPORT, TRANSIT))]


def for_dest(locks: dict, dest: str) -> list:
    return [e for e in (locks or {}).get('entries', []) if e['dest'] == dest]


def for_call(locks: dict, call: str, is_link: bool = None) -> list:
    """Entries that concern `call` as a link or as a destination (CLI ROUTING LOCKS <call>).
    The '*' locks of other links concern only a link (is_link None: a link with own locks)."""
    if is_link is None:
        is_link = call in (locks or {}).get('links', {})
    as_link = for_link(locks, call) if is_link else \
        [e for e in (locks or {}).get('entries', []) if call in (e['link'], e['other'], e['via'])]
    picked = {id(e) for e in for_dest(locks, call)} | {id(e) for e in as_link}
    return [e for e in (locks or {}).get('entries', []) if id(e) in picked]
