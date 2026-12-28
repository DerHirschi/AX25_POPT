"""PRIO 131: RoutingDB.snapshot and RouteCheck.hints walk the routes once (O(nodes + routes) instead of
O(nodes x links)), and the worker builds its snapshot after its round, the node rows in short holds of db.lock.

Against a plain reference (every node against every link, as before) the content stays the same, field by
field; another thread gets the lock while a large snapshot is built."""
import logging
import random
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (path set-up as in the other routing tests)
from core.routing.engine import SNAP_PARTS
from core.routing.routing_db import DG, LEARN
from routing_shape import make_engine, publish

LOG = logging.getLogger('PoPT test')

WAIT_MAX_S = 2.0        # longest wait of another thread for db.lock during a x20 snapshot (before: ~1 s on a PC)


def reference_nodes(db) -> list:
    """The node rows as RoutingDB.snapshot built them before PRIO 131: every node against every link."""
    rows = []
    for node in db.nodes.values():
        routes = []
        for peer in db.peers:
            entry = peer.routes.get(node.call)
            if entry is None:
                continue
            routes.append(dict(
                peer=peer.call, port_id=peer.port_id, typ=peer.type_code,
                route_quality=entry.quality, quality=db.getquality(entry.quality, peer),
                lt=entry.lt, timeout=entry.timeout, reported=entry.reported_quality, updated=entry.updated))
        best_q, best_p = db.find_best(node.call, DG | 2 | 4)
        routes.sort(key=lambda r: (r['quality'] == 0, r['quality']))
        rows.append(dict(
            call=node.call, alias=node.alias, hidden=node.hidden, ip=node.ip,
            best_quality=best_q, best_peer=best_p.call if best_p else '',
            best_port=best_p.port_id if best_p else -1,
            hops=(best_p.routes[node.call].lt if best_p else 0),
            routes=routes, first_seen=node.first_seen, changed=node.changed))
    rows.sort(key=lambda n: (n['alias'] or n['call']).upper())
    return rows


def reference_learn_only(db) -> list:
    """RouteCheck.hints()['learn_only'] before PRIO 131."""
    out = []
    for call in db.nodes:
        routes = [p.routes[call].quality for p in db.peers if call in p.routes and p.routes[call].quality]
        if routes and all(q == LEARN for q in routes):
            out.append(call)
    return sorted(out)


class SnapshotContent(unittest.TestCase):
    """Field by field the same as the reference, x1 and x20."""

    def check(self, factor):
        eng = make_engine(factor)
        rnd = random.Random(131)
        for peer in eng.db.peers:              # some ways only learnt: learn_only has something to find
            for entry in peer.routes.values():
                if rnd.random() < 0.2:
                    entry.quality = LEARN
        with mock.patch('time.time', return_value=1.8e9):
            snap = eng.db.snapshot()
            want = reference_nodes(eng.db)
            hints = eng.check.hints()
        self.assertEqual(len(snap['nodes']), len(want))
        for got, ref in zip(snap['nodes'], want):
            self.assertEqual(got, ref, got['call'])
        self.assertEqual(snap['peers'], [p.snapshot() for p in eng.db.peers])
        self.assertEqual(hints['learn_only'], reference_learn_only(eng.db))
        self.assertTrue(hints['learn_only'])
        return eng

    def test_x1(self):
        self.check(1)

    def test_x20(self):
        self.check(20)

    def test_all_parts_with_the_lock_held(self):
        """A caller that holds the lock (debug bundle) gets the parts as before ('heard' builds no key)."""
        eng = make_engine(1)
        with eng.db.lock:
            snap = eng.build_snapshot(SNAP_PARTS)
        self.assertEqual(set(SNAP_PARTS) - set(snap), {'heard'})
        self.assertEqual(len(snap['nodes']), len(eng.db.nodes))

    def test_node_gone_meanwhile_is_left_out(self):
        eng = make_engine(1)
        db = eng.db
        calls = list(db.nodes)
        gone = calls[3]
        del db.nodes[gone]
        rows = []
        db._node_rows(calls, {}, rows)
        self.assertEqual(len(rows), len(calls) - 1)
        self.assertNotIn(gone, [r['call'] for r in rows])

    def test_find_best_candidates_same_answer(self):
        eng = make_engine(1)
        db = eng.db
        for call in list(db.nodes)[:40]:
            cands = [p for p in db.peers if call in p.routes]
            self.assertEqual(db.find_best(call, DG | 2 | 4, candidates=cands), db.find_best(call, DG | 2 | 4))


class LockFreeBetween(unittest.TestCase):
    """x20: another thread gets db.lock while the worker builds its snapshot."""

    def test_x20_other_thread_gets_the_lock(self):
        eng = make_engine(20)
        waits, stop = [], threading.Event()

        def probe():
            while not stop.is_set():
                t0 = time.perf_counter()
                with eng.db.lock:
                    waits.append(time.perf_counter() - t0)
                time.sleep(0.002)

        th = threading.Thread(target=probe, daemon=True)
        th.start()
        took = [publish(eng) for _ in range(3)]
        stop.set()
        th.join(5)
        LOG.info(f'SCALE x20 lock: publish {min(took):.3f}-{max(took):.3f} s, longest wait of another '
                 f'thread {max(waits):.3f} s ({len(waits)} probes)')
        self.assertGreater(len(waits), 3)
        self.assertLess(max(waits), WAIT_MAX_S)

    def test_worker_publishes_without_the_lock(self):
        """The worker round leaves db.lock before it builds the snapshot."""
        eng = make_engine(1)
        held = []
        real = eng.build_snapshot

        def spy(parts):
            held.append(eng.db.lock._is_owned())
            return real(parts)

        eng.want_snapshot('status')
        with mock.patch.object(eng, 'build_snapshot', side_effect=spy):
            eng._publish_next = 0
            eng._running = True
            stopper = threading.Timer(0.5, lambda: setattr(eng, '_running', False))
            stopper.start()
            eng._worker()
            stopper.join()
        self.assertTrue(held)
        self.assertFalse(any(held))


if __name__ == '__main__':
    unittest.main()
