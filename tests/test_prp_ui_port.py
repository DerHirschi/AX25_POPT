"""
prp/prp_ui_port.py (KOORDINATION>PRP-57, wish of DEV-GUI): prp.chan and prp.stations for the PRP admin window and
the PRP side bar. Real PRPremote instances (NET/ROM L4 sessions of tests/test_prp_netrom_l4.py), the same station
rule as the admin window (tests/test_prp_admin_station_list.py). Calls MD<n>xxx.
"""
import threading
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port  # noqa: F401  (registers prp.chan, prp.stations; the core loads it at start)
from cfg.constant import SERVICE_CH_START
from cli.cliStationIdent import get_station_id_obj
from core.ui_port import QUERIES
from core.ui_port.queries import QueryRefused
from gui.prp.admin import admin_window as aw
from prp.prp_const import PRP_VER_ADM_SIG
from tests.log_assert import assert_no_logs
from tests.test_prp_admin_station_list import _connect_idents, _handshake, _listed, _setup
from test_ui_port_s2_facade import fake_core, rq
from ui_port_area_check import AreaContract

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


def _core(*conns):
    core = fake_core({int(c.ch_index): c for c in conns})
    core.ui_tasker_thread = threading.current_thread()      # queries run inline, as in the core tasker round
    return core


class TestPrpUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_ui_port'
    AREA = 'prp'
    SAMPLE_ARGS = {'ch_id': 1}

    def make_core(self):
        a, b = _setup(SYSOP, SYSOP)
        _connect_idents(a, b, SYSOP, SYSOP)
        return _core(a, b)


class TestPrpChan(unittest.TestCase):
    def setUp(self):
        self.a, self.b = _setup(SYSOP, NODE)
        _connect_idents(self.a, self.b, SYSOP, NODE)
        self.core = _core(self.a, self.b)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def chan(self, ch_id, role='operator'):
        return rq(self.core, role, 'prp.chan', {'ch_id': ch_id})

    def test_before_and_after_handshake(self):
        self.assertEqual(self.chan(1), {'ch_id': 1, 'uid': str(self.a.prp.uid), 'call': self.a.prp.to_call_str,
                                        'station': True, 'state': 'none'})
        self.assertFalse(self.chan(2)['station'], 'the node side controls nothing')
        _handshake(self.a, self.b)                          # the pair logs in on its own (prp_auto_login)
        self.a.prp.prp_state_manager.remote['login_ok'] = False
        self.assertEqual(self.chan(1)['state'], 'handshake')

    def test_logged_in_at_the_remote_is_admin(self):
        _handshake(self.a, self.b)
        self.a.prp.prp_state_manager.remote['login_ok'] = True
        self.assertEqual(self.chan(1)['state'], 'admin')

    def test_channel_without_prp_or_connection(self):
        self.assertIsNone(self.chan(7))
        self.core.conns[3] = SimpleNamespace(ch_index=3, prp=SimpleNamespace(uid='x'))   # stub, not a PRPremote
        self.assertIsNone(self.chan(3))

    def test_bad_channel_refused(self):
        for ch in (-1, 10001):
            with self.subTest(ch=ch), self.assertRaises(ValueError):
                self.chan(ch)

    def test_role_and_local_only(self):
        with self.assertRaises(QueryRefused):
            self.chan(1, role='viewer')
        with self.assertRaises(QueryRefused):
            rq(self.core, 'operator', 'prp.chan', {'ch_id': 1}, origin='net')
        for name in ('prp.chan', 'prp.stations'):
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True))

    def test_unreadable_state_fails_closed(self):
        """ a link whose state cannot be read is 'none', never 'admin', and it is logged """
        _handshake(self.a, self.b)
        self.a.prp.prp_state_manager.remote['login_ok'] = True
        broken = type('Broken', (), {'__getattr__': lambda s, n: (_ for _ in ()).throw(AttributeError(n))})
        self.a.prp._handshake = broken()
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.chan(1)['state'], 'none')
        self.assertTrue(any('PRP facade' in r for r in logs.output), logs.output)


class TestPrpStations(unittest.TestCase):
    def stations(self, *conns):
        core = _core(*conns)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        return rq(core, 'operator', 'prp.stations')

    def test_same_list_as_the_admin_window(self):
        cases = ((SYSOP, NODE), (SYSOP, SYSOP), (NODE, SYSOP))
        for own_a, own_b in cases:
            with self.subTest(a=own_a, b=own_b):
                a, b = _setup(own_a, own_b)
                _connect_idents(a, b, own_a, own_b)
                got = self.stations(a, b)
                self.assertEqual({r['uid'] for r in got}, _listed([a, b]))
                self.assertEqual([r['ch_id'] for r in got], sorted(r['ch_id'] for r in got))

    def test_rows_and_states(self):
        a, b = _setup(SYSOP, SYSOP)
        _handshake(a, b)
        a.prp.prp_state_manager.remote['login_ok'] = True
        with assert_no_logs(self, level='WARNING'):
            got = self.stations(a, b)
        self.assertEqual(got, [{'ch_id': 1, 'uid': str(a.prp.uid), 'call': a.prp.to_call_str, 'state': 'admin'},
                               {'ch_id': 2, 'uid': str(b.prp.uid), 'call': b.prp.to_call_str,
                                'state': 'handshake'}])

    def test_service_channel_and_no_prp_left_out(self):
        a, b = _setup(SYSOP, SYSOP)
        _connect_idents(a, b, SYSOP, SYSOP)
        b.ch_index = SERVICE_CH_START
        self.assertEqual([r['ch_id'] for r in self.stations(a, b)], [1])
        a.cli.stat_identifier = get_station_id_obj('[FBB-7.0.11-AB1FHMRX$]')
        b.ch_index = 2
        b.cli.stat_identifier = None
        b.cli.get_own_stat_identy = lambda: None
        self.assertEqual(self.stations(a, b), [])

    def test_no_connections_readable(self):
        core = _core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.get_all_connections = lambda: (_ for _ in ()).throw(RuntimeError('gone'))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(rq(core, 'operator', 'prp.stations'), [])


class TestWindowUsesTheSameRule(unittest.TestCase):
    def test_admin_window_helpers_are_the_shared_ones(self):
        from prp import prp_station_view as sv
        self.assertIs(aw.controls_remote, sv.controls_remote)
        self.assertIs(aw.user_channel, sv.user_channel)
        self.assertIs(aw.prp_capable, sv.prp_capable)


if __name__ == '__main__':
    unittest.main()
