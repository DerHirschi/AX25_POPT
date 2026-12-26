"""
R65 S2 rest A (DEV-GUI): the last windows that read the core's config straight from POPT_CFG (DX mode, new
connection, splash, message center + signatures, port groups, station monitor) read over the config mirror of
their main window (ui_access.mirror_of). The ratchet (tests/test_ui_port_arch_s2) counts POPT_CFG reads; here
the owner a reader is handed reaches the mirror. Calls MD<n>xxx only.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.cfg_mirror import CfgMirror
from cfg.popt_config import POPT_CFG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Mirror(CfgMirror):
    """ a mirror of the main window whose reads answer from a dict (never POPT_CFG) """

    def __init__(self, values):
        super().__init__()
        self.values = values
        self.asked = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        def read(*args, **kwargs):
            self.asked.append((name, args))
            return self.values[name](*args, **kwargs)
        return read


class TestReadsOverTheMainWindowsMirror(unittest.TestCase):

    def setUp(self):
        self.mirror = Mirror({
            'get_CFG_by_key': lambda key: {'shutdown_cfg': {'disconnect_timeout': 33},
                                           'pms_quote': {'on': False, 'max_lines': 5, 'cut_old': False},
                                           'pms_signatures': {'sigs': [{'name': 'kurz', 'text': '73'}],
                                                              'default': {}}}[key],
            'get_stat_CFGs_by_typ': lambda typ: {'MD1ABC': {}, 'MD2ABC': {}},
        })
        self.main = SimpleNamespace(cfg_mirror=self.mirror)
        for name in ('get_CFG_by_key', 'get_stat_CFGs_by_typ'):
            p = mock.patch.object(POPT_CFG, name, side_effect=AssertionError(f'POPT_CFG.{name}'))
            p.start()
            self.addCleanup(p.stop)

    def test_exit_window_time_limit(self):
        from gui import guiSplash
        self.assertEqual(guiSplash.exit_max_s(self.main), 33 + guiSplash.EXIT_EXTRA_S)
        self.assertEqual(self.mirror.asked, [('get_CFG_by_key', ('shutdown_cfg',))])

    def test_splash_controller_keeps_its_owner(self):
        from gui.guiSplash import SplashController
        ctl = SplashController(mock.Mock(), owner=self.main)
        self.assertIs(ctl._owner, self.main)
        path = os.path.join(ROOT, 'gui', 'guiMain', 'guiMain.py')
        with open(path, encoding='utf-8') as fh:
            self.assertIn('shutdown_coordinator(), owner=self)', fh.read())    # the main window hands itself

    def test_quote_and_signatures(self):
        from gui.msgcenter import center_win as cw
        self.assertFalse(cw.quote_cfg(self.main)['on'])
        self.assertEqual([s['name'] for s in cw.signature_cfg(self.main)['sigs']], ['kurz'])

    def test_own_station_calls(self):
        from gui.msgcenter.signature_win import own_station_calls
        self.assertEqual(sorted(own_station_calls(self.main)), ['MD1ABC', 'MD2ABC'])


if __name__ == '__main__':
    unittest.main()
