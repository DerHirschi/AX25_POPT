"""
R83-2 D1 (user 02.01.): PRP over 'sysop > interlink > own node > NET/ROM > foreign PoPT station'. The handshake with
the foreign station went through, the login never: the PRP instance of the sysop's channel was built for the node
(the call the channel was connected to) and kept it after the node's '*** Connected to <station>' moved the channel
on - the stored PRP password, the auto login right and the auth call were looked up for the node ('no PRP password
for <node>'), the button's job was refused ('login not sent'). Now the onward connect gives the channel a new PRP
instance for the reached station (ax25Connection.renew_prp): login automatic and by the button. Also: an AX.25 link
(the same _onward_change), no new instance without a real call change. Real LocalLinkSession / NetRomL4Session /
PRPremote with the harness of tests/test_prp_local_link_r83_1 (the CLI a mock). Calls MD<n>xxx, password made up.
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session
from tests import test_prp_local_link_r83_1 as ll

SYSOP, NODE, FOREIGN = ll.SYSOP, ll.NODE, ll.FOREIGN


def _core(eng, partner):
    """ a PRP password and the auto login only for the real partner - none for the node """
    def entry(call, add_new=True):
        own = str(call).upper().split('-')[0] == partner
        return mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False, rights='admin',
                              auth_password='geheim' if own else '', sys_pw='',
                              prp_pw_sha256=ll.PW_SHA if own else None, prp_auto_login=own)
    popt = ll._core(eng)
    popt.userDB = SimpleNamespace(get_entry=entry)
    return popt


class _Chain(unittest.TestCase):
    def chain(self):
        """ a: the sysop's channel (local link to the node), b: the node side, c: the node's circuit to the foreign
            station, d: the foreign station; the node is linked on (b <-> c). The sysop station knows a PRP
            password for the foreign station, the foreign station one for the sysop; none knows one for the node """
        eng = ll._Engine()
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', ll._cli(s))):
            b = ll.LocalLinkSession(_core(eng, FOREIGN), dest_call=SYSOP, own_call=NODE, incoming=True)
            a = ll.LocalLinkSession(_core(eng, FOREIGN), dest_call=NODE, own_call=SYSOP)
            # the node's circuit carries the user's call (engine.cli_l4_connect: own_call = the user)
            c = NetRomL4Session(_core(eng, FOREIGN), FOREIGN, SYSOP)
            d = NetRomL4Session(_core(eng, SYSOP), SYSOP, FOREIGN)
        a._wire, b._wire = b, a
        c.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
        d.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
        d._incoming_conn = True
        eng.peer[id(c.circuit)], eng.peer[id(d.circuit)] = d, c
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', ll._cli(s))).start()
        return eng, a, b, c, d

    def onward(self, a, b, c):
        """ the operator types 'C <station>' at the node, the node answers and links on """
        a._onward_tx(f'C {FOREIGN}\r'.encode(), False)
        self.assertTrue(a.onward_rx(f'*** Connected to {FOREIGN}\r'.encode()))
        for x, y in ((b, c), (c, b)):
            x.is_link, x.LINK_Connection = True, y


class TestOnwardLogin(_Chain):
    def test_prp_instance_follows_the_onward_connect(self):
        _eng, a, b, c, _d = self.chain()
        old = a.prp
        self.assertEqual(old.to_call_str, NODE)
        self.onward(a, b, c)
        self.assertEqual(a.to_call_str, FOREIGN)
        self.assertIsNot(a.prp, old)
        self.assertEqual(a.prp.to_call_str, FOREIGN)

    def test_auto_login_at_the_foreign_station(self):
        _eng, a, b, c, d = self.chain()
        self.onward(a, b, c)
        self.assertTrue(a.prp.manual_handshake())
        ll._spin(a, b, c, d, n=40)
        self.assertTrue(a.prp.is_handshake and d.prp.is_handshake, 'no handshake end to end')
        self.assertTrue(a.prp.get_rem_state_by_key('login_ok'), 'no auto login at the foreign station')

    def test_login_by_the_button(self):
        _eng, a, b, c, d = self.chain()
        self.onward(a, b, c)
        with mock.patch.object(type(a.prp), 'auto_login', lambda self: False):
            self.assertTrue(a.prp.manual_handshake())
            ll._spin(a, b, c, d, n=40)
        self.assertFalse(a.prp.get_rem_state_by_key('login_ok'))
        self.assertTrue(a.prp.cmd_login_request())             # the button: the stored PRP password
        ll._spin(a, b, c, d, n=40)
        self.assertTrue(a.prp.get_rem_state_by_key('login_ok'), 'no login by the button')

    def test_same_call_keeps_the_instance(self):
        from ax25.ax25_l3.ax25Connection import renew_prp
        _eng, a, _b, _c, _d = self.chain()
        old = a.prp
        self.assertFalse(renew_prp(a, NODE))
        self.assertIs(a.prp, old)

    def test_old_instance_closed(self):
        _eng, a, b, c, _d = self.chain()
        old = a.prp
        with mock.patch.object(type(old), 'close') as close:
            self.onward(a, b, c)
        close.assert_called_once_with()


class TestRenewHelper(unittest.TestCase):
    """ the helper of _onward_change, shared by AX25Conn, NET/ROM and local sessions """

    def conn(self, prp):
        built = []
        conn = SimpleNamespace(uid='A-1', to_call_str=FOREIGN, _prp_remote=prp)
        conn._new_prp = lambda: built.append(1) or SimpleNamespace(to_call_str=conn.to_call_str)
        return conn, built

    def test_ax25_link_gets_a_new_instance(self):
        from ax25.ax25_l3.ax25Connection import renew_prp
        old = SimpleNamespace(to_call_str=NODE, close=mock.Mock())
        conn, built = self.conn(old)
        self.assertTrue(renew_prp(conn, NODE))
        self.assertEqual((built, conn._prp_remote.to_call_str), ([1], FOREIGN))
        old.close.assert_called_once_with()

    def test_without_real_prp_nothing(self):
        from ax25.ax25_l3.ax25Connection import renew_prp
        conn, built = self.conn(SimpleNamespace())          # _DummyPRP: no call
        self.assertFalse(renew_prp(conn, NODE))
        self.assertEqual(built, [])

    def test_a_failing_close_does_not_stop_it(self):
        from ax25.ax25_l3.ax25Connection import renew_prp
        conn, built = self.conn(SimpleNamespace(to_call_str=NODE, close=mock.Mock(side_effect=RuntimeError('x'))))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(renew_prp(conn, NODE))
        self.assertEqual(built, [1])


if __name__ == '__main__':
    unittest.main()
