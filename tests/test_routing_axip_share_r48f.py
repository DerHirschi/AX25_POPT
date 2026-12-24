"""
NetRom additions to the Testwache hunt R48 final (H48F-CORE-2, AXIP share lock by link address). The Testwache
classes themselves are in the unchanged hunt file test_proto_hunt48f_core_axip_share.py (R49 with CORE-5).
Addresses RFC 5737, UDP ports 10093+n, calls invented (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from tests.test_proto_hunt48f_core_axip_share import _Base, ADDR, NEW_ADDR, OTHER_ADDR, NODE1, NODE2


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
