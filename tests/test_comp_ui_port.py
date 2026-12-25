"""
PRIO 92a: S2 facade of the online compression of one connection (core/ui_port/comp_port.py):
conn.comp_state, conn.comp_set - the same switch as the CLI command COMP (ConnComp.start/stop).
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_comp.conn_comp import ConnComp, PEER_OFF
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from core.ui_port import comp_port as CP
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract

SID = b'[PoPT-1.0-C$]'


def _conn(offered=True, family='sp'):
    comp = ConnComp(family_default=family)
    if offered:
        comp.peer_offers(SID)
    return SimpleNamespace(comp=comp, user_db_ent=None, to_call_str='MD2ABC')


def _core(conn=None):
    return fake_core({1: conn or _conn()})


class TestCompUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.comp_port'
    AREA = 'conn'
    SAMPLE_ARGS = {'ch_id': 1, 'on': False}

    def make_core(self):
        return _core()


class _Base(unittest.TestCase):

    def setUp(self):
        self.conn = self.make_conn()
        self.core = _core(self.conn)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def make_conn(self):
        return _conn()

    def _client(self, role='operator'):
        client = LocalClient(self.core, role=role)
        self.addCleanup(client.close)
        return client

    def _call(self, role='operator', **args):
        client = self._client(role)
        rec = []
        sub = client.subscribe(lambda kind, f: rec.append(f), kinds={'job_done'})
        job = client.call('conn.comp_set', **args)
        tasker_round(self.core)
        sub.drain()
        return next(f for f in rec if f.get('id') == job)

    def _state(self, ch_id=1):
        tasker_round(self.core)
        return self._client().query('conn.comp_state', ch_id=ch_id)


class TestCompState(_Base):

    def test_fields_off(self):
        st = self._state()
        self.assertEqual((st['state'], st['on'], st['family'], st['peer_can'], st['saved_pct']),
                         ('off', False, 'sp', True, 0))
        self.assertIn('peer_allowed', st)
        self.assertIn('offers', st)

    def test_no_connection_or_no_comp(self):
        self.assertIsNone(self._state(ch_id=7))
        self.conn.comp = None
        self.assertIsNone(self._state())

    def test_peer_allowed_follows_settings(self):
        with mock.patch('ax25.ax25_comp.conn_comp.station_allows', return_value=PEER_OFF), \
                mock.patch('ax25.ax25_comp.conn_comp.offers_comp', return_value=False):
            st = self._state()
        self.assertEqual((st['peer_allowed'], st['offers']), (False, False))

    def test_unreadable_settings_fail_closed(self):
        with mock.patch('ax25.ax25_comp.conn_comp.station_allows', side_effect=OSError('x')), \
                mock.patch('ax25.ax25_comp.conn_comp._log_error') as log_error:
            st = self._state()
        log_error.assert_called()                   # offers_comp logs it (throttled in conn_comp)
        self.assertEqual((st['peer_allowed'], st['offers']), (False, False))

    def test_registered(self):
        q, c = QUERIES['conn.comp_state'], COMMANDS['conn.comp_set']
        self.assertEqual((q.role, q.local_only), ('operator', True))
        self.assertEqual((c.role, c.local_only, c.slow, c.result), ('operator', True, False, True))


class TestCompSet(_Base):

    def test_on_and_off_same_as_cli(self):
        done = self._call(ch_id=1, on=True)
        self.assertTrue(done['ok'], done)
        self.assertEqual((done['result']['state'], done['result']['family']), ('on', 'sp'))
        self.assertTrue(self.conn.comp.tx_waiting())            # '//COMP 1' queued, as COMP ON
        done = self._call(ch_id=1, on=False)
        self.assertTrue(done['ok'])
        self.assertEqual(done['result']['state'], 'off')
        self.assertEqual([c.args[:2] for c in self.sec.audit.call_args_list],
                         [('comp', 'comp_on'), ('comp', 'comp_off')])
        self.assertEqual(self.sec.audit.call_args_list[0].kwargs['result'], 'ok')

    def test_uses_conncomp_start_stop(self):
        with mock.patch.object(self.conn.comp, 'start', return_value='') as start, \
                mock.patch.object(self.conn.comp, 'stop', return_value='') as stop:
            self._call(ch_id=1, on=True, family='top')
            self._call(ch_id=1, on=False)
        start.assert_called_once_with('top', force=False)
        stop.assert_called_once_with()

    def test_no_connection(self):
        done = self._call(ch_id=9, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('no connection', done['error'])
        self.sec.audit.assert_not_called()

    def test_unknown_family_refused_before_run(self):
        with self.assertRaises(CommandRefused):
            self._client().call('conn.comp_set', ch_id=1, on=True, family='zip')
        self.assertFalse(self.conn.comp.tx_waiting())

    def test_viewer_refused(self):
        with self.assertRaises(CommandRefused):
            self._client('viewer').call('conn.comp_set', ch_id=1, on=True)

    def test_error_in_switch_audited_as_error(self):
        with mock.patch.object(self.conn.comp, 'start', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'ERROR'):
            done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'error')


class TestCompSetPeerWithout(_Base):
    """ the peer has not offered //COMP: SP is refused (counter-check: the CLI COMP forces it) """

    def make_conn(self):
        return _conn(offered=False)

    def test_sp_refused(self):
        done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('has not offered', done['error'])
        self.assertFalse(self.conn.comp.tx_waiting())           # nothing queued for the peer
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'refused')
        st = self._state()
        self.assertEqual((st['state'], st['on']), ('err', False))     # the reason stays readable
        self.assertIn('has not offered', st['error'])

    def test_counter_force_would_switch(self):
        self.assertEqual(self.conn.comp.start('sp', force=True), '')     # what COMP of the peer does
        self.assertTrue(self.conn.comp.tx_waiting())


if __name__ == '__main__':
    unittest.main()
