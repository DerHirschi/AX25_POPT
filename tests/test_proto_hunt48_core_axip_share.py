"""
Hunt R48 (Testwache, H48-CORE): AXIP share check (NETROM-107, core/routing/axip_share.py).

H48-CORE-3: a broadcast over a link (INP RIF, TNN BROAD, NODES in I; engine.share_broadcast) is keyed with
conn.axip_add. For a link PoPT sets up itself that is the configured address of the link, often a host name
(axip_ip of the link, resolved only at TX by the AXIP port). The same neighbour's NODES UI comes with the numeric
address of the frame. So
  a) an allowed address (bridge, 'ip:port', host names are refused by norm_share_addr) does not match the host
     name key: warning and lock although the sysop allowed the bridge;
  b) one call seen at 'host:port' and at 'ip:port' counts as a NAT call that moved: it never counts, two node
     programs behind that IP:port get no warning.

H48-CORE-4: the link row state 'warn' never ends: not when detection is switched off, not when the second call is
gone for longer than the window (e.g. the sysop gave it its own UDP port as the hint asks). share_calls keeps the
old call.
Addresses RFC 5737, host names under .invalid; calls are free inventions (MD<n>xxx).
"""
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from tests import test_routing_sim as rsim

ADDR = ('192.0.2.10', 10093)
HOST = ('bridge.example.invalid', 10093)
NODE1, NODE2 = 'MD2AAA', 'MD3BBB'


class _Base(unittest.TestCase):

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(NODE1, rsim.INP), (NODE2, rsim.INP)])
        for peer in self.eng.db.peers:
            peer.auto = True
        self.share = self.eng.axip_share
        self.share.configure({})

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def link_with_host_name(self, call):
        """ an outgoing link PoPT set up to the address of the config (host name) """
        peer = self.peer(call)
        peer.conn = rsim.FakeConn(self.eng, 'MD1NOD', call)
        peer.conn.axip_add = HOST
        return peer

    def changes(self):
        return [x for _t, k, x in self.eng.db.changes if k == 'link']

    def crossing_anomalies(self, now):
        for i in range(3):
            self.share.anomaly(NODE1 if i % 2 else NODE2, 0, 'foreign_l3', now + i)


class TestHostNameKey(_Base):
    """ H48-CORE-3 """

    def test_allowed_bridge_reached_by_host_name_neither_warns_nor_locks(self):
        self.share.configure(dict(allow=['%s:%d' % ADDR]))
        now = time.time()
        for call in (NODE1, NODE2):
            self.eng.share_broadcast(self.link_with_host_name(call))      # INP RIF over the link
        self.crossing_anomalies(now + 5)
        self.assertFalse(self.share.locked(self.peer(NODE1)), self.share.locks)
        self.assertFalse([x for x in self.changes() if 'same AXIP address' in x or 'locked' in x])

    def test_two_programs_seen_by_ui_and_link_are_warned(self):
        # both programs behind 192.0.2.10:10093; NODE1's link is configured by host name and carries its RIF,
        # its NODES UI and NODE2's NODES UI come from the IP
        now = time.time()
        self.share.broadcast(NODE1, 0, ADDR, now)
        self.eng.share_broadcast(self.link_with_host_name(NODE1))
        self.share.broadcast(NODE1, 0, ADDR, now + 2)
        self.share.broadcast(NODE2, 0, ADDR, now + 3)
        self.assertTrue([x for x in self.changes() if 'same AXIP address' in x],
                        'no warning: NODE1 counted as a NAT call that moved')

    def test_counter_check_numeric_link_address(self):
        now = time.time()
        self.share.broadcast(NODE1, 0, ADDR, now)
        peer = self.link_with_host_name(NODE1)
        peer.conn.axip_add = ADDR
        self.eng.share_broadcast(peer)
        self.share.broadcast(NODE2, 0, ADDR, now + 3)
        self.assertTrue([x for x in self.changes() if 'same AXIP address' in x])


class TestWarnState(_Base):
    """ H48-CORE-4 """

    def test_warn_state_ends_when_detection_is_switched_off(self):
        now = time.time()
        self.share.broadcast(NODE1, 0, ADDR, now)
        self.share.broadcast(NODE2, 0, ADDR, now + 1)
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')
        self.share.configure(dict(enabled=False))
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], '')

    def test_warn_state_ends_when_the_second_call_is_gone(self):
        now = time.time()
        old = now - 3 * 3600                                   # window 30 min
        self.share.broadcast(NODE1, 0, ADDR, old)
        self.share.broadcast(NODE2, 0, ADDR, old + 1)
        self.share.broadcast(NODE2, 0, ('192.0.2.10', 10094), old + 60)     # the sysop's fix: own UDP port
        self.share.broadcast(NODE1, 0, ADDR, now)                           # NODE1 alone for hours
        snap = self.share.snapshot(self.peer(NODE1))
        self.assertEqual((snap['share_state'], snap['share_calls']), ('', []))

    def test_counter_check_warn_while_both_are_there(self):
        now = time.time()
        self.share.broadcast(NODE1, 0, ADDR, now - 60)
        self.share.broadcast(NODE2, 0, ADDR, now - 59)
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn')


if __name__ == '__main__':
    unittest.main()
