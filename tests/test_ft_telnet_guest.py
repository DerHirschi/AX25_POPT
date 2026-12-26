import cli  # noqa: F401  (import order: avoids circular imports)
"""
G2 (DEV-Telnet, R39): a telnet guest only claims its call. File reception never trusts it: not 'known', not in
rx_allow_calls, the accept question shows 'telnet guest - call unconfirmed' and cannot remember the call.
Calls MD<n>xxx, no data/ of the checkout.
"""
import os
import shutil
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

from ax25.ax25_ft import ft_ask
from ax25.ax25_ft.ft_bin import build_bin_header
from ax25.ax25_ft.ft_rx_guard import decide_rx, is_guest, peer_calls
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env
from UserDB.rights_manager import TELNET_GUEST_LEVEL

DATA = b'MD1TX Testdatei\r' * 40
CLAIMED = 'MD1TX'


def conn(**kw):
    base = dict(to_call_str=CLAIMED, to_call_str_add=CLAIMED, is_incoming_conn=True)
    base.update(kw)
    return SimpleNamespace(**base)


class TestPeerCalls(unittest.TestCase):
    def test_guest_never_trusted(self):
        for c in (conn(fixed_rights_level=TELNET_GUEST_LEVEL), conn(telnet_login_mode='guest')):
            self.assertTrue(is_guest(c))
            trusted, calls = peer_calls(c)
            self.assertEqual(trusted, '')
            self.assertIn(CLAIMED, calls)               # the deny list still sees the claimed call

    def test_port_that_cannot_answer_counts_as_guest(self):
        def broken(_c):
            raise RuntimeError('x')
        c = conn(own_port=SimpleNamespace(is_guest_user=broken))
        self.assertEqual(peer_calls(c)[0], '')

    def test_proven_call_still_trusted(self):
        for c in (conn(), conn(fixed_rights_level='', telnet_login_mode='password'),
                  conn(own_port=SimpleNamespace(is_guest_user=lambda _c: False))):
            self.assertFalse(is_guest(c))
            self.assertEqual(peer_calls(c)[0], CLAIMED)

    def test_allow_list_does_not_help_a_guest(self):
        trusted, calls = peer_calls(conn(fixed_rights_level=TELNET_GUEST_LEVEL))
        cfg = {'rx_enabled': True, 'rx_policy': 'known', 'rx_allow_calls': [CLAIMED]}
        self.assertFalse(decide_rx(cfg, trusted, 100, calls)[0])
        cfg['rx_deny_calls'] = [CLAIMED]
        self.assertFalse(decide_rx(cfg, trusted, 100, calls)[0])


class TestCallFromANodeLine(unittest.TestCase):
    """ RC hunt: a call taken from a node's '*** reconnected to' line or an alias (conn.call_unproven) is text
    of the other side - never trusted, also when it names the L2 node itself (outgoing: l2 == text) """

    def test_reconnect_to_the_node_is_not_trusted(self):
        node = 'MD9NOD'
        c = conn(to_call_str=node, to_call_str_add=node, is_incoming_conn=False, call_unproven=True)
        trusted, calls = peer_calls(c)
        self.assertEqual(trusted, '')
        self.assertIn(node, calls)
        cfg = {'rx_enabled': True, 'rx_policy': 'known', 'rx_policy_headless': 'known', 'rx_allow_calls': [node]}
        self.assertFalse(decide_rx(cfg, trusted, 100, calls)[0])        # no auto accept, no resume key

    def test_real_property_of_the_connection(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn

        class Conn:
            call_unproven = AX25Conn.__dict__['call_unproven']
        c = Conn()
        c.to_call_str = c.to_call_str_add = 'MD9NOD'
        c.is_incoming_conn = False
        c.call_by_alias, c.call_by_reconnect = False, True
        self.assertEqual(peer_calls(c)[0], '')
        c.call_by_reconnect = False
        self.assertEqual(peer_calls(c)[0], 'MD9NOD')                    # our own connect stays trusted

    def test_a_broken_property_counts_as_unproven(self):
        class Conn:
            to_call_str = to_call_str_add = CLAIMED
            is_incoming_conn = True

            @property
            def call_unproven(self):
                raise RuntimeError('x')
        self.assertEqual(peer_calls(Conn())[0], '')


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_guest_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.addCleanup(shutil.rmtree, self.base, True)

    def send(self, lb):
        lb.inject_rx(build_bin_header(len(DATA), get_crc(DATA), 0, 'G.TXT'))
        out = b''
        for _ in range(4):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out


class TestReception(_Base):
    def test_known_policy_refuses_a_guest_with_allowed_call(self):
        with ft_env(self.dl, rx_policy='known', rx_allow_calls=[CLAIMED]):
            lb = FtLoopback()
            lb.rx.fixed_rights_level = TELNET_GUEST_LEVEL
            self.assertTrue(self.send(lb).startswith(b'#NO#'))      # refused
            lb = FtLoopback()                           # same call, proven: accepted
            self.assertIn(b'#OK#', self.send(lb))
            lb.rx.ft_obj.ft_abort()

    def test_ask_shows_guest_and_cannot_remember(self):
        ft_ask.clear()
        ft_ask.set_available(True)
        self.addCleanup(ft_ask.set_available, False)
        self.addCleanup(ft_ask.clear)
        with ft_env(self.dl, rx_policy='ask', rx_allow_calls=[CLAIMED]):
            lb = FtLoopback()
            lb.rx.fixed_rights_level = TELNET_GUEST_LEVEL
            self.assertEqual(self.send(lb), b'')         # not accepted at once: the operator is asked
            (ask,) = ft_ask.pending()
            self.assertEqual((ask['guest'], ask['direct'], ask['call']), (True, False, CLAIMED))
            with unittest.mock.patch.object(ft_ask, 'remember_call') as remember:
                ft_ask.answer(ask['ask_id'], True, remember='allow')
            remember.assert_not_called()                # 'always' needs a checked call
            lb.rx.ft_obj.ft_abort()

    def test_view_text(self):
        from gui.ft.ft_view import det_key
        self.assertEqual(det_key(dict(guest=True, direct=False)), 'ft_det_guest')
        self.assertEqual(det_key(dict(guest=False, direct=True)), 'ft_det_direct')
        self.assertEqual(det_key(dict(direct=False)), 'ft_det_node')


if __name__ == '__main__':
    unittest.main()
