"""
BBS forward over a NET/ROM L4 circuit: NetRomL4Session offers the same BBS interface as AX25Conn
(bbs_connection, bbsFwd_init, bbsFwd_start, bbsFwd_start_reverse). Before, a FWD partner BBS that
connected over a circuit raised AttributeError 'bbsFwd_start' in the routing worker.
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session
from bbs.bbs_fwd_connection import BBSConnection


class _FakeBbsConn:
    def __init__(self, session, kind):
        self.session = session
        self.kind = kind
        self.rx = b''
        self.crons = 0
        self.ended = False

    def connection_rx(self, data):
        self.rx += bytes(data)
        return True

    def connection_cron(self):
        self.crons += 1

    def end_conn(self):
        # like BBSConnection.end_conn(): reset the session attribute, then disconnect
        self.ended = True
        self.session.bbs_connection = None
        self.session.conn_disco()


class _FakeBbs:
    def __init__(self, ok=True):
        self.ok = ok
        self.made = []

    def _make(self, conn, kind):
        if not self.ok:
            return None
        c = _FakeBbsConn(conn, kind)
        if kind == 'fwd':
            c.connection_rx(conn.rx_buf_last_data)      # like bbs_main.init_fwd_conn()
        self.made.append(c)
        return c

    def init_fwd_conn(self, conn):
        return self._make(conn, 'fwd')

    def init_tx_fwd(self, conn):
        return self._make(conn, 'tx')

    def init_rev_fwd_conn(self, conn):
        return self._make(conn, 'rev')


class _Engine:
    def __init__(self):
        self.sent = []
        self.disc = []

    def l4_send(self, cir, data):
        self.sent.append(bytes(data))
        return True

    def l4_disconnect(self, cir):
        self.disc.append(cir)


def _session(bbs=None, cli_exec=None):
    eng = _Engine()
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                              end_connection=lambda conn: None)
    popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
    popt.get_routing_engine = lambda: eng
    popt.get_gui = lambda: None
    popt.get_bbs = lambda: bbs
    with mock.patch.object(NetRomL4Session, '_init_prp', lambda s: __import__(
            'ax25.ax25_netrom.l4_session', fromlist=['_DummyPRP'])._DummyPRP()), \
            mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())):
        s = NetRomL4Session(popt, 'MD2BBS', 'MD1NOD', port_id=0)
    s.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    s._incoming_conn = True
    if cli_exec is not None:
        s.cli.cli_exec = cli_exec
    return eng, s


class TestL4BbsInterface(unittest.TestCase):
    def test_has_the_ax25conn_bbs_interface(self):
        _eng, s = _session()
        for name in ('bbs_connection', 'bbsFwd_init', 'bbsFwd_start', 'bbsFwd_start_reverse'):
            self.assertTrue(hasattr(s, name), name)

    def test_partner_bbs_connects_over_circuit(self):
        """ cliBOX._s1 calls bbsFwd_start() for a configured FWD partner: no exception any more """
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        s.cli.cli_exec = lambda inp=b'': s.bbsFwd_start()
        s.receive_netrom_data(b'[PoPT-2.0-BFHM$]\r')
        self.assertEqual(len(bbs.made), 1)
        fwd = bbs.made[0]
        self.assertIs(s.bbs_connection, fwd)
        self.assertEqual(fwd.rx, b'[PoPT-2.0-BFHM$]\r')

    def test_forward_data_goes_to_bbs_not_cli(self):
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        self.assertTrue(s.bbsFwd_start())
        s.cli.cli_exec = mock.Mock()
        s.receive_netrom_data(b'FA P MD2BBS MD1NOD MD9XYZ 123_MD2BBS 99\r')
        s.cli.cli_exec.assert_not_called()
        self.assertEqual(bbs.made[0].rx, b'')           # handed over in the core thread only
        s.cron()
        self.assertEqual(bbs.made[0].rx, b'FA P MD2BBS MD1NOD MD9XYZ 123_MD2BBS 99\r')
        self.assertEqual(bbs.made[0].crons, 1)

    def test_binary_forward_data_bypasses_prp(self):
        """ LZHUF data must not go through the PRP RX filter (AX25Conn: BBS before PRP) """
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        s.bbsFwd_start()
        prp = mock.Mock()
        with mock.patch.object(type(s), '_has_prp', new_callable=mock.PropertyMock, return_value=True), \
                mock.patch.object(s, '_prp_remote', prp):
            s.receive_netrom_data(b'\x01\x0bMD9MSG\x000\x00\x02\xfa\xff')
        prp.prp_rx.assert_not_called()
        s.cron()
        self.assertEqual(bbs.made[0].rx, b'\x01\x0bMD9MSG\x000\x00\x02\xfa\xff')

    def test_data_refused_by_forward_goes_to_cli(self):
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        s.bbsFwd_start()
        bbs.made[0].connection_rx = lambda data: False
        s.cli.cli_exec = mock.Mock()
        s.receive_netrom_data(b'BYE\r')
        s.cron()
        s.cli.cli_exec.assert_called_once_with(b'BYE\r')

    def test_bbs_failure_is_refused_without_exception(self):
        _eng, s = _session(_FakeBbs(ok=False))
        self.assertFalse(s.bbsFwd_start())
        self.assertIsNone(s.bbs_connection)
        _eng, s = _session(None)
        self.assertFalse(s.bbsFwd_start())
        self.assertFalse(s.bbsFwd_init())

    def test_no_second_forward(self):
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        self.assertTrue(s.bbsFwd_start())
        self.assertFalse(s.bbsFwd_start())
        self.assertFalse(s.bbsFwd_init())
        self.assertEqual(len(bbs.made), 1)

    def test_outgoing_and_reverse(self):
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        self.assertTrue(s.bbsFwd_init())
        self.assertEqual(bbs.made[0].kind, 'tx')
        _eng, s = _session(bbs)
        s.cli.stat_identifier = SimpleNamespace(typ='NODE', e=False)
        self.assertFalse(s.bbsFwd_start_reverse())
        s.cli.stat_identifier = SimpleNamespace(typ='BBS', e=False)
        self.assertTrue(s.bbsFwd_start_reverse())
        self.assertEqual(bbs.made[-1].kind, 'rev')

    def test_circuit_lost_ends_forward(self):
        bbs = _FakeBbs()
        eng, s = _session(bbs)
        s.bbsFwd_start()
        s.on_netrom_disconnect('failure')
        self.assertTrue(bbs.made[0].ended)
        self.assertIsNone(s.bbs_connection)
        self.assertEqual(eng.disc, [])                  # circuit is already gone

    def test_bbs_ends_forward_disconnects_circuit(self):
        bbs = _FakeBbs()
        eng, s = _session(bbs)
        s.bbsFwd_start()
        bbs.made[0].end_conn()
        self.assertEqual(eng.disc, [s.circuit])

    def test_engine_skips_cli_cron_while_forwarding(self):
        from core.routing.engine import RoutingEngine
        bbs = _FakeBbs()
        _eng, s = _session(bbs)
        s.bbsFwd_start()
        s.cli.cli_cron = mock.Mock()
        fake = SimpleNamespace(_watchdog=lambda: None, links=SimpleNamespace(core_task=lambda: None),
                               popt=SimpleNamespace(connection_manager=SimpleNamespace(
                                   l4_sessions={s.uid: s})))
        RoutingEngine.core_task(fake)
        s.cli.cli_cron.assert_not_called()
        self.assertEqual(bbs.made[0].crons, 1)


class TestRealBbsConnection(unittest.TestCase):
    def test_bbs_connection_runs_on_l4_session(self):
        """ The real bbs.BBSConnection only needs what the L4 session offers """
        _eng, s = _session()
        bbs_obj = mock.MagicMock()
        bbs_obj.get_fwdCfg = lambda call: {'dest_call': call}
        conn = BBSConnection(bbs_obj, s, tx=False)
        self.assertFalse(conn.e)
        self.assertEqual(conn.get_dest_bbs_call(), 'MD2BBS')
        self.assertEqual(conn.get_port_id(), 0)
        conn._connection_tx(b'FF\r')
        self.assertEqual(_eng.sent[-1], b'FF\r')


class TestOwnIdentityForPrp(unittest.TestCase):
    def test_cli_exists_before_prp(self):
        """ PRP asks session.cli for the own station identity while it is created """
        seen = {}

        def init_prp(sess):
            seen['cli'] = hasattr(getattr(sess, 'cli', None), 'get_own_stat_identy')
            from ax25.ax25_netrom.l4_session import _DummyPRP
            return _DummyPRP()
        popt = mock.MagicMock()
        popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
        with mock.patch.object(NetRomL4Session, '_init_prp', init_prp):
            NetRomL4Session(popt, 'MD2BBS', 'MD1NOD', port_id=0)
        self.assertTrue(seen['cli'])


if __name__ == '__main__':
    unittest.main()


class TestL4DisconnectLogbook(unittest.TestCase):
    """Live test 2026-12-20: a plain L4 end wrote two log book lines (session + connection manager)."""

    def _run(self, reason):
        from tests.log_capture import LogCapture
        from core.connection_manager import ConnectionManager
        _eng, s = _session()
        cm = mock.MagicMock(spec=ConnectionManager)
        cm.l4_sessions = {}
        s._popt_handler.connection_manager = cm
        with LogCapture('Logbook') as cap:
            s.on_netrom_disconnect(reason)
        return cm, cap.messages()

    def test_plain_end_leaves_the_line_to_the_connection_manager(self):
        cm, lines = self._run('')
        self.assertEqual(lines, [])
        cm.end_connection.assert_called_once()

    def test_busy_keeps_its_reason_line(self):
        cm, lines = self._run('busy')
        self.assertEqual(len(lines), 1)
        self.assertIn('Busy fm MD2BBS (NET/ROM)', lines[0])
        cm.end_connection.assert_called_once()
