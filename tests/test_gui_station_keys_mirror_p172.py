"""
PRIO 172 S5 point 6 (KOORDINATION>GUI-2-125, GUI>GUI-2-52): the keys of gui_main_parm the core uses (station
position, beacon switch, box mail ...: cfg_mirror.STATION_GUI_KEYS of DEV-GUI) are read by the windows over the
config mirror, never from POPT_CFG - in a remote GUI POPT_CFG is the computer it runs on, the mirror the station.
Window side only: which keys the mirror takes from the core is DEV-GUI's (cfg_mirror), the way DEV-Core's.
Counter-check: POPT_CFG holds other values; they must not show. Ratchet: no new direct read in gui/.
"""
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATION = {'gui_cfg_locator': 'JO62QM', 'gui_cfg_qth': 'MD5 station', 'gui_cfg_beacon': True,
           'gui_parm_boxmail_on': False}
LOCAL = {'gui_cfg_locator': 'AA00AA', 'gui_cfg_qth': 'this computer', 'gui_cfg_beacon': False,
         'gui_parm_boxmail_on': True}
# the station keys of GUI>GUI-2-52 and the getters that read them
KEYS = ('gui_cfg_locator', 'gui_cfg_qth', 'gui_cfg_beacon', 'gui_cfg_rx_echo', 'param_autosave',
        'gui_parm_boxmail_on', 'gui_cfg_sound', 'gui_cfg_sprech', 'gui_cfg_sprech_engine')
GETTERS = ('get_guiCFG_locator', 'get_guiCFG_qth')
# the reads left (only shrinks): the first start runs only on the local computer (PoPT.py). The main window's
# switches and the general settings page read the whole area (load_guiPARM_main): DEV-GUI's mirror part
LEFT = {
    'gui/wizard/first_start_app.py': 'first start: local only',
}


class Mirror:
    """ the main window's config mirror as a remote GUI holds it (the station's values) """
    def get_guiCFG_locator(self):
        return STATION['gui_cfg_locator']

    def get_guiCFG_qth(self):
        return STATION['gui_cfg_qth']

    def get_guiPARM_main_param_by_key(self, key):
        return STATION.get(key)

    def load_guiPARM_main(self):
        return dict(STATION)


class TestReadOverTheMirror(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(POPT_CFG, 'get_guiCFG_locator', lambda: LOCAL['gui_cfg_locator']),
                   mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', lambda k: LOCAL.get(k)),
                   mock.patch.object(POPT_CFG, 'load_guiPARM_main', lambda: dict(LOCAL)),
                   mock.patch('gui.guiMain.ui_access.mirror_of', lambda owner: Mirror())]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_beacon_switch_without_the_box(self):
        from gui.wizard.beacon_app import beacon_switch
        self.assertTrue(beacon_switch(SimpleNamespace()))                   # before: False (POPT_CFG)

    def test_beacon_switch_the_box_first(self):
        from gui.wizard.beacon_app import beacon_switch
        box = SimpleNamespace(get=lambda: False)
        self.assertFalse(beacon_switch(SimpleNamespace(setting_bake=box)))  # counter-check: the box wins

    def test_box_mail_switch(self):
        from gui.boxmail import hook
        self.assertFalse(hook.is_enabled(SimpleNamespace()))                # before: True (POPT_CFG)

    def test_box_mail_set_keeps_the_station_area(self):
        from gui.boxmail import hook
        sent = []
        with mock.patch('gui.guiMain.ui_access.gui_cfg_set', lambda o, area, value: sent.append((area, value))):
            hook.set_enabled(True, owner=SimpleNamespace())
        self.assertEqual(sent, [('gui_main_parm', dict(STATION, gui_parm_boxmail_on=True))])

    def test_aprs_wizard_gets_the_station_locator(self):
        from gui.wizard import aprs_app
        got = {}

        def build(*args, **kwargs):
            got['loc'] = args[4]
            raise RuntimeError('stop')
        client = object()
        with mock.patch.object(aprs_app, 'ui_client', lambda gui: client), \
                mock.patch.object(aprs_app, 'build_args', lambda c, w: {'aprs_ais': {}, 'aprs_igate': {},
                                                                         'ports': {}, 'station_keys': []}), \
                mock.patch.object(aprs_app.aprs_wizard, 'build', build), \
                self.assertRaises(RuntimeError):
            aprs_app.open_aprs_wizard(SimpleNamespace())
        self.assertEqual(got['loc'], 'JO62QM')                              # before: AA00AA (POPT_CFG)


class TestNoDirectRead(unittest.TestCase):
    """ ratchet: a station key of gui_main_parm read from POPT_CFG in gui/ only in LEFT """

    @staticmethod
    def hits():
        found = {}
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
                with open(path, encoding='utf-8') as fh:
                    tree = ast.parse(fh.read())
                for node in ast.walk(tree):
                    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name) and node.func.value.id == 'POPT_CFG'):
                        continue
                    attr = node.func.attr
                    key = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
                    if attr in GETTERS or (attr == 'get_guiPARM_main_param_by_key' and key in KEYS):
                        found.setdefault(rel, []).append(node.lineno)
        return found

    def test_only_the_left_ones(self):
        new = {f: lines for f, lines in self.hits().items() if f not in LEFT}
        self.assertEqual({}, new, 'read the station key over the mirror (ui_access.mirror_of), not POPT_CFG')

    def test_the_list_only_shrinks(self):
        hits = self.hits()
        gone = [f for f in LEFT if f not in hits]
        self.assertEqual([], gone, 'fixed - take it out of LEFT')


if __name__ == '__main__':
    unittest.main()
