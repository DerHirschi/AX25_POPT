"""
R49 (KOORDINATION, Security SOLL after H48-BBS-6): every onward link the node builds runs without a CLI.

The node builds the onward link of 'C <call>' in AX25Port.build_new_connection (link_conn, is_link_remote). A user
whose call is no PoPT station got a borrowed station config there and so NO_CLI. Under a call of our own (the sysop
connects on over the own node, the box's forward over the own node) set_station_cfg found that station and the link
kept its CLI; every line of the partner ran into it (exec_cli of a link): with a USER CLI the partner's '//Q' got
' # Connect duration' back. Now: no CLI on any onward link, whatever its call; the user at the other end types.

Sims: tests/node_e2e_sim.py (mode 'node': A connects to D's NODE station and types 'C MD3CCC'), A made a station of
D for the sysop. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from cfg.constant import CLI_TYP_BOX, CLI_TYP_NO_CLI, CLI_TYP_NODE, CLI_TYP_SYSOP
from cfg.default_config import getNew_station_cfg
from node_e2e_sim import CALL_A, CALL_C, NodeSim

PARTNER_TEXT = b'Welcome to MD3CCC\r?\rH\r//Q\r[MD3-1.0-B$]\rMD3CCC> \r'


def _connect_on(sim, own_station_cli=None):
    """ A (a station of D with own_station_cli, or a remote user) -> D's node -> 'C MD3CCC' """
    if own_station_cli:
        sim.cfg['stat_cfgs'][CALL_A] = dict(getNew_station_cfg(), stat_parm_Call=CALL_A,
                                            stat_parm_cli=own_station_cli)
        sim.cfg['port_cfgs'][sim.mh_port]['parm_StationCalls'].append(CALL_A)
    assert sim.run_until(sim.a_up, max_s=60)
    sim.run_for(5)
    sim.a.tx_raw += b'C MD3CCC\r'
    assert sim.run_until(sim.c_up, max_s=120)
    assert sim.run_until(lambda: b'*** Connected to MD3CCC\r' in bytes(sim.a.rx_data), max_s=30)
    onward = [c for c in sim.d_conns() if c.to_call_str == CALL_C]
    assert len(onward) == 1, onward
    return onward[0]


class TestOnwardLinkOfTheNode(unittest.TestCase):

    def _partner_talks(self, sim):
        before = len(sim.a.rx_data)
        sim.c.tx_raw += PARTNER_TEXT
        self.assertTrue(sim.run_until(lambda: len(sim.a.rx_data) >= before + len(PARTNER_TEXT), max_s=120))
        sim.run_for(20)
        self.assertEqual(bytes(sim.a.rx_data[before:]), PARTNER_TEXT)     # all of it to the user, unchanged
        self.assertEqual(bytes(sim.c.rx_data), b'', 'our CLI answered the partner on the onward link')

    def _user_talks(self, sim):
        sim.a.tx_raw += b'hello from the user\r'
        self.assertTrue(sim.run_until(lambda: b'hello from the user\r' in bytes(sim.c.rx_data), max_s=120))
        self.assertEqual(bytes(sim.c.rx_data), b'hello from the user\r')

    def _clean_end(self, sim):
        sim.a.conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.c.closed and not sim.d_conns(), max_s=300))
        self.assertEqual(sim.errors.lines, [])

    def test_sysop_with_own_call_user_cli(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            onward = _connect_on(sim, CLI_TYP_SYSOP)
            self.assertFalse(onward._stat_cfg_borrowed)         # a station of our own
            self._partner_talks(sim)
            self.assertEqual(onward.cli_type, CLI_TYP_NO_CLI)
            self.assertTrue(onward.node_onward())
            self._user_talks(sim)
            self._clean_end(sim)

    def test_sysop_with_own_call_box_cli(self):
        # the box's call (BBS-6: the box forward over the own node goes the same way under the box's call)
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            onward = _connect_on(sim, CLI_TYP_BOX)
            self.assertEqual(onward.cli_type, CLI_TYP_NO_CLI)
            self._partner_talks(sim)
            self._clean_end(sim)

    def test_sysop_with_own_call_node_cli(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            onward = _connect_on(sim, CLI_TYP_NODE)
            self.assertEqual(onward.cli_type, CLI_TYP_NO_CLI)
            self._partner_talks(sim)
            self._clean_end(sim)

    def test_remote_user_as_before(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            onward = _connect_on(sim)
            self.assertTrue(onward._stat_cfg_borrowed)
            self.assertEqual(onward.cli_type, CLI_TYP_NO_CLI)
            self._partner_talks(sim)
            self._user_talks(sim)
            self._clean_end(sim)

    def test_user_side_keeps_the_node_cli(self):
        # only the onward side: the user's link into the node keeps the NODE CLI (it takes him back after the link)
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            _connect_on(sim, CLI_TYP_SYSOP)
            user_side = [c for c in sim.d_conns() if c.to_call_str == CALL_A]
            self.assertEqual([c.cli_type for c in user_side], [CLI_TYP_NODE])
            sim.c.conn_disco()
            self.assertTrue(sim.run_until(lambda: b'*** Reconnected to' in bytes(sim.a.rx_data), max_s=60))
            self.assertTrue(sim.a_up())
            self.assertFalse(getattr(user_side[0], 'node_onward', lambda: False)())


class _Cli:
    def __init__(self, conn):
        self.conn = conn


class _StationCli(_Cli):
    pass


class _NoCli(_Cli):
    pass


def _conn(**kw):
    conn = AX25Conn.__new__(AX25Conn)
    conn.__dict__.update(cli=_StationCli(None), cli_type='USER', _stat_cfg={'stat_parm_cli': 'USER'},
                         _stat_cfg_borrowed=False, is_link_remote=False, uid='MD3CCC:MD1AAA', my_call_str='MD1AAA',
                         LINK_Connection=None, is_link=False,
                         _popt_handler=NS(connection_manager=NS(link_connections={})))
    conn.__dict__.update(kw)
    return conn


class TestRule(unittest.TestCase):
    """ new_link_connection / _init_cli without a sim: only the onward side (is_link_remote) loses its CLI """

    def setUp(self):
        for target, new, value in ((ax25Connection, 'CLI_OPT', {'USER': _StationCli, CLI_TYP_NO_CLI: _NoCli}),
                                   (ax25Connection, 'NoneCLI', _NoCli)):
            patcher = mock.patch.object(target, new, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(AX25Conn, '_comp_end_for_link', lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = NS(uid='MD1AAA:MD2DIG', my_call_str='MD2DIG', my_call='MD2DIG', port_id=0,
                       is_local_link=lambda: False)

    def test_onward_side_no_cli_also_after_a_reinit(self):
        conn = _conn(is_link_remote=True)
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(conn.new_link_connection(self.user))
        self.assertEqual(conn.cli_type, CLI_TYP_NO_CLI)
        self.assertIsInstance(conn.cli, _NoCli)
        conn._init_cli()                        # a later re-init (pipe removed, call switched) stays without CLI
        self.assertIsInstance(conn.cli, _NoCli)

    def test_local_side_keeps_its_cli(self):
        # the user's own side of the link (link_conn.new_link_connection(conn)): its CLI stays
        conn = _conn(is_link_remote=False)
        conn.new_link_connection(self.user)
        self.assertEqual(conn.cli_type, 'USER')
        self.assertIsInstance(conn.cli, _StationCli)

    def test_unlinked_outgoing_connection_keeps_its_cli(self):
        # an own outgoing connection (terminal, autoconnect, forward task) is no onward link
        conn = _conn()
        conn._init_cli()
        self.assertIsInstance(conn.cli, _StationCli)
        self.assertFalse(conn.node_onward())

    def test_mock_value_is_no_flag(self):
        self.assertFalse(_conn(is_link_remote=mock.Mock()).node_onward())
        self.assertFalse(_conn(is_link_remote=1).node_onward())


if __name__ == '__main__':
    unittest.main()
