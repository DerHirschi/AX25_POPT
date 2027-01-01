import cli  # noqa: F401  (import order: avoids circular imports)
"""E13.90 (pipe.md 3.1): a connected pipe stored for one port ('0-<call>', remote cfg.set or import; the station
settings write '-1-<call>') was never found at the connect - only '-1-<call>' was asked. The station of type
PIPE then answered SABM with UA, acknowledged I frames and swallowed the data, no DISC. Now the pipe of exactly
this port comes first, then the one of every port; a PIPE station without a connected pipe is disconnected.
Calls invented (MD<n>xxx)."""
import logging
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from cfg.constant import CLI_TYP_PIPE
from cfg.popt_config import POPT_CFG
from test_ax25_pipe_allowlist_s9 import STATION, TestPipeBackendBehindTheAllowlist, _frame


class TestLookup(unittest.TestCase):
    def store(self, **pipes):
        return mock.patch.object(POPT_CFG, 'get_pipe_CFG_fm_UID',
                                 lambda call, port_id=-1: dict(pipes.get(f'p{port_id}', {})) if call == STATION
                                 else {})

    def test_port_first_then_every_port(self):
        with self.store(p0={'k': 'port0'}, **{'p-1': {'k': 'all'}}):
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG(STATION, 0), {'k': 'port0'})
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG(STATION, 1), {'k': 'all'})
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG(STATION, -1), {'k': 'all'})
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG(STATION, None), {'k': 'all'})
        with self.store(p0={'k': 'port0'}):
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG(STATION, 1), {})       # another port's pipe: not here
            self.assertEqual(POPT_CFG.get_conn_pipe_CFG('MD2XYZ', 0), {})


class TestPortPipeAtTheConnect(TestPipeBackendBehindTheAllowlist):
    """ the S9 harness (port 0), the pipe stored as '0-MD1PIP' """

    def setUp(self):
        super().setUp()
        self.pipes = {}
        p = mock.patch.object(ax25Connection.POPT_CFG, 'get_pipe_CFG_fm_UID',
                              lambda call, port_id=-1: dict(self.pipes.get(f'{port_id}-{call}', {})), create=True)
        p.start()
        self.addCleanup(p.stop)

    def _proto(self, port):
        from test_pipe_s1_manager import _ui
        return _ui(call=STATION, pipe_parm_Proto=True, pipe_parm_port=port, pipe_parm_address_str='')

    def test_pipe_of_this_port_opens(self):
        self.pipes[f'0-{STATION}'] = self._proto(0)
        self._rx(_frame('SABM', 'MD8OK'))
        self.assertEqual((self._conn().l3_state_id, self.opened()), (5, 1))

    def test_pipe_of_another_port_not_here(self):
        self.pipes[f'1-{STATION}'] = self._proto(1)
        stat = dict(ax25Connection.POPT_CFG.get_stat_CFG_fm_call(STATION), stat_parm_cli=CLI_TYP_PIPE)
        logging.disable(logging.NOTSET)                       # the S9 harness silences logging
        self.addCleanup(logging.disable, logging.CRITICAL)
        with mock.patch.object(ax25Connection.POPT_CFG, 'get_stat_CFG_fm_call', lambda call: dict(stat)), \
                self.assertLogs('PoPT', 'WARNING') as logs:
            self._rx(_frame('SABM', 'MD8OK'))
        self.assertEqual(self.opened(), 0)
        self.assertTrue(self._conn()._await_disco)           # disconnected, nothing swallowed
        self.assertIn('no connected pipe for port 0', '\n'.join(logs.output))

    def test_counter_check_station_of_another_type_keeps_its_cli(self):
        self._rx(_frame('SABM', 'MD8OK'))                     # no pipe, the station is no pipe station
        conn = self._conn()
        self.assertEqual(self.opened(), 0)
        self.assertNotEqual(conn.cli_type, CLI_TYP_PIPE)
        self.assertFalse(conn._await_disco)

    # the inherited allowlist tests run with '-1-MD1PIP' (the station settings' key)
    def _inherited(self):
        self.pipes[f'-1-{STATION}'] = self._proto(-1)

    def test_call_on_the_list_opens_after_the_ua(self):
        self._inherited()
        super().test_call_on_the_list_opens_after_the_ua()

    def test_sabm_first_opens_after_the_ua(self):
        self._inherited()
        super().test_sabm_first_opens_after_the_ua()

    def test_xid_alone_opens_nothing(self):
        self._inherited()
        super().test_xid_alone_opens_nothing()

    def test_rr_poll_first_opens_nothing(self):
        self._inherited()
        super().test_rr_poll_first_opens_nothing()

    def test_call_not_on_the_list_gets_dm_and_nothing_opened(self):
        self._inherited()
        super().test_call_not_on_the_list_gets_dm_and_nothing_opened()

    def test_ignored_call_nothing_opened(self):
        self._inherited()
        super().test_ignored_call_nothing_opened()


if __name__ == '__main__':
    unittest.main()
