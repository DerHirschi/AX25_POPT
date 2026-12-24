"""Bug report (KOORDINATION>BBS-37): the FWD icon must go off with the last forward session, on every
way (incoming, outgoing, reverse, abort, stop_fwd, error in the cleanup, dead session).
Real bbs_main.BBS list handling and real BBSConnection; everything else mocked. Invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.bbs_main import BBS


def make_bbs():
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'BBS-Test: '
    bbs._fwd_connections = []
    bbs._fwd_alarm_state = None
    bbs._fwd_stop = {}
    bbs._fwd_cfg = {'MD7BOX': {'dest_call': 'MD7BOX', 'port_id': 0}}
    bbs._port_handler = mock.MagicMock()
    bbs.alarms = []
    bbs._port_handler.api.set_pmsFwdAlarm.side_effect = lambda state=True: bbs.alarms.append(state)
    bbs.get_db = lambda: mock.MagicMock()
    bbs.get_userDB = lambda: mock.MagicMock()
    bbs.get_fwdCfg = lambda call: {'dest_call': 'MD7BOX', 'port_id': 0, 'bin_mode': False}
    bbs.get_pms_cfg = lambda: {'bin_mode': False}
    bbs.features_flag = ['F', 'M', 'H']
    bbs.set_bbs_statistic = mock.MagicMock()
    bbs.set_bbs_timeout = mock.MagicMock()
    bbs.set_error = mock.MagicMock()
    bbs.delete_incoming_fwd_bid = mock.MagicMock(return_value=True)
    bbs._check_msg2fwd = mock.MagicMock()
    return bbs


def link(call='MD7BOX'):
    conn = SimpleNamespace(to_call_str=call, port_id=0, bbs_connection=None, axip_add=('', 0), via_calls=[],
                           circuit=None, rx_buf_last_data=b'', sent=[], disco=[],
                           own_port=SimpleNamespace(port_kind='KISS'), is_incoming_conn=True)
    conn.send_data = lambda data: conn.sent.append(bytes(data))
    conn.conn_disco = lambda: conn.disco.append(True)
    return conn


class TestFwdAlarm(unittest.TestCase):
    def setUp(self):
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)
        self.bbs = make_bbs()

    def start(self, how):
        conn = link()
        fnc = {'in': self.bbs.init_fwd_conn, 'out': self.bbs.init_tx_fwd, 'rev': self.bbs.init_rev_fwd_conn}[how]
        if how == 'rev':
            conn.cli = SimpleNamespace(stat_identifier=object())
        conn.bbs_connection = fnc(conn)
        self.assertIsNotNone(conn.bbs_connection, how)
        return conn

    def test_every_way_ends_with_icon_off(self):
        for how in ('in', 'out', 'rev'):
            self.bbs.alarms.clear()
            conn = self.start(how)
            self.assertEqual(self.bbs.alarms, [True], how)
            conn.bbs_connection.end_conn()                      # partner disconnect / error
            self.assertEqual(self.bbs.alarms, [True, False], how)
            self.assertEqual(self.bbs._fwd_connections, [])

    def test_off_only_with_the_last_session(self):
        a, b = self.start('in'), self.start('out')
        self.assertEqual(self.bbs.alarms, [True])               # sent on change only
        a.bbs_connection.end_conn()
        self.assertEqual(self.bbs.alarms, [True])
        b.bbs_connection.end_conn()
        self.assertEqual(self.bbs.alarms, [True, False])

    def test_stop_fwd_and_force_end(self):
        conn = self.start('in')
        fwd = conn.bbs_connection
        self.bbs.stop_fwd(port_id=0)
        fwd.connection_cron()                                   # still in the handshake: leaves at once
        self.assertEqual(self.bbs.alarms, [True, False])
        self.bbs._fwd_stop.clear()                              # port stop expired
        conn = self.start('out')
        self.bbs.force_end_fwd()
        self.assertEqual(self.bbs.alarms, [True, False, True, False])

    def test_error_in_cleanup_does_not_keep_the_icon(self):
        conn = self.start('in')
        fwd = conn.bbs_connection
        fwd.get_fwd_header = mock.MagicMock(side_effect=RuntimeError('db gone'))
        fwd.end_conn()
        self.assertEqual(self.bbs.alarms, [True, False])
        self.assertEqual(self.bbs._fwd_connections, [])

    def test_dead_session_is_removed_by_the_cron(self):
        conn = self.start('in')
        fwd = conn.bbs_connection
        conn.bbs_connection = None                              # link ended without telling the BBS
        self.bbs._prune_dead_fwd_conns()
        self.assertEqual(self.bbs.alarms, [True])               # grace time: maybe not wired yet
        fwd._created = time.time() - fwd.DEAD_GRACE - 1
        self.bbs._prune_dead_fwd_conns()
        self.assertEqual(self.bbs.alarms, [True, False])
        self.assertEqual(self.bbs._fwd_connections, [])
        self.assertEqual(conn.disco, [])                        # no disconnect of a foreign link

    def test_live_session_stays(self):
        conn = self.start('in')
        conn.bbs_connection._created -= 60
        self.bbs._prune_dead_fwd_conns()
        self.assertEqual(len(self.bbs._fwd_connections), 1)
        self.assertEqual(self.bbs.alarms, [True])


if __name__ == '__main__':
    unittest.main()
