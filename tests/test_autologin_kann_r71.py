"""
SECURITY>CORE-85 (KOORDINATION R71), after 83ded1b70 (auto login only for the GUI role admin):
KANN 1 - sched.trigger of a forward entry (an outgoing connection with a CLI that may send the stored SYS password)
         runs at once only for an admin client, like a CMD entry; the other kinds stay operator.
KANN 3 - a connection object built inside auto_login_gate.blocked() carries auto_login_off from its constructor on
         (AX25Conn, NET/ROM L4 session, local link), not only after the call. Invented calls MD<n>xxx.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import schedule.sched_ui_port as S
from core import auto_login_gate as gate
from core.ui_port.jobs import JobFailed
from test_sched_ui_port import FakePlanner, _core, _entry


class TestTriggerForward(unittest.TestCase):
    def setUp(self):
        S._triggered.clear()
        self.addCleanup(S._triggered.clear)
        self.pl = FakePlanner([_entry('f1', kind='FWD'), _entry('b1'), _entry('c1', kind='CMD')])
        self.core = _core(self.pl)
        patch = mock.patch('core.security.get_security', return_value=mock.Mock())
        patch.start()
        self.addCleanup(patch.stop)

    def test_forward_only_for_admin(self):
        from test_ui_port_s2_facade import cid
        for client in (cid(self.core, role='operator'), '', 'nobody'):
            with self.subTest(client), self.assertRaises(JobFailed) as ex:
                S._trigger(self.core, 'f1', client=client)
            self.assertIn('sched_trigger_admin', str(ex.exception))
        self.assertIsNone(self.pl.calls)
        S._trigger(self.core, 'b1', client=cid(self.core, role='operator'))         # a beacon: operator as before
        S._trigger(self.core, 'f1', client=cid(self.core, role='admin'))
        self.assertEqual([c[1] for c in self.pl.calls], ['b1', 'f1'])

    def test_kinds_match_the_planner(self):
        from schedule import planner
        self.assertEqual((S.KIND_CMD, S.KIND_FWD), (planner.KIND_CMD, planner.KIND_FWD))


class TestMarkInConstructor(unittest.TestCase):
    """ the constructors read the gate before anything else: no window between building and marking """
    def test_ax25conn(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        self._check(AX25Conn, (None, None))

    def test_l4_session(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        self._check(NetRomL4Session, (None, 'MD2BOX', 'MD1NOD'))

    def test_local_link(self):
        from ax25.ax25_netrom.local_link import LocalLinkSession
        self._check(LocalLinkSession, (None, 'MD2BOX', 'MD1NOD'))
        obj = object.__new__(LocalLinkSession)
        with mock.patch('ax25.ax25_netrom.l4_session.NetRomL4Session.__init__', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                LocalLinkSession.__init__(obj, None, 'MD2BOX', 'MD1NOD', auto_login=False)
        self.assertIs(obj.auto_login_off, True)                     # N191 way unchanged
        # inside the gate the L4 constructor (super) sets the mark, before the local link builds its CLI

    def _check(self, cls, args):
        """ the constructor stops at its first use of the (missing) handler; the mark is set before """
        inside = object.__new__(cls)
        with gate.blocked('net5'), self.assertRaises(Exception):    # noqa: B017 - stops on None on purpose
            cls.__init__(inside, *args)
        self.assertIs(inside.__dict__.get('auto_login_off'), True)
        self.assertEqual(inside.__dict__.get('built_by_client'), 'net5')
        outside = object.__new__(cls)
        with self.assertRaises(Exception):                          # noqa: B017
            cls.__init__(outside, *args)
        self.assertIsNot(outside.__dict__.get('auto_login_off'), True)
        self.assertNotIn('built_by_client', outside.__dict__)


if __name__ == '__main__':
    unittest.main()
