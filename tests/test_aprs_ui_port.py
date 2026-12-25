import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
S2 facade of APRS (ax25aprs/aprs_ui_port.py, GUI>KOORDINATION-294 Q7): the snapshots aprs.state and aprs.traces.
Contract test (tests/ui_port_area_check.py) plus own cases: no APRS, tracer and auto tracer, traces newest
first, the WX counter that reading does not reset, and the real APRSmain built from fakes (nothing sent).
"""
import threading
import time
import unittest
from datetime import datetime

from core.ui_port import LocalClient
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract


class FakeAis:
    def __init__(self):
        self.tracer = False
        self.auto = False
        self.auto_until = 0
        self.traces = {}
        self.wx = 0

    def tracer_tracer_get_active(self):
        return self.tracer

    def tracer_auto_tracer_get_active(self):
        return self.auto

    def tracer_auto_tracer_get_active_timer(self):
        return self.auto_until

    def tracer_auto_tracer_get_duration(self):
        return self.duration

    duration = 60

    def tracer_auto_tracer_set(self, state=None):       # as AprsTracer: stays off while the beacon tracer runs
        self.auto = False if self.tracer else bool(state)
        return self.auto

    def tracer_auto_tracer_duration_set(self, dur):
        self.duration = dur

    def tracer_get_last_send(self):
        return 30.4

    def tracer_traces_get(self):
        return dict(self.traces)

    def get_be_tracer_alarm_hist(self):
        return {'MD1AAA': {}}

    def get_update_count(self):
        return self.wx

    # message windows (Fern-GUI S2 order 5)
    def get_aprs_msg_pool(self):
        return {'message': [{'from': 'MD2ABC', 'addresse': 'MD9OWN', 'message_text': 'hallo', 'msgNo': '3',
                             'rx_time': datetime(2026, 12, 24, 12, 0), 'path': ['MD3DIG*']}], 'bulletin': []}

    def get_spooler_buffer(self):
        return {3: {'msgNo': '3', 'N': 1, 'send_timer': 0.0}}

    def get_pn_msg_for_call(self, call):
        return [m for m in self.get_aprs_msg_pool()['message'] if m['addresse'] == call]

    @staticmethod
    def node_position(call):
        return (50.0, 8.0) if call == 'MD2ABC' else None

    @staticmethod
    def srv_status():
        # CORE>APRS-11: a server host and passcode in the sample world, so that the leak scan sees them if an
        # operator answer ever passes them on (aprs.srv_status keeps only running/problem/clients)
        return {'running': True, 'problem': '', 'clients': 2, 'host': 'aprs.example.org', 'passcode': '12345',
                'bind': '192.0.2.10', 'port': 10093}


def _core(ais):
    core = fake_core()
    core.get_aprs_ais = lambda: ais
    return core


class TestAprsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25aprs.aprs_ui_port'
    AREA = 'aprs'
    WX_START = datetime(2026, 12, 24, 12, 0).timestamp()     # local time, as the WX DB stores it
    SAMPLE_ARGS = {'call': 'MD2ABC', 'text': 'MD2ABC>APDR16:>status', 'start': WX_START, 'end': WX_START + 3600,
                   'resolution': 'minute', 'offset': 0, 'limit': 10,     # aprs.wx_export (slow, from R54)
                   'on': True, 'minutes': 60,                            # aprs.auto_tracer(_duration)
                   'packs': [], 'loc': 'JO31AA',                         # aprs.mon_text (slow, R58)
                   'own': 'MD9OWN', 'peer': 'MD2ABC', 'ts': 1000.0}      # aprs.read_mark (R58)

    def make_core(self):
        ais = FakeAis()
        ais.tracer = True
        ais.traces = {'MD2ABC': [{'call': 'MD2ABC', 'port_id': 1, 'distance': 12.5, 'path': ['MD3DIG*'],
                                  'rx_time': datetime(2026, 12, 24, 12, 0)}]}
        core = _core(ais)
        # aprs.wx_export (slow, R54) reads the statistics hub: a real one with the APRS provider over the fake
        # DB of the WX window tests (KOORDINATION>APRS-50)
        from ax25aprs.aprs_stat_provider import APRSStatProvider
        from core.statistics.hub import StatisticsHub
        from test_aprs_wx_window import _DB, wx_row
        db = _DB()
        for minute, temp in ((1, '3.5'), (5, '4.0'), (9, '4.5')):  # MD2ABC in the sample range: real values
            row = list(wx_row('MD2ABC', 0, temp))
            row[15] = datetime(2026, 12, 24, 12, minute).strftime('%Y-%m-%d %H:%M:%S')
            db.rows.append(tuple(row))
        hub = StatisticsHub(None, factories=())
        hub.register(APRSStatProvider(get_db=lambda: db))
        self.addCleanup(hub.stop, timeout=2.0)
        core.get_statistics = lambda: hub
        return core


class TestAutoTracerCommands(unittest.TestCase):
    """ KOORDINATION>APRS-52: the main window's auto tracer switch and duration over the facade """

    def run_cmd(self, ais, name, **args):
        import ax25aprs.aprs_ui_port  # noqa: F401  (registers)
        from core.ui_port import COMMANDS
        cmd = COMMANDS[name]
        return cmd.fnc(_core(ais), **cmd.check_args(args))

    def test_roles_and_local_only(self):
        import ax25aprs.aprs_ui_port  # noqa: F401
        from core.ui_port import COMMANDS
        for name in ('aprs.auto_tracer', 'aprs.auto_tracer_duration'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only),
                             (COMMANDS['aprs.tracer_active'].role, True), name)

    def test_switch(self):
        ais = FakeAis()
        self.run_cmd(ais, 'aprs.auto_tracer', on=True)
        self.assertTrue(ais.auto)
        self.run_cmd(ais, 'aprs.auto_tracer', on=False)
        self.assertFalse(ais.auto)
        ais.tracer = True                                   # the station's rule: not with the beacon tracer
        self.run_cmd(ais, 'aprs.auto_tracer', on=True)
        self.assertFalse(ais.auto)

    def test_duration_range(self):
        ais = FakeAis()
        for minutes in (5, 90, 1440):
            self.run_cmd(ais, 'aprs.auto_tracer_duration', minutes=minutes)
            self.assertEqual(ais.duration, minutes)
        for bad in (0, 4, 1441, -60):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.run_cmd(ais, 'aprs.auto_tracer_duration', minutes=bad)
        self.assertEqual(ais.duration, 1440)

    def test_types_checked(self):
        from core.ui_port.commands import CommandRefused
        for name, args in (('aprs.auto_tracer', {'on': 'yes'}), ('aprs.auto_tracer_duration', {'minutes': '60'})):
            with self.subTest(name), self.assertRaises((CommandRefused, TypeError, ValueError)):
                self.run_cmd(FakeAis(), name, **args)

    def test_without_aprs(self):
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            self.run_cmd(None, 'aprs.auto_tracer', on=True)


class TestWxExportSample(unittest.TestCase):
    def test_contract_core_exports_real_values(self):
        """ the contract's sample call gets a real export (KOORDINATION>APRS-50), not only empty buckets """
        import ax25aprs.aprs_ui_port as port
        contract = TestAprsUiPortContract('test_queries_answer_plain_and_wire_data')
        core = contract.make_core()
        self.addCleanup(contract.doCleanups)
        args = {k: v for k, v in contract.SAMPLE_ARGS.items() if k in ('call', 'start', 'end', 'resolution')}
        page = port._wx_export(core, offset=0, limit=port.WX_EXPORT_LIMIT_MAX, **args)
        self.assertEqual(page['total'], 60)
        self.assertEqual(page['csv'].count('\r\n'), 61)
        self.assertIn('4.5', page['csv'])
        self.assertIn('3.5', page['csv'])


class TestAprsUiPortValues(unittest.TestCase):
    def query(self, ais, name):
        import ax25aprs.aprs_ui_port  # noqa: F401  (registers)
        core = _core(ais)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        tasker_round(core)
        return thaw(LocalClient(core).query(name))

    def test_roles_and_local_only(self):
        import ax25aprs.aprs_ui_port  # noqa: F401
        from core.ui_port import QUERIES
        self.assertEqual(QUERIES['aprs.state'].role, 'viewer')
        self.assertEqual(QUERIES['aprs.traces'].role, 'operator')         # call signs and paths
        self.assertTrue(QUERIES['aprs.state'].local_only and QUERIES['aprs.traces'].local_only)
        self.assertEqual((QUERIES['aprs.state'].refresh_s, QUERIES['aprs.traces'].refresh_s), (2.0, 2.0))
        self.assertEqual((QUERIES['aprs.state'].dirty_on, QUERIES['aprs.traces'].dirty_on), ((), ()))

    def test_without_aprs(self):
        state = self.query(None, 'aprs.state')
        self.assertFalse(state['available'])
        self.assertFalse(state['tracer'] or state['auto_tracer'])
        self.assertEqual(self.query(None, 'aprs.traces'), [])

    def test_tracer_and_auto_tracer(self):
        ais = FakeAis()
        ais.tracer, ais.wx = True, 3
        state = self.query(ais, 'aprs.state')
        self.assertTrue(state['available'] and state['tracer'])
        self.assertFalse(state['auto_tracer'])
        self.assertEqual(state['auto_tracer_until'], 0.0)
        self.assertAlmostEqual(state['tracer_last_send'], time.time() - 30, delta=2)
        self.assertEqual((state['traces'], state['alarms'], state['wx_version'], state['auto_tracer_duration']),
                         (0, 1, 3, 60))
        ais = FakeAis()
        ais.auto, ais.auto_until = True, 1767000000.0
        state = self.query(ais, 'aprs.state')
        self.assertTrue(state['auto_tracer'])
        self.assertEqual(state['auto_tracer_until'], 1767000000.0)
        self.assertEqual(state['tracer_last_send'], 0.0)                    # tracer off: no last send

    def test_traces_newest_first_plain(self):
        ais = FakeAis()
        ais.traces = {'MD2ABC': [{'call': 'MD2ABC', 'port_id': 1, 'distance': None, 'path': ['MD3DIG*'],
                                  'rx_time': datetime(2026, 12, 24, 10, 0)}],
                      'MD4XYZ': [{'call': 'MD4XYZ', 'port_id': 'I-NET', 'distance': '3.5', 'path': [],
                                  'rx_time': datetime(2026, 12, 24, 11, 0)}],
                      'MD5NUL': []}
        rows = self.query(ais, 'aprs.traces')
        self.assertEqual([r['call'] for r in rows], ['MD4XYZ', 'MD2ABC'])
        self.assertEqual(rows[1], {'call': 'MD2ABC', 'port_id': '1', 'distance': 0.0, 'path': ['MD3DIG*'],
                                   'rx_time': datetime(2026, 12, 24, 10, 0).timestamp()})
        self.assertEqual(rows[0]['distance'], 3.5)

    def test_registered_in_areas(self):
        from core.ui_port import areas
        self.assertIn('ax25aprs.aprs_ui_port', areas.AREA_MODULES)
        self.assertEqual(areas.load(['ax25aprs.aprs_ui_port']).get('ax25aprs.aprs_ui_port', ''), '')


class TestRealAprsMain(unittest.TestCase):
    """ the getters the module reads exist on the real APRSmain (fakes, APRS-IS off, nothing sent) """

    def test_state_from_real_aprs_main(self):
        from aprs_fakes import aprs_cfg_patch, make_aprs_main
        with aprs_cfg_patch():
            main, _handler = make_aprs_main()
            self.assertEqual(main.get_update_count(), 0)
            self.assertFalse(main.get_update_tr())
            raw = 'MD2WXA>APRS:_10090556c220s004g005t077r000p000P000h50b09900'
            self.assertTrue(main._aprs_wx.aprs_wx_msg_rx({'from': 'MD2WXA', 'raw': raw,
                                                         'weather': {'temperature': 25.0}}))
            self.assertTrue(main.get_update_tr())                       # the old flag is used up by reading
            self.assertEqual(main.get_update_count(), 1)                # the counter is not
            self.assertEqual(main.get_update_count(), 1)
            self.assertIsInstance(main.tracer_auto_tracer_get_duration(), int)
            import ax25aprs.aprs_ui_port as port
            core = _core(main)
            state = port._state(core)
            self.assertTrue(state['available'])
            self.assertEqual(state['wx_version'], 1)
            self.assertIsInstance(port._traces(core), list)


if __name__ == '__main__':
    unittest.main()
