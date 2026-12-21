"""NET/ROM side of the network inventory (Netz-Lagebild, sketch DEV-UserDB report section 11).

What routing knows about the packet radio network, in the shape of NetInventory.sight() and
link() of the sketch, as plain data. Pull model: the worker builds a batch every minute under
db.lock (cheap, no foreign code), the inventory takes it from its own thread with
engine.take_inventory() - no inventory/SQL code ever runs under the routing lock.

sight:  dict(call, src='NR', typ='NODE', ts, port, alias, software, how, first_seen)
        how: 'neighbour' (own link), 'node' (in the node table), 'broadcast' (nodes broadcast heard)
link:   dict(a, b, kind, ts, port, quality)
        kind: 'nr_neighbour' own node <-> link (up), 'nr_path' consecutive hops of the last good
              NRR path, 'nr_route' destination b is reachable via neighbour a (best route)
An entry is sent again when it changed or after REFRESH s (last_seen stays current without a
row per minute). Without a taker, batches are dropped after BATCH_KEEP (nothing piles up).
"""
import threading
import time

from core.routing.routing_db import DG

SRC = 'NR'
REFRESH = 600.0           # s: unchanged entries are sent again after this time
BATCH_KEEP = 10           # batches kept for a taker that is slow or absent
SENT_MAX = 20000          # remembered entries (keys of the oldest go first)


def collect(engine, now: float = None) -> tuple:
    """Caller holds db.lock. (sights, links) of the current routing state, unfiltered."""
    now = time.time() if now is None else now
    db = engine.db
    own = getattr(engine, 'node_call', '') or ''
    sights, links = [], []
    for peer in db.peers:
        if getattr(peer, 'internal', False):
            continue                    # PoPT-own station, part of the own node
        sights.append(dict(call=peer.call, src=SRC, typ='NODE', ts=now if peer.is_up else None,
                           port=peer.port_id, alias=peer.alias, software=peer.type_code, how='neighbour',
                           first_seen=None))
        if peer.is_up and own:
            links.append(dict(a=own, b=peer.call, kind='nr_neighbour', ts=now, port=peer.port_id, quality=None))
    for node in db.nodes.values():
        best_q, best_p = db.find_best(node.call, DG | 2 | 4)
        if not best_q or best_p is None:
            continue                    # not reachable now: nothing seen
        sights.append(dict(call=node.call, src=SRC, typ='NODE', ts=now, port=best_p.port_id,
                           alias=node.alias, software='', how='node', first_seen=node.first_seen))
        if best_p.call != node.call and not getattr(best_p, 'internal', False):
            links.append(dict(a=best_p.call, b=node.call, kind='nr_route', ts=now, port=best_p.port_id,
                              quality=int(best_q)))
    for entry in list(getattr(engine, 'heard_nodes', {}).values()):
        if entry.get('call') and entry.get('last'):
            sights.append(dict(call=entry['call'], src=SRC, typ='NODE', ts=entry['last'],
                               port=entry.get('port_id'), alias=entry.get('alias', ''), software='',
                               how='broadcast', first_seen=entry.get('first')))
    check = getattr(engine, 'check', None)
    for dest, path in list(getattr(check, 'paths', {}).items()):
        hops = [c for c in path if c]
        for a, b in zip(hops, hops[1:]):
            if a != b:
                links.append(dict(a=a, b=b, kind='nr_path', ts=now, port=None, quality=None))
    return sights, links


def _sight_key(s):
    return ('s', s['call'], s['how'], s['port'])


def _sight_sig(s):
    return (s['alias'], s['software'], s['ts'] is None)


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
        """Worker (db.lock held), every minute. Returns the batch that was queued (may be empty)."""
        now = self._clock()
        sights, links = collect(engine, now)
        batch = dict(time=now,
                     sights=[s for s in sights if s['ts'] is not None and self._due(_sight_key(s), _sight_sig(s), now)],
                     links=[x for x in links if self._due(_link_key(x), _link_sig(x), now)])
        if len(self._sent) > SENT_MAX:
            self._sent = dict(sorted(self._sent.items(), key=lambda kv: kv[1][0])[-SENT_MAX // 2:])
        if batch['sights'] or batch['links']:
            with self._lock:
                self._batches.append(batch)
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
