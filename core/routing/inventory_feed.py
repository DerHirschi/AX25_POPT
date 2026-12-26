"""NET/ROM side of the network inventory (Netz-Lagebild, sketch DEV-UserDB report section 11).

What routing knows about the packet radio network, in the shape of NetInventory.sight() and
link() of the sketch, as plain data. Pull model: the worker builds a batch every minute under
db.lock (cheap, no foreign code), the inventory takes it from its own thread with
engine.take_inventory() - no inventory/SQL code ever runs under the routing lock.

batch:  dict(time, src='NR', sights, links), at most FEED_BATCH_MAX entries (data model section 4)
sight:  dict(call, src='NR', typ='NODE', ts, port, alias, hidden, software, how, first_seen)
        how: 'neighbour' (own link), 'node' (in the node table), 'broadcast' (nodes broadcast heard)
        alias without '#', hidden=True for a '#' alias; software in plain text (SOFTWARE)
link:   dict(a, b, kind, ts, port, quality)
        kind: 'nr_neighbour' own node <-> link (up), 'nr_path' consecutive hops of the last good
              NRR path, 'nr_route' destination b is reachable via neighbour a (best route),
              'digi' hops of a heard nodes broadcast (sender -> repeated digis, receive port)
        logical kinds (nr_route, nr_path) have port -1
Checked before delivery (the inventory would only drop and count): calls upper case without '-0',
ts never in the future, heard broadcasts older than HEARD_MAX_AGE are left out.
An entry is sent again when it changed or after REFRESH s (last_seen stays current without a
row per minute). Without a taker, batches are dropped after BATCH_KEEP (nothing piles up).
"""
import threading
import time

from core.routing.constants import rtt2qual
from core.routing.routing_db import DG

SRC = 'NR'
REFRESH = 600.0           # s: unchanged entries are sent again after this time
BATCH_KEEP = 10           # batches kept for a taker that is slow or absent
SENT_MAX = 20000          # remembered entries (keys of the oldest go first)
FEED_BATCH_MAX = 2000     # entries per batch (the inventory drops batches over batch_max_items)
HEARD_MAX_AGE = 7 * 86400.0   # s: older heard broadcasts are not sent (the inventory drops them)
NO_PORT = -1              # port of logical links (nr_route, nr_path)
SOFTWARE = {'I': 'INP', 'N+': 'NetRom+', 'N-': 'TheNet', 'N': 'NET/ROM', 'F': 'FlexNet'}


def _call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _alias(value) -> tuple:
    """-> (alias without '#', hidden)"""
    alias = str(value or '').strip()
    return (alias[1:], True) if alias.startswith('#') else (alias, False)


def _sight(call, ts, port, alias, software, how, first_seen) -> dict:
    alias, hidden = _alias(alias)
    return dict(call=_call(call), src=SRC, typ='NODE', ts=ts, port=port, alias=alias, hidden=hidden,
                software=software, how=how, first_seen=first_seen)


def collect(engine, now: float = None) -> tuple:
    """Caller holds db.lock. (sights, links) of the current routing state, unfiltered."""
    now = time.time() if now is None else now
    db = engine.db
    own = _call(getattr(engine, 'node_call', '') or '')
    sights, links = [], []
    for peer in db.peers:
        if getattr(peer, 'internal', False):
            continue                    # PoPT-own station, part of the own node
        sights.append(_sight(peer.call, now if peer.is_up else None, peer.port_id, peer.alias,
                             SOFTWARE.get(peer.type_code, ''), 'neighbour', None))
        if peer.is_up and own:
            links.append(dict(a=own, b=_call(peer.call), kind='nr_neighbour', ts=now, port=peer.port_id,
                              quality=None))
    for node in db.nodes.values():
        best_q, best_p = db.find_best(node.call, DG | 2 | 4)
        if not best_q or best_p is None:
            continue                    # not reachable now: nothing seen
        sights.append(_sight(node.call, now, best_p.port_id, node.alias, '', 'node', node.first_seen))
        if best_p.call != node.call and not getattr(best_p, 'internal', False):
            # the inventory keeps NET/ROM quality 0..255 (catalog QUALITY_KINDS); find_best gives the transport
            # time in 10 ms (up to HORIZON): before, the check dropped it for almost every route (N174/PRIO 101 F1)
            links.append(dict(a=_call(best_p.call), b=_call(node.call), kind='nr_route', ts=now, port=NO_PORT,
                              quality=rtt2qual(int(best_q))))
    for entry in list(getattr(engine, 'heard_nodes', {}).values()):
        last = entry.get('last')
        if not entry.get('call') or not last or now - last > HEARD_MAX_AGE:
            continue
        last = min(last, now)
        sights.append(_sight(entry['call'], last, entry.get('port_id'), entry.get('alias', ''), '', 'broadcast',
                             entry.get('first')))
        hops = [_call(entry['call'])] + [_call(c) for c in entry.get('digis_h', ()) if c]
        for a, b in zip(hops, hops[1:]):
            if a != b:
                links.append(dict(a=a, b=b, kind='digi', ts=last, port=entry.get('port_id'), quality=None))
    check = getattr(engine, 'check', None)
    for dest, path in list(getattr(check, 'paths', {}).items()):
        hops = [_call(c) for c in path if c]
        for a, b in zip(hops, hops[1:]):
            if a != b and '?' not in (a, b):    # H48F-CORE-8: '?' = node without NRR entry, no call
                links.append(dict(a=a, b=b, kind='nr_path', ts=now, port=NO_PORT, quality=None))
    return sights, links


def _sight_key(s):
    return ('s', s['call'], s['how'], s['port'])


def _sight_sig(s):
    return (s['alias'], s['hidden'], s['software'], s['ts'] is None)


def _link_key(item):
    return ('l', item['a'], item['b'], item['kind'], item['port'])


def _link_sig(item):
    return (item['quality'],)


class InventoryFeed:
    """Worker side: changed / due entries per minute as a batch; taker side: take()."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._sent = {}                 # key -> (time, signature)
        self._batches = []              # [dict(time, sights, links)]
        self._lock = threading.Lock()   # worker appends, taker swaps
        self.dropped = 0                # batches dropped without a taker

    def _due(self, key, sig, now) -> bool:
        old = self._sent.get(key)
        if old is not None and old[1] == sig and now - old[0] < REFRESH:
            return False
        self._sent[key] = (now, sig)
        return True

    def update(self, engine) -> dict:
        """Worker (db.lock held), every minute. Returns all that was queued this minute as one batch
        (may be empty); queued in parts of at most FEED_BATCH_MAX entries."""
        now = self._clock()
        sights, links = collect(engine, now)
        batch = dict(time=now, src=SRC,
                     sights=[s for s in sights if s['ts'] is not None and self._due(_sight_key(s), _sight_sig(s), now)],
                     links=[x for x in links if self._due(_link_key(x), _link_sig(x), now)])
        if len(self._sent) > SENT_MAX:
            self._sent = dict(sorted(self._sent.items(), key=lambda kv: kv[1][0])[-SENT_MAX // 2:])
        items = [('sights', s) for s in batch['sights']] + [('links', x) for x in batch['links']]
        for start in range(0, len(items), FEED_BATCH_MAX):
            part = dict(time=now, src=SRC, sights=[], links=[])
            for name, item in items[start:start + FEED_BATCH_MAX]:
                part[name].append(item)
            with self._lock:
                self._batches.append(part)
                lost = self._batches.pop(0) if len(self._batches) > BATCH_KEEP else None
            if lost is not None:
                self.dropped += 1
                self._forget(lost)      # never delivered: send these entries again
        return batch

    def _forget(self, batch: dict):
        """Entries whose last sending was in this lost batch count as not sent."""
        keys = [_sight_key(s) for s in batch['sights']] + [_link_key(x) for x in batch['links']]
        for key in keys:
            if self._sent.get(key, (None,))[0] == batch['time']:
                del self._sent[key]

    def take(self) -> list:
        """Any thread, no lock: the queued batches (oldest first), queue is empty afterwards."""
        with self._lock:
            batches, self._batches = self._batches, []
        return batches
