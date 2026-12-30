"""
GUI-315 (user bug "no QSO colours in the remote GUI", KOORDINATION>CORE-256): cfg.get is admin, so a viewer or
operator got no station config and its own connections ran white. stat.qso_colors gives only the QSO window
colours of the own stations, {call: {'tx', 'rx', 'bg'}}, to viewer and above, local and over the network - no
other field of the station config (password, CLI, ports, texts). Fake config, no Tk. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port import areas
from core.ui_port.queries import QUERIES
from test_ui_port_s2_facade import fake_core, rq

SECRET = 'geheim-MD9PWD'

STATIONS = {
    'MD2ABC': {'stat_parm_qso_col_text_tx': '#FFAA00', 'stat_parm_qso_col_text_rx': '#00ff06',
               'stat_parm_qso_col_bg': '#000000', 'stat_parm_cli': 'NODE', 'stat_parm_pipe': {'x': 1},
               'stat_parm_Name': 'Sysop', 'stat_parm_cli_ctext': 'hello', 'stat_parm_qso_col_extra': 'x',
               'stat_parm_sysop_pw': SECRET, 'stat_parm_pw': SECRET},
    'MD3XYZ': {'stat_parm_qso_col_text_tx': 'red; drop', 'stat_parm_qso_col_text_rx': None,
               'stat_parm_qso_col_bg': '#abc'},
}


def setUpModule():
    areas.load()


class TestQsoColors(unittest.TestCase):
    def setUp(self):
        cfg = NS(get_stat_CFGs=lambda: {k: dict(v) for k, v in STATIONS.items()})
        p = mock.patch('cfg.popt_config.POPT_CFG', cfg)
        p.start()
        self.addCleanup(p.stop)
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()     # the query runs here, as in the tasker

    def ask(self, role, origin='net'):
        return rq(self.core, role, 'stat.qso_colors', {}, origin=origin)

    def test_registered_viewer_on_the_network(self):
        q = QUERIES['stat.qso_colors']
        self.assertEqual(q.role, 'viewer')
        self.assertFalse(q.local_only)
        self.assertFalse(q.slow)

    def test_every_role_gets_the_colours_only(self):
        from cfg.constant import DEF_STAT_QSO_RX_COL, DEF_STAT_QSO_TX_COL
        want = {'MD2ABC': {'tx': '#ffaa00', 'rx': '#00ff06', 'bg': '#000000'},
                'MD3XYZ': {'tx': DEF_STAT_QSO_TX_COL, 'rx': DEF_STAT_QSO_RX_COL, 'bg': '#abc'}}
        for role in ('viewer', 'operator', 'admin'):
            for origin in ('net', 'local'):
                with self.subTest(role=role, origin=origin):
                    self.assertEqual(self.ask(role, origin), want)

    def test_no_secret_and_no_other_field(self):
        """ counter-check against a secret field: neither the password nor any other key or value comes """
        got = self.ask('viewer')
        text = repr(got)
        self.assertNotIn(SECRET, text)
        for word in ('pw', 'cli', 'pipe', 'Name', 'ctext', 'extra', 'Sysop', 'hello', 'NODE'):
            self.assertNotIn(word, text)
        self.assertEqual({k for v in got.values() for k in v}, {'tx', 'rx', 'bg'})

    def test_bad_values_and_bounds(self):
        from core.ui_port import settings_port
        many = {f'MD{i % 9 + 1}A{i:02d}': {'stat_parm_qso_col_bg': '#123456'} for i in range(100)}
        many[''] = {'stat_parm_qso_col_bg': '#123456'}
        many['MD1BAD'] = 'no dict'
        with mock.patch('cfg.popt_config.POPT_CFG', NS(get_stat_CFGs=lambda: many)):
            got = self.ask('viewer')
        self.assertLessEqual(len(got), settings_port.QSO_COLORS_MAX)
        self.assertNotIn('', got)
        self.assertNotIn('MD1BAD', got)
        for value in ('url(x)', '#12345', '#gggggg', 123, ['#fff'], '#fff\n'):
            self.assertEqual(settings_port._qso_color(value, '#000001'), '#000001', repr(value))

    def test_below_viewer_refused(self):
        from core.ui_port.queries import QueryRefused
        with self.assertRaises(QueryRefused):
            self.ask('nobody')


if __name__ == '__main__':
    unittest.main()
