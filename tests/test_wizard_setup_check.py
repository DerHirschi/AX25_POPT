"""
'Check the setup' (DEV-Wizard S9): a deliberately wrong configuration is found (plan acceptance: station
without port, Telnet on 0.0.0.0 with guest login, ...), a good one gives no findings, the window lists the
findings and opens the fixing assistant. Example values: calls MD<n>xxx, ports from 10093.
"""
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import setup_check
from core.wizard.setup_check import check_setup

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GOOD_STATIONS = {'MD1ABC': {'stat_parm_cli': 'USER'}, 'MD2NOD': {'stat_parm_cli': 'NODE'}}
GOOD_PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 8001),
        'parm_StationCalls': ['MD1ABC', 'MD2NOD']},
    1: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10094),
        'parm_StationCalls': ['MD2NOD'], 'parm_telnet': {'station': 'MD2NOD', 'guest_login': False}},
}
GOOD_BEACON = {'port_id': 0, 'own_call': 'MD1ABC', 'dest_call': 'BEACON', 'is_enabled': True, 'typ': 'Text',
               'text': 'MD1ABC QTH', 'scheduler_cfg': {'repeat_min': 30, 'set_interval': True}}


def _keys(findings):
    return [f.text_key for f in findings]



def _destroy(root):
    """ addCleanup: the Tk root goes also when setUp or the test fails (a left root takes the images of
    later tests, DEV-Testwache 'image pyimageN doesn't exist') """
    try:
        root.destroy()
    except Exception:
        pass

class TestCheck(unittest.TestCase):

    def test_good_setup_has_no_findings(self):
        self.assertEqual(check_setup(GOOD_STATIONS, GOOD_PORTS, [GOOD_BEACON], 'JO62QM'), [])

    def test_mcast_station_on_port(self):
        """ User report R35: a port naming the MCAST server station is no 'unknown call'; a deleted
        station still is. The MCAST station stays out of 'no own station' and 'station without port'. """
        stations = dict(GOOD_STATIONS, MD9MC={'stat_parm_cli': 'MCAST'})
        ports = dict(GOOD_PORTS)
        ports[2] = {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093),
                    'parm_StationCalls': ['MD9MC']}
        out = check_setup(stations, ports, [GOOD_BEACON], 'JO62QM')
        self.assertEqual(_keys(out), [])
        ports[2] = dict(ports[2], parm_StationCalls=['MD9MC', 'MD7OLD'])          # MD7OLD was deleted
        out = check_setup(stations, ports, [GOOD_BEACON], 'JO62QM')
        self.assertEqual([(f.text_key, f.args) for f in out],
                         [('wz_ck_port_unknown_call', (2, 'AXIP', 'MD7OLD'))])
        # only an MCAST station: still no own station
        self.assertIn('wz_ck_no_station', _keys(check_setup({'MD9MC': {'stat_parm_cli': 'MCAST'}}, ports, [], '')))
        # an MCAST station on no port gets no 'station without port'
        out = check_setup(stations, GOOD_PORTS, [GOOD_BEACON], 'JO62QM')
        self.assertEqual(_keys(out), [])

    def test_empty_setup(self):
        out = check_setup({}, {}, [], '')
        self.assertEqual(_keys(out), ['wz_ck_no_station', 'wz_ck_no_port', 'wz_ck_no_locator'])
        self.assertEqual(out[1].fix, setup_check.FIX_PORT)

    def test_wrong_copy_config(self):
        """ Plan S9 acceptance: station without port, Telnet 0.0.0.0 with guests, and more. """
        stations = dict(GOOD_STATIONS, MD3XYZ={'stat_parm_cli': 'USER'}, MD9MC={'stat_parm_cli': 'MCAST'})
        ports = {
            0: dict(GOOD_PORTS[0]),
            1: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('0.0.0.0', 10094),
                'parm_telnet': {'station': 'MD2NOD', 'guest_login': True}},
            2: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093),
                'parm_StationCalls': []},
            3: {'parm_PortName': 'AXIP2', 'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093),
                'parm_StationCalls': ['MD7OLD']},
            4: {'parm_PortName': 'Modem2', 'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('localhost', 8001),
                'parm_StationCalls': ['MD1ABC']},
        }
        beacons = [
            dict(GOOD_BEACON, scheduler_cfg={'repeat_min': 2, 'set_interval': True}, text=''),
            dict(GOOD_BEACON, own_call='MD8FOO', port_id=7),
            dict(GOOD_BEACON, own_call='NOCALL'),           # an empty tab of the beacon settings: ignored
        ]
        out = check_setup(stations, ports, beacons, 'JO62', beacon_switch=False,
                          aprs_ais={'ais_active': True}, aprs_igate={'igate_active': True, 'igate_is_to_rf': True})
        keys = _keys(out)
        self.assertEqual(keys[:3], ['wz_ck_port_clash', 'wz_ck_port_clash', 'wz_ck_beacon_port'])   # errors first
        self.assertEqual([f.args for f in out if f.text_key == 'wz_ck_port_clash'], [(2, 3), (0, 4)])
        for key in ('wz_ck_station_no_port', 'wz_ck_port_no_station', 'wz_ck_port_unknown_call',
                    'wz_ck_telnet_open_guest', 'wz_ck_beacon_often', 'wz_ck_beacon_empty', 'wz_ck_beacon_call',
                    'wz_ck_bad_locator', 'wz_ck_igate_rf', 'wz_ck_beacon_switch_off'):
            self.assertIn(key, keys)
        no_port = [f for f in out if f.text_key == 'wz_ck_station_no_port']
        self.assertEqual([f.args for f in no_port], [('MD3XYZ',)])      # the multicast station is left out
        often = next(f for f in out if f.text_key == 'wz_ck_beacon_often')
        self.assertEqual(often.args, ('MD1ABC', 'BEACON', 0, 2))
        levels = [setup_check.LEVELS.index(f.level) for f in out]
        self.assertEqual(levels, sorted(levels))

    def test_telnet_without_node_and_open_without_guests(self):
        ports = {1: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('0.0.0.0', 10094),
                     'parm_telnet': {'station': 'MD1ABC'}}}
        out = check_setup(GOOD_STATIONS, ports, [], 'JO62QM')
        self.assertEqual(_keys(out), ['wz_ck_telnet_no_node', 'wz_ck_station_no_port', 'wz_ck_station_no_port',
                                      'wz_ck_telnet_open'])

    def test_switched_off_beacon_is_quiet(self):
        beacon = dict(GOOD_BEACON, is_enabled=False, text='', scheduler_cfg={'repeat_min': 1})
        self.assertEqual(check_setup(GOOD_STATIONS, GOOD_PORTS, [beacon], 'JO62QM', beacon_switch=False), [])

    def test_texts_exist_and_fit(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        import re
        with open(setup_check.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_ck_[a-z0-9_]+)'", src))):
            self.assertIn(key, STR_TABLE_WIZARD, key)
        for fix in (setup_check.FIX_PORT, setup_check.FIX_BEACON, setup_check.FIX_SETTINGS):
            self.assertIn('wz_sc_fix_' + fix, STR_TABLE_WIZARD)
        # placeholders match the arguments the check gives
        out = check_setup(dict(GOOD_STATIONS, MD3XYZ={}), {
            0: dict(GOOD_PORTS[0], parm_StationCalls=['MD7OLD']),
            2: dict(GOOD_PORTS[0], parm_StationCalls=[]),
            5: {'parm_PortName': 'T', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('0.0.0.0', 1),
                'parm_telnet': {'guest_login': True}}},
            [dict(GOOD_BEACON, own_call='MD8FOO', port_id=9, text='', scheduler_cfg={'repeat_min': 1})], 'XX',
            beacon_switch=False, aprs_ais={'ais_active': True}, aprs_igate={'igate_active': 1, 'igate_is_to_rf': 1})
        self.assertGreater(len(out), 8)
        for f in out:
            for lang in (0, 1, 2):
                text = STR_TABLE_WIZARD[f.text_key][lang]
                self.assertEqual(text.count('{}'), len(f.args), (f.text_key, lang))


REAL = r"""
import sys
sys.path.insert(0, sys.argv[1])
from core.wizard import setup_check
print(sorted(f.text_key for f in setup_check.check_popt_cfg()))
"""


class TestRealConfig(unittest.TestCase):

    def test_fresh_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
            res = subprocess.run([sys.executable, '-c', REAL, REPO], cwd=tmp, capture_output=True, text=True,
                                 timeout=120, env=env)
            self.assertEqual(res.returncode, 0, res.stderr[-2000:])
            self.assertIn("'wz_ck_no_port'", res.stdout)
            self.assertIn("'wz_ck_no_station'", res.stdout)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestSetupCenterWindow(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.opened = []
        self.result = check_setup({}, {}, [], '')
        from gui.wizard.center_app import SetupCenter
        self.win = SetupCenter(self.root, lang=0, check=lambda: self.result, opener=self.opened.append)
        self.root.update_idletasks()


    def _all(self, widget, cls):
        out = []
        for child in widget.winfo_children():
            if isinstance(child, cls):
                out.append(child)
            out += self._all(child, cls)
        return out

    def test_lists_findings_and_opens_fix(self):
        from tkinter import ttk
        texts = [str(lbl.cget('text')) for lbl in self._all(self.win.list, ttk.Label)]
        self.assertTrue(any('keinen Port' in t for t in texts), texts)
        buttons = {str(b.cget('text')): b for b in self._all(self.win.list, ttk.Button)}
        self.assertIn('Port-Assistent', buttons)
        buttons['Port-Assistent'].invoke()
        self.assertEqual(self.opened, ['port'])
        self.assertIn('2 Fehler', str(self.win.summary.cget('text')))

    def test_tiles_open_assistants(self):
        self.win.open('beacon')
        self.assertEqual(self.opened, ['beacon'])
        self.assertEqual(sorted(self.win.tiles), ['access', 'aprs', 'bbs', 'beacon', 'converse', 'netrom', 'node', 'port', 'tnn'])
        # two tiles per row (more assistants follow)
        rows = sorted({int(tile.grid_info()['row']) for tile in self.win.tiles.values()})
        self.assertEqual(rows, list(range((len(self.win.tiles) + 1) // 2)))

    def test_all_ok_and_refresh(self):
        from tkinter import ttk
        self.result = []
        self.win.refresh()
        texts = [str(lbl.cget('text')) for lbl in self._all(self.win.list, ttk.Label)]
        self.assertTrue(any('Alles in Ordnung' in t for t in texts), texts)
        closed = []
        self.win._on_close = lambda: closed.append(1)
        self.win.close()
        self.win.close()
        self.assertEqual(closed, [1])


if __name__ == '__main__':
    unittest.main()
