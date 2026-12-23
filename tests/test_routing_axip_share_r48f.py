"""
Testwache hunt R48 final (H48F-CORE), R48 part as ordered by KOORDINATION (CORE-1..4; CORE-5 follows in R49 with
the unchanged hunt file test_proto_hunt48f_core_axip_share.py): AXIP share lock variant (b) (NETROM-107, SECURITY>NETROM-15..19,
core/routing/axip_share.py, engine._attach / _link_up).

Spec (doc/protokolle/netrom_popt_deviations.md 3.14):
- only calls with an anomaly on their own link are locked and their links ended; the other calls of the address
  are held: a running link stays, no new one, an incoming one from the address is refused;
- a lock keeps its calls and its address; an incoming link is refused only for a call of the lock FROM THE LOCKED
  ADDRESS.

Classes whose name ends in 'Red' document findings (fail on d1e7cd9d6):
H48F-CORE-1  engine._attach refuses a locked/held call whatever address its new link comes from
H48F-CORE-2  the lock ends the link of an other SSID of a locked base call that lives at another address
H48F-CORE-3  a second L2 link of a held call ends the running (kept) link as well
H48F-CORE-4  switching 'lock' off leaves running locks in place (only 'enabled' off frees them)
Addresses RFC 5737, UDP ports 10093+n, calls invented (MD<n>xxx).
"""
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from tests import test_routing_sim as rsim
from tests.log_assert import assert_no_logs

ME = 'MD1NOD'
ADDR = ('192.0.2.10', 10093)            # the shared address (two programs)
NEW_ADDR = ('192.0.2.10', 10094)        # the sysop's fix: own UDP port for the second program
OTHER_ADDR = ('198.51.100.20', 10095)   # an unrelated address
NODE1, NODE2 = 'MD2AAA', 'MD3BBB'


class _Base(unittest.TestCase):
    calls = (NODE1, NODE2)

    def setUp(self):
        self.eng = rsim.make_engine(ME, 'NODEA', [(c, rsim.INP) for c in self.calls])
        for peer in self.eng.db.peers:
            peer.auto = True
        self.share = self.eng.axip_share
        self.share.configure({})        # factory: lock on (R48)

    def peer(self, call):
        return self.eng.db.find_peer(call, 0)

    def link(self, call, addr, incoming=True):
        """a running L2 link of the neighbour from addr (auto links are set up by the neighbour)"""
        conn = rsim.FakeConn(self.eng, ME, call)
        conn.axip_add = addr
        conn.is_incoming_conn = incoming
        conn.l3_disco_why = ''
        peer = self.peer(call)
        peer.conn = conn
        peer.set_link_state('up')
        return conn

    def ui(self, call, addr):
        self.eng._handle(('ui', 0, dict(from_call_str=call, to_call_str='NODES', via_calls_str='', axip_add=addr,
                                        payload=codec.encode_nodes_broadcast(call.split('-')[0][:6], []))))

    def foreign_l3(self, on_call, origin, num=3):
        frame = codec.build_l3(origin, codec.L3RTT_CALL, 2, codec.l4_header(0, 0, 0, 0, codec.OP_INFO) + b'BROAD')
        for _ in range(num):
            self.eng.l3.rx_frame(self.peer(on_call), frame)

    def lock_two_programs(self, call1=NODE1, call2=NODE2):
        """both links from ADDR, both broadcast, frames of call2 on call1's link: call1 locked, call2 held"""
        self.link(call1, ADDR)
        self.link(call2, ADDR)
        self.ui(call1, ADDR)
        self.ui(call2, ADDR)
        self.eng.links._requests.clear()
        self.foreign_l3(call1, call2)
        self.assertIn((0,) + ADDR, self.share.locks)

    def incoming(self, call, addr):
        conn = rsim.FakeConn(self.eng, ME, call)
        conn.axip_add = addr
        conn.is_incoming_conn = True
        conn.l3_disco_why = ''
        return conn

    def ended(self):
        return [c for a, c in self.eng.links._requests if a in ('disconnect', 'disconnect_conn')]


# ------------------------------------------------------------------------------------------- H48F-CORE-1
class TestNewAddressAfterLockRed(_Base):
    """H48F-CORE-1: the locked program got its own UDP port (what the hint asks the sysop for) and calls in from
    there: locked_call() lets it pass (other address), but engine._attach() asks locked(peer) without the address
    and ends the link until the recheck (10 min, after a relapse up to 120 min)."""

    def _down(self, call):
        peer = self.peer(call)
        peer.conn = None
        peer.set_link_state('down')

    def test_locked_call_from_its_new_address_comes_up(self):
        self.lock_two_programs()
        self._down(NODE1)
        conn = self.incoming(NODE1, NEW_ADDR)
        self.assertFalse(self.share.locked_call(NODE1, 0, NEW_ADDR))         # port thread: passes
        self.eng.links._requests.clear()
        self.eng._handle(('link_up', conn))
        self.assertNotIn('locked', conn.l3_disco_why)
        self.assertIs(self.peer(NODE1).conn, conn)
        self.assertEqual(self.ended(), [])

    def test_held_call_from_another_address_comes_up(self):
        self.lock_two_programs()
        self._down(NODE2)
        conn = self.incoming(NODE2, OTHER_ADDR)
        self.eng.links._requests.clear()
        self.eng._handle(('link_up', conn))
        self.assertNotIn('locked', conn.l3_disco_why)
        self.assertIs(self.peer(NODE2).conn, conn)


class TestNewAddressAfterLockCounter(_Base):
    """counter-checks: from the locked address the call stays refused (locked and held)"""

    def test_locked_call_from_the_locked_address_is_refused(self):
        self.lock_two_programs()
        self.peer(NODE1).conn = None
        self.peer(NODE1).set_link_state('down')
        conn = self.incoming(NODE1, ADDR)
        self.eng.links._requests.clear()
        self.eng._handle(('link_up', conn))
        self.assertIn('locked', conn.l3_disco_why)
        self.assertIsNot(self.peer(NODE1).conn, conn)

    def test_held_call_new_link_from_the_locked_address_is_refused(self):
        self.lock_two_programs()
        self.peer(NODE2).conn = None
        self.peer(NODE2).set_link_state('down')
        conn = self.incoming(NODE2, ADDR)
        self.eng._handle(('link_up', conn))
        self.assertIn('locked', conn.l3_disco_why)

    def test_unrelated_call_at_the_locked_address_is_not_touched(self):
        self.calls = (NODE1, NODE2, 'MD4CCC')
        self.setUp()
        self.lock_two_programs()
        conn = self.incoming('MD4CCC', ADDR)
        self.eng._handle(('link_up', conn))
        self.assertIs(self.peer('MD4CCC').conn, conn)


# ------------------------------------------------------------------------------------------- H48F-CORE-2
class TestOtherSsidElsewhereRed(_Base):
    """H48F-CORE-2: the sysop runs MD2AAA-1 behind the shared address and MD2AAA-2 (no broadcasts of its own, e.g. a
    PoPT box/digi link of the same call) at another address. The lock of MD2AAA-1 ends MD2AAA-2's healthy link
    too and keeps it from coming up: lockable() / locked() go by port and base call, never by the link address."""
    calls = (NODE1 + '-1', NODE2, NODE1 + '-2')

    def test_other_ssid_at_other_address_is_neither_ended_nor_locked(self):
        far = self.link(NODE1 + '-2', OTHER_ADDR)
        self.lock_two_programs(NODE1 + '-1', NODE2)
        self.assertNotIn(far, self.ended())
        self.assertFalse(self.share.no_new_link(self.peer(NODE1 + '-2')))

    def test_counter_check_the_locked_ssid_is_ended(self):
        self.link(NODE1 + '-2', OTHER_ADDR)
        self.lock_two_programs(NODE1 + '-1', NODE2)
        self.assertIn(self.peer(NODE1 + '-1').conn, self.ended())
        self.assertTrue(self.share.locked(self.peer(NODE1 + '-1')))


# ------------------------------------------------------------------------------------------- H48F-CORE-3
class TestHeldSecondLinkRed(_Base):
    """H48F-CORE-3: variant (b) keeps the running link of a held call. A second L2 link of that call (NETROM-105,
    e.g. the neighbour sets up again with another address field) goes through _second_link(): _attach() refuses the
    new one, its result is ignored, the old (kept) link is ended as 'replaced by a second L2 link' - both are gone
    and the held call gets no new link until the recheck."""

    def test_second_link_of_a_held_call_keeps_the_running_link(self):
        self.lock_two_programs()
        kept = self.peer(NODE2).conn
        self.assertTrue(self.share.held(self.peer(NODE2)))
        self.eng.links._requests.clear()
        conn = self.incoming(NODE2, ADDR)
        self.eng._handle(('link_up', conn))
        self.assertNotIn(kept, self.ended())
        self.assertNotIn('replaced', getattr(kept, 'l3_disco_why', ''))
        self.assertIs(self.peer(NODE2).conn, kept)

    def test_counter_check_without_lock_the_second_link_replaces_the_old(self):
        self.link(NODE2, ADDR)
        kept = self.peer(NODE2).conn
        conn = self.incoming(NODE2, ADDR)
        self.eng._handle(('link_up', conn))
        self.assertIn(kept, self.ended())
        self.assertIs(self.peer(NODE2).conn, conn)


# ------------------------------------------------------------------------------------------- H48F-CORE-4
class TestLockSwitchOffRed(_Base):
    """H48F-CORE-4: GUI/config 'Lock auto links' off: the sysop takes the hardening back; the running lock stays
    until the recheck (switching 'enabled' off frees at once)."""

    def test_switching_lock_off_frees_the_locked_links(self):
        self.lock_two_programs()
        self.share.configure(dict(lock=False))
        self.assertFalse(self.share.locks)
        self.assertFalse(self.share.no_new_link(self.peer(NODE1)))

    def test_counter_check_enabled_off_frees(self):
        self.lock_two_programs()
        self.share.configure(dict(enabled=False))
        self.assertFalse(self.share.locks)

    def test_counter_check_lock_on_again_locks_again(self):
        self.share.configure(dict(lock=False))
        self.link(NODE1, ADDR)
        self.link(NODE2, ADDR)
        self.ui(NODE1, ADDR)
        self.ui(NODE2, ADDR)
        self.foreign_l3(NODE1, NODE2)
        self.assertFalse(self.share.locks)
        self.share.configure({})
        self.foreign_l3(NODE1, NODE2, 1)
        self.assertTrue(self.share.locks)


class TestChecksWithoutFinding(_Base):

    def test_held_link_not_ended_by_the_lock(self):
        self.lock_two_programs()
        self.assertEqual(self.ended(), [self.peer(NODE1).conn])
        self.assertTrue(self.share.held(self.peer(NODE2)))

    def test_two_links_of_one_ip_other_udp_ports_no_warning(self):
        self.link(NODE1, ADDR)
        self.link(NODE2, NEW_ADDR)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.ui(NODE1, ADDR)
            self.ui(NODE2, NEW_ADDR)
            self.foreign_l3(NODE1, NODE2)
        self.assertFalse(self.share.locks)

    def test_warning_ends_and_new_episode_warns_again(self):
        now = time.time()
        self.share.broadcast(NODE1, 0, ADDR, now - 3 * 3600)
        self.share.broadcast(NODE2, 0, ADDR, now - 3 * 3600 + 1)
        self.share.tick(now)
        self.assertFalse(self.share._warned)
        with self.assertLogs('PoPT', 'WARNING'):
            self.share.broadcast(NODE1, 0, ADDR, now + 1)
            self.share.broadcast(NODE2, 0, ADDR, now + 2)

    def test_restart_new_engine_has_no_lock_and_warns_first(self):
        self.lock_two_programs()
        self.setUp()                                        # restart: the lock lives in memory only (spec silent)
        self.link(NODE1, ADDR)
        self.link(NODE2, ADDR)
        self.ui(NODE1, ADDR)
        self.ui(NODE2, ADDR)
        self.assertFalse(self.share.locks)
        self.assertTrue(self.share._warned)



# ------------------------------------------------------------------------------------------- NetRom additions
class TestLinkAddressNetRom(_Base):
    """beyond the Testwache counter-checks (NETROM, R48 blocker): the lock of a link is looked up by base call AND
    link address; a link that is down counts at its known AXIP address"""
    calls = (NODE1 + '-1', NODE2, NODE1 + '-2', 'MD4CCC')

    def test_other_ssid_elsewhere_shows_no_lock(self):
        self.link(NODE1 + '-2', OTHER_ADDR)
        self.lock_two_programs(NODE1 + '-1', NODE2)
        self.assertEqual(self.share.snapshot(self.peer(NODE1 + '-2'))['share_state'], '')
        self.assertEqual(self.share.snapshot(self.peer(NODE1 + '-1'))['share_state'], 'locked')

    def test_link_down_counts_at_its_known_address(self):
        far = self.peer(NODE1 + '-2')
        far.axip = OTHER_ADDR                       # learned / configured AXIP address, link down
        self.lock_two_programs(NODE1 + '-1', NODE2)
        self.assertFalse(self.share.no_new_link(far))
        far.axip = ADDR                             # counter-check: known at the locked address
        self.assertTrue(self.share.no_new_link(far))

    def test_base_call_in_two_locks_of_the_port(self):
        # defensive: detection binds a base call to one address (a moving call counts nowhere), but locks keep
        # their calls - a base call may end up in two locks of the port; each link finds the one at its address
        self.lock_two_programs(NODE1 + '-1', NODE2)
        first = self.share.locks[(0,) + ADDR]
        self.link(NODE1 + '-2', OTHER_ADDR)
        self.share.locks[(0,) + OTHER_ADDR] = dict(first, calls=['MD4CCC'], bases={'MD4CCC'}, held={NODE1},
                                                   all={'MD4CCC', NODE1})
        self.assertTrue(self.share.held(self.peer(NODE1 + '-2')))        # held at its own address ...
        self.assertTrue(self.share.locked_call(NODE1 + '-2', 0, OTHER_ADDR))
        self.assertTrue(self.share.locked_call(NODE1 + '-1', 0, ADDR))   # ... both locks are found
        self.assertFalse(self.share.locked_call(NODE1, 0, NEW_ADDR))


if __name__ == '__main__':
    unittest.main()
