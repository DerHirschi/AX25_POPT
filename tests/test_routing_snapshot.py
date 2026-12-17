"""
Published GUI snapshot (phase 6): built by the worker only for requested parts,
read by the GUI without the DB lock.
"""
import threading
import time
import unittest

from core.routing.constants import INP, DEFAULT_PARAMS
from core.routing.engine import RoutingEngine, SNAP_PARTS
from core.routing.routing_db import Peer, Node


def make_engine():
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = 'MD1TES'
    eng.alias = 'TESTN'
    eng.params = dict(DEFAULT_PARAMS)
    eng.db.set_peers([Peer(dict(call='TEST01', port_id=2, typ=INP))])
    return eng


class PublishedSnapshotTest(unittest.TestCase):
    def test_nothing_published_without_request(self):
        eng = make_engine()
        with eng.db.lock:
            eng._publish_snapshot(time.monotonic())
        self.assertIsNone(eng.latest_snapshot())

    def test_only_requested_parts(self):
        eng = make_engine()
        eng.want_snapshot('status', 'peers')
        with eng.db.lock:
            eng._publish_snapshot(time.monotonic())
        snap = eng.latest_snapshot()
        self.assertEqual(snap['parts'], frozenset({'status', 'peers'}))
        self.assertEqual(snap['peers'][0]['call'], 'TEST01')
        self.assertEqual(snap['nodes'], [])          # nodes not requested: not built
        self.assertNotIn('ip', snap)
        self.assertEqual(snap['status']['num_peers'], 1)

    def test_request_expires(self):
        eng = make_engine()
        eng.want_snapshot('ip')
        now = time.monotonic()
        with eng.db.lock:
            eng._publish_snapshot(now + 10)
        self.assertIsNone(eng.latest_snapshot())
        self.assertEqual(eng._snap_want, {})

    def test_full_snapshot_has_all_parts(self):
        eng = make_engine()
        snap = eng.snapshot()
        self.assertEqual(snap['parts'], frozenset(SNAP_PARTS))
        for key in ('peers', 'nodes', 'changes', 'circuits', 'heard_nodes', 'l3heard', 'status', 'ip', 'nrr', 'ping'):
            self.assertIn(key, snap)

    def test_l3heard_in_snapshot(self):
        eng = make_engine()
        eng.l3heard.rx('TEST03', 2, 40)
        snap = eng.snapshot()
        self.assertEqual(snap['l3heard']['entries'][0]['call'], 'TEST03')
        self.assertEqual(snap['l3heard']['entries'][0]['rx_bytes'], 40)

    def test_published_copy_is_detached(self):
        eng = make_engine()
        eng.db.nodes['TEST03'] = Node('TEST03', 'TST3')
        eng.want_snapshot('nodes')
        with eng.db.lock:
            eng._publish_snapshot(time.monotonic())
        snap = eng.latest_snapshot()
        eng.db.nodes.clear()
        self.assertEqual([n['call'] for n in snap['nodes']], ['TEST03'])

    def test_reader_never_waits_for_lock(self):
        eng = make_engine()
        eng.want_snapshot('status')
        with eng.db.lock:
            eng._publish_snapshot(time.monotonic())
        result = {}
        locked = threading.Event()
        release = threading.Event()

        def worker():
            with eng.db.lock:
                locked.set()
                release.wait(2)
        thread = threading.Thread(target=worker)
        thread.start()
        locked.wait(1)

        def reader():
            start = time.monotonic()
            result['snap'] = eng.latest_snapshot()
            result['trace'] = eng.get_trace(0)
            result['dt'] = time.monotonic() - start
        rthread = threading.Thread(target=reader)
        rthread.start()
        rthread.join(1)
        release.set()
        thread.join()
        self.assertIn('dt', result)
        self.assertLess(result['dt'], 0.5)
        self.assertIsNotNone(result['snap'])


if __name__ == '__main__':
    unittest.main()
