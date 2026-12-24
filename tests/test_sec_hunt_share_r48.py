"""
Security hunt R48 (NETROM-107 AXIP share lock), attacker view. Each test states the SECURE expectation:
red = the attack works against the real code. Simulator as in test_routing_axip_share_r48.py.
Addresses RFC 5737, UDP ports 10093+n, calls invented (MD<n>xxx).

Attacker model: anybody on the internet who can send UDP to our AXIP port, with a chosen AX.25 source call and
(where stated) a forged source IP:port. NODES UIs to 'NODES' are accepted from any address for a known peer call.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from tests import test_routing_sim as rsim

VICTIM = 'MD2VIC'                       # healthy auto neighbour, alone at its address
VICTIM_ADDR = ('192.0.2.10', 10093)
ATT1, ATT2 = 'MD6ATK', 'MD7ATK'         # attacker's own neighbour calls (auto links, legit or autorouted)
ATT_ADDR = ('203.0.113.66', 10094)      # attacker's own real address
OTHER = 'MD3OTH'                        # second healthy auto neighbour at its own address
OTHER_ADDR = ('198.51.100.20', 10095)


def nodes_ui(call, addr):
    return dict(from_call_str=call, to_call_str='NODES', via_calls_str='', axip_add=addr,
                payload=codec.encode_nodes_broadcast(call[:6], []))


def l3rtt_from(origin):
    """an L3 frame to L3RTT with a foreign origin (BROAD-like): 15 byte header + 5 byte L4 header + text"""
    return codec.build_l3(origin, codec.L3RTT_CALL, 2, codec.l4_header(0, 0, 0, 0, codec.OP_INFO) + b'BROAD')


class _Base(unittest.TestCase):

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(VICTIM, rsim.INP), (ATT1, rsim.INP), (ATT2, rsim.INP),
                                                        (OTHER, rsim.INP)])
        for peer in self.eng.db.peers:
            peer.auto = True
        self.share = self.eng.axip_share
        # the lock under test (R48: factory setting lock off until the hardening is accepted)
        self.share.configure(dict(lock=True))

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def link(self, call, addr):
        """a real L2 link of this neighbour from addr (FakeConn with axip_add)"""
        peer = self.peer(call)
        peer.conn = rsim.FakeConn(self.eng, 'MD1NOD', call)
        peer.conn.axip_add = addr
        peer.set_link_state('up')
        self.eng.links._requests.clear()
        return peer

    def two_programs(self, call1, call2, addr):
        """a genuine lock: two programs behind addr, both with their own links, the other one answers"""
        self.link(call1, addr)
        self.link(call2, addr)
        self.ui(call1, addr)
        self.ui(call2, addr)
        for _ in range(3):
            self.eng.l3.rx_frame(self.peer(call1), l3rtt_from(call2))
        self.assertIn((0,) + addr, self.share.locks, 'precondition: genuine lock')

    def ui(self, call, addr):
        self.eng._handle(('ui', 0, nodes_ui(call, addr)))

    def victim_up(self):
        peer = self.peer(VICTIM)
        peer.conn = rsim.FakeConn(self.eng, 'MD1NOD', VICTIM)
        peer.set_link_state('up')
        self.eng.links._requests.clear()
        return peer


class TestForgedSecondCall(_Base):
    """A: forged NODES of the attacker's call from the victim's address + L3 frames on the attacker's own link"""

    def test_attacker_locks_healthy_auto_link(self):
        self.victim_up()
        self.ui(VICTIM, VICTIM_ADDR)               # the victim's real NODES broadcast
        # 1. one UDP datagram with forged source 192.0.2.10:10093: NODES UI from ATT1 (attacker's call)
        self.ui(ATT1, VICTIM_ADDR)
        # 2. over ATT1's own, real link (from 203.0.113.66): three L3RTT-addressed frames with origin VICTIM.
        #    foreign_l3 maps ATT1 by its *broadcast* address (_addr_of), not by the address of the link
        att = self.peer(ATT1)
        for _ in range(3):
            self.eng.l3.rx_frame(att, l3rtt_from(VICTIM))
        self.assertFalse(self.share.locked(self.peer(VICTIM)),
                         'healthy auto link locked by one forged NODES UI + frames on the attacker\'s own link')

    def test_attacker_link_elsewhere_forged_ui_from_victim(self):
        """ATT1 has a real link from its own address; a forged NODES UI of ATT1 from the victim's address must not
        bind ATT1 there (it is no broadcast over ATT1's link), so its L3 frames do not count for the victim"""
        self.link(VICTIM, VICTIM_ADDR)
        self.ui(VICTIM, VICTIM_ADDR)
        att = self.link(ATT1, ATT_ADDR)
        self.ui(ATT1, ATT_ADDR)
        self.ui(ATT1, VICTIM_ADDR)                  # forged sender
        for _ in range(3):
            self.eng.l3.rx_frame(att, l3rtt_from(VICTIM))
        self.assertFalse(self.share.locked(self.peer(VICTIM)), 'victim locked by a forged UI + own-link frames')


class TestKeepLockForEver(_Base):
    """B: a lock (forged or real) is kept by one forged UI per recheck"""

    def test_forged_heard_keeps_lock(self):
        self.two_programs(ATT1, VICTIM, VICTIM_ADDR)
        for _ in range(8):                                     # ~ 8 rechecks (10, 30, 120, 120, ... min)
            lock = self.share.locks.get((0,) + VICTIM_ADDR)
            if lock is None:
                break
            self.share.heard(VICTIM, 0, VICTIM_ADDR, lock['next_check'] - 60)     # the real neighbour
            self.share.heard(ATT1, 0, VICTIM_ADDR, lock['next_check'] - 30)       # one forged UI/SABM
            self.share.tick(lock['next_check'])
        self.assertFalse(self.share.locked(self.peer(VICTIM)), 'lock held for ever by one forged frame per recheck')


class TestHijackIntoLockedAddress(_Base):
    """C: NO IP forgery. The attacker gets a lock on his OWN address (two calls of his, anomalies on his own
    links), then sends NODES UIs with the victim's call from that address: the victim's call now maps to the
    locked key, its incoming connect from its real address is refused"""

    def _own_lock(self):
        self.two_programs(ATT1, ATT2, ATT_ADDR)     # the attacker's own two links at his own address

    def test_victim_call_mapped_into_foreign_lock(self):
        self.link(OTHER, OTHER_ADDR)                # healthy neighbour with its link at its own address
        self.ui(OTHER, OTHER_ADDR)
        self._own_lock()
        self.ui(OTHER, ATT_ADDR)                    # attacker sends NODES UI with source call MD3OTH, own IP
        self.assertFalse(self.share.locked(self.peer(OTHER)), 'foreign auto link locked via call hijack')

    def test_victim_connect_from_real_address_refused(self):
        self._own_lock()
        self.ui(OTHER, ATT_ADDR)
        self.eng.links._requests.clear()
        conn = SimpleNamespace(is_incoming_conn=True, my_call_str='MD1NOD', to_call_str=OTHER, port_id=0,
                               axip_add=OTHER_ADDR, l3_disco_why='')
        self.eng.claim_auto_link(conn, 0xCF, b'\xff')     # may refuse for autorouting reasons, never 'locked'
        self.assertFalse(self.share.locked_call(OTHER, 0, OTHER_ADDR), 'real neighbour counted as locked')
        self.assertNotIn('locked', conn.l3_disco_why,
                         'incoming link of the real neighbour from its real address refused as locked')


class TestLockEvasion(_Base):
    """D: a real lock is evaded / the sysop's unlock misses after a NODES UI with the locked call from elsewhere"""

    def _real_lock(self):
        self.two_programs(ATT1, VICTIM, VICTIM_ADDR)
        # (b) NETROM-16: the frames came on ATT1's link -> ATT1 locked, VICTIM held (no new link)
        self.assertTrue(self.share.no_new_link(self.peer(VICTIM)))

    def test_lock_evaded_by_ui_from_other_address(self):
        self._real_lock()
        self.ui(VICTIM, ATT_ADDR)                   # NODES UI with VICTIM's call from any other address
        self.assertTrue(self.share.no_new_link(self.peer(VICTIM)), 'lock of the address no longer applies (fail-open)')

    def test_sysop_unlock_misses(self):
        self._real_lock()
        self.ui(VICTIM, ATT_ADDR)
        self.eng._gui_action('axip_unlock', VICTIM, None)
        self.assertNotIn((0,) + VICTIM_ADDR, self.share.locks, 'ROUTING UNLOCK of the call misses the lock')


class TestFlood(_Base):
    """E: tables filled from forged UIs (any call, any address; no peer needed for heard())"""

    def test_heard_table_bounded(self):
        for i in range(20000):
            addr = (f'198.51.100.{i % 250 + 1}', 10093 + i // 250)
            self.eng._handle(('ui', 0, nodes_ui(f'MD{i % 10}X{i % 1000:03d}'[:6], addr)))
        size = len(self.share._heard)
        self.assertLessEqual(size, 2048, f'_heard grew to {size} addresses from unsolicited UIs')

    def test_heard_calls_per_address_bounded(self):
        for i in range(20000):
            self.share.heard(f'MD{i % 10}{chr(65 + i // 1000 % 26)}{i % 1000:03d}', 0, VICTIM_ADDR)
        size = len(self.share._heard[(0,) + VICTIM_ADDR])
        self.assertLessEqual(size, 2048, f'{size} calls kept for one address')


if __name__ == '__main__':
    unittest.main()
