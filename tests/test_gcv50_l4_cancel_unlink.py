"""
GCV-50 (TESTWACHE>KOORDINATION-474): 'C <node>' over NET/ROM cancelled by input before the circuit is up - both
sides let go of each other at once, so nothing of the aborted circuit reaches the user (the way itself:
tests/tw_order/ways.py test_06b, mock/real/delay). Here the border of the rule with stand-ins: only an uplink
session of the node CLI in setup; a connected one and an incoming one keep the old ways.
"""
import types
import unittest

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.l4_setup import l4_uplink_in_setup


def _session(cli_uplink=True, said=False, state=5):
    calls = []
    link = types.SimpleNamespace(cli_uplink=cli_uplink, connected_said=said, l3_state_id=state,
                                 request_link_disco=lambda reason, unlink=False: calls.append((reason, unlink)))
    return link, calls


def _user(link, remote=False):
    gone = []
    user = types.SimpleNamespace(is_link=True, LINK_Connection=link, is_link_remote=remote,
                                 _end_linked_side=AX25Conn._end_linked_side, del_link=lambda: gone.append(1))
    return user, gone


class TestRule(unittest.TestCase):

    def test_only_an_uplink_in_setup(self):
        self.assertTrue(l4_uplink_in_setup(_session()[0]))
        self.assertFalse(l4_uplink_in_setup(_session(said=True)[0]))          # circuit up: connected
        self.assertFalse(l4_uplink_in_setup(_session(cli_uplink=False)[0]))   # incoming session
        self.assertFalse(l4_uplink_in_setup(_session(state=0)[0]))            # ended
        self.assertFalse(l4_uplink_in_setup(types.SimpleNamespace(l3_state_id=2)))     # an AX25Conn


class TestLinkDisco(unittest.TestCase):

    def test_cancel_in_setup_unlinks_both(self):
        link, calls = _session()
        user, gone = _user(link)
        AX25Conn.link_disco(user)
        self.assertEqual(calls, [('link ended during setup', True)])
        self.assertEqual(gone, [1])

    def test_connected_circuit_as_before(self):
        """ counter-check: an up circuit ends as before (the session ends it, no unlink here) """
        link, calls = _session(said=True)
        user, gone = _user(link)
        AX25Conn.link_disco(user)
        self.assertEqual(calls, [('link ended', False)])
        self.assertEqual(gone, [])


if __name__ == '__main__':
    unittest.main()
