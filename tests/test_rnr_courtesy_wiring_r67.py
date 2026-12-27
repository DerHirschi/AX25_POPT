"""
KOORDINATION>CORE-115 point 2 (AX25_RNR_HOEFLICHKEIT 7 and 9): the built counters courtesy_stats() and the switch
set_courtesy() reach the user: the link status row of a channel (chan_port.state_row 'courtesy'), the command
chan.set_courtesy (on/off/port, done in the port loop), and the sum per port since its start (AX25Port.
courtesy_totals: ended links kept at del_connections, live ones added; query port.courtesy). Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)

import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.ax25Port import AX25Port
from core.ui_port import chan_port, queries
from core.ui_port.commands import COMMANDS
from tests.test_ax25_rnr_courtesy_r43 import _Base
from tests.test_ax25_fbb_live_2212 import setUpModule, tearDownModule  # noqa: F401


def held_link(test):
    """ a real link that held its peer once for 13 s (one start) """
    link = test.link()
    link.run(1.0, [test.peer_i(link, 0, t=0.5)])       # an active peer (spec 3.3)
    test.heard_at(link, (2.0, 5.0), 15.3)
    return link


class TestLinkRow(_Base):
    def test_row_has_the_counters(self):
        link = held_link(self)
        row = chan_port._courtesy_row(link.c)
        self.assertEqual((row['active'], row['own'], row['holding'], row['starts'], row['max_ends']),
                         (True, True, False, 1, 0))
        self.assertAlmostEqual(row['time_s'], 13.0, delta=0.2)

    def test_port_setting_is_none(self):
        link = self.link(on=None)
        self.assertIsNone(chan_port._courtesy_row(link.c)['own'])

    def test_stand_in_without_courtesy(self):
        self.assertEqual(chan_port._courtesy_row(SimpleNamespace()), {})


class TestCommand(_Base):
    def run_cmd(self, conn, mode):
        cmd = COMMANDS['chan.set_courtesy']
        with mock.patch('core.ui_port.actions._live_conn', return_value=conn), \
                mock.patch('core.ui_port.actions.check_writable') as check:       # the owner: test_chan_write_guard
            cmd.fnc(None, 'local1', 1, mode)
        if mode in ('on', 'off', 'port'):
            check.assert_called_once_with(None, 'local1', conn, 1, 'chan.set_courtesy')

    def test_registered(self):
        cmd = COMMANDS['chan.set_courtesy']
        self.assertEqual(cmd.role, 'operator')
        self.assertFalse(cmd.local_only)       # PRIO 108: from the net, below admin only own channels (net_chan)

    def test_modes(self):
        link = self.link(on=None)
        for mode, want in (('off', False), ('on', True), ('port', None)):
            with self.subTest(mode=mode):
                self.run_cmd(link.c, mode)
                self.assertEqual(link.c.__dict__.get('_courtesy_link_on'), want)

    def test_through_the_port_loop(self):
        conn = mock.Mock()
        self.run_cmd(conn, 'off')
        conn._port_job.assert_called_once_with(conn.set_courtesy, (False,), key='courtesy')
        conn.set_courtesy.assert_not_called()

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            self.run_cmd(mock.Mock(), 'maybe')


class TestPortTotals(_Base):
    def port(self, *conns):
        port = AX25Port.__new__(AX25Port)
        port.connections = {f'k{i}': c for i, c in enumerate(conns)}
        port._popt_handler = SimpleNamespace(connection_manager=SimpleNamespace(del_link=lambda uid: None))
        return port

    def test_ended_links_stay_counted(self):
        a, b = held_link(self), held_link(self)
        idle = self.link()                      # never held: not counted as a link
        port = self.port(a.c, b.c, idle.c)
        live = port.courtesy_totals()
        self.assertEqual((live['starts'], live['links'], live['holding']), (2, 2, 0))
        port.del_connections(a.c)
        port.del_connections(idle.c)
        after = port.courtesy_totals()
        self.assertEqual((after['starts'], after['links']), (2, 2))
        self.assertAlmostEqual(after['time_s'], live['time_s'], delta=0.01)
        port.del_connections(b.c)
        self.assertEqual(port.courtesy_totals()['starts'], 2)

    def test_query(self):
        q = queries.QUERIES['port.courtesy']
        self.assertEqual(q.role, 'operator')
        self.assertNotEqual(q.local_only, False)
        port = self.port(held_link(self).c)
        core = SimpleNamespace(get_all_ports=lambda: {3: port, 4: SimpleNamespace()})
        out = q.fnc(core)
        self.assertEqual(list(out), ['3'])
        self.assertEqual(out['3']['starts'], 1)


if __name__ == '__main__':
    unittest.main()
