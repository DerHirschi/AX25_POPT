"""R58 (KOORDINATION>APRS-56 a): the APRS helpers the GUI imports live in Tk- and core-free modules
(ax25aprs/aprs_checks.py, aprs_srv_config.py) and the limits in aprs_limits_constant.py. The core modules
re-export them unchanged; the settings tab APRS-IS asks aprs.filter_limited instead of importing the
inventory. Calls MD<n>xxx only, addresses RFC 5737."""
import unittest
from unittest import mock

from ax25aprs import aprs_checks, aprs_limits_constant as lim, aprs_srv_config


class TestReExports(unittest.TestCase):
    def test_core_modules_keep_their_names(self):
        from ax25aprs import aprs_dec, aprs_runtime, aprs_server, aprs_srv_sec, aprs_station, aprs_wx
        self.assertIs(aprs_dec.is_cq_call, aprs_checks.is_cq_call)
        self.assertIs(aprs_dec.parse_aprs_fm_aprsframe, aprs_checks.parse_aprs_fm_aprsframe)
        self.assertIs(aprs_station.ais_config_problem, aprs_checks.ais_config_problem)
        self.assertIs(aprs_runtime.node_limits_from_text, aprs_checks.node_limits_from_text)
        self.assertIs(aprs_server.cfg_from_form, aprs_srv_config.cfg_from_form)
        self.assertIs(aprs_server.check_config, aprs_srv_config.check_config)
        self.assertIs(aprs_srv_sec.network_is_private, aprs_srv_config.network_is_private)
        for name in ('MAX_CLIENTS', 'MAX_PER_IP', 'SECRET_MIN_LEN', 'DEFAULT_PORT', 'LOGIN_TIMEOUT_PUBLIC'):
            self.assertEqual(getattr(aprs_server, name), getattr(lim, name), name)
        self.assertEqual(aprs_runtime.APRS_NODE_MAX_DEFAULT, lim.APRS_NODE_MAX_DEFAULT)
        self.assertEqual(aprs_wx.WX_KEEP_DAYS_DEFAULT, lim.WX_KEEP_DAYS_DEFAULT)

    def test_values_unchanged(self):
        self.assertEqual((lim.MAX_CLIENTS, lim.SECRET_MIN_LEN, lim.DEFAULT_PORT), (16, 12, 14580))
        self.assertEqual((lim.APRS_NODE_KEEP_DAYS_DEFAULT, lim.APRS_NODE_MAX_DEFAULT), (30, 20000))
        self.assertEqual((lim.NODE_MAX_RANGE, lim.NODE_KEEP_DAYS_RANGE), ((1000, 200000), (0, 3650)))
        self.assertEqual(lim.WX_KEEP_DAYS_DEFAULT, 365)

    def test_stat_columns_shared(self):
        from ax25aprs import aprs_stat_provider, aprs_wx_stat_constant
        self.assertIs(aprs_stat_provider.STATION_COLUMNS, aprs_wx_stat_constant.STATION_COLUMNS)
        self.assertIs(aprs_stat_provider.WX_METRICS, aprs_wx_stat_constant.WX_METRICS)


class TestChecks(unittest.TestCase):
    def test_wx_keep_days_of(self):
        self.assertEqual(aprs_checks.wx_keep_days_of({}), 365)
        self.assertEqual(aprs_checks.wx_keep_days_of({'aprs_wx_keep_days': '7'}), 7)
        self.assertEqual(aprs_checks.wx_keep_days_of({'aprs_wx_keep_days': -3}), 0)
        self.assertEqual(aprs_checks.wx_keep_days_of(None), 365)

    def test_wx_keep_days_without_cfg_reads_the_config(self):
        from ax25aprs import aprs_wx
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_aprs_ais', return_value={'aprs_wx_keep_days': 9}):
            self.assertEqual(aprs_wx.wx_keep_days(), 9)

    def test_node_limits(self):
        values, bad = aprs_checks.node_limits_from_text('5000', 'x')
        self.assertEqual(values, {'aprs_node_keep_days': 3650, 'aprs_node_max': 20000})
        self.assertEqual(bad, ['aprs_node_max'])

    def test_small_checks(self):
        self.assertTrue(aprs_checks.is_cq_call('CQ'))
        self.assertFalse(aprs_checks.is_cq_call('MD2ABC'))
        self.assertEqual(aprs_checks.ais_config_problem('MD2ABC', '', ('192.0.2.1', 14580)), 'pass')
        self.assertEqual(aprs_checks.ais_config_problem('MD2ABC', 'x', ('192.0.2.1', 14580)), '')
        self.assertEqual(aprs_checks.parse_aprs_fm_aprsframe('kaputt'), {})
        pack = aprs_checks.parse_aprs_fm_aprsframe('MD2ABC>APZPOP,WIDE1-1::MD3ABC   :dummy')
        self.assertEqual(pack.get('addresse'), 'MD3ABC')

    def test_srv_form(self):
        cfg, error, _arg, _confirm = aprs_srv_config.cfg_from_form({}, True, '127.0.0.1', '10093', '', '99', False)
        self.assertEqual(error, '')
        self.assertEqual(cfg['max_clients'], lim.MAX_CLIENTS)


class TestFilterLimitedQuery(unittest.TestCase):
    def _query(self, text):
        from core.ui_port.queries import QUERIES
        from aprs_ui_client import aprs_core
        core = aprs_core(object())          # first: it imports ax25aprs.aprs_ui_port, which registers aprs.*
        return QUERIES['aprs.filter_limited'].fnc(core, text=text)

    def test_answers_like_the_inventory(self):
        from ax25aprs.aprs_inventory import is_filter_limited
        for text in ('r/50/8/100', 'b/MD1ABC', '', 'r/0/0/99999'):
            self.assertEqual(self._query(text), is_filter_limited(text), text)

    def test_none_without_limits(self):
        with mock.patch('ax25aprs.aprs_inventory.is_filter_limited', side_effect=AttributeError('x')):
            self.assertIsNone(self._query('r/50/8/100'))


class TestBeaconScheduleDefault(unittest.TestCase):
    def test_same_as_planner_default(self):
        from schedule.popt_sched import getNew_schedule_config
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import _default_schedule
        # R69 L2: a new beacon of the settings window gets the wizard's interval (30 min), else the planner default
        self.assertEqual(_default_schedule(), dict(getNew_schedule_config(), repeat_min=30))


if __name__ == '__main__':
    unittest.main()
