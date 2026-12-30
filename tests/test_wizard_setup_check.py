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
from tests.display_ok import display_ok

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

    def test_tnc2emu_clashes(self):
        """ DEV-TNC E4: the TNC2 emulator shares TCP ports with Telnet, devices with KISS serial ports """
        def emu(**kw):
            return {'parm_PortName': 'Emu', 'parm_PortTyp': 'TNC2-EMU', 'parm_StationCalls': ['MD1ABC'],
                    'parm_tnc2emu': kw}
        ports = {
            0: dict(GOOD_PORTS[0]),
            1: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10093),
                'parm_telnet': {'station': 'MD2NOD'}},
            2: emu(transport='tcp', tcp_port=10093),
            3: {'parm_PortName': 'TNC', 'parm_PortTyp': 'KISSSER', 'parm_PortParm': ('/dev/ttyS1', 9600),
                'parm_StationCalls': ['MD1ABC']},
            4: emu(transport='serial', ser_dev='/dev/ttyS1'),
            5: emu(transport='pty', pty_link='/tmp/popt-tnc'),
            6: emu(transport='pty', pty_link='/tmp/popt-tnc'),
            7: emu(transport='tcp', tcp_port=10095),
            8: emu(transport='pty', pty_link=''),
            9: emu(transport='pty', pty_link=''),
        }
        out = check_setup(GOOD_STATIONS, ports, [], 'JO62')
        self.assertEqual([f.args for f in out if f.text_key == 'wz_ck_port_clash'], [(1, 2), (3, 4), (5, 6)])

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


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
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

    def _rows(self):
        return [(self.win.tree.item(i, 'text'), str(self.win.tree.item(i, 'values')[0]))
                for i in self.win.tree.get_children()]

    def test_lists_findings_and_opens_fix(self):
        rows = self._rows()
        self.assertTrue(any('keinen Port' in t for _m, t in rows), rows)
        self.assertEqual(rows[0][0], '✖')                       # errors first, marked
        self.assertIn('2 Fehler', str(self.win.summary.cget('text')))
        # the chosen finding in full below the list, with the button that fixes it
        port = next(i for i in self.win.tree.get_children() if 'keinen Port' in str(self.win.tree.item(i, 'values')[0]))
        self.win.tree.selection_set(port)
        self.win.tree.event_generate('<<TreeviewSelect>>')     # a click sends it; a hidden window not always
        self.root.update()
        self.assertIn('keinen Port', str(self.win.detail.cget('text')))
        self.assertEqual(str(self.win.fix_button.cget('text')), 'Port-Assistent')
        self.win.fix_button.invoke()
        self.assertEqual(self.opened, ['port'])
        self.win.fix()                                          # double click does the same
        self.assertEqual(self.opened, ['port', 'port'])

    def test_tiles_open_assistants(self):
        self.win.open('beacon')
        self.assertEqual(self.opened, ['beacon'])
        self.assertEqual(sorted(self.win.tiles), ['access', 'aprs', 'bbs', 'beacon', 'converse', 'netrom', 'node', 'port', 'tnn'])
        # three tiles per row
        rows = sorted({int(tile.grid_info()['row']) for tile in self.win.tiles.values()})
        self.assertEqual(rows, list(range((len(self.win.tiles) + 2) // 3)))

    def test_window_does_not_scroll(self):
        # user rule (DEV-GUI, GUI>PLAN-WIZARD-2): no scrolling window at 1280x720 and 1536x810, also with
        # 10 % larger fonts; only the finding list (a Treeview) scrolls inside itself
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts, scroll_report
        for factor in (1.0, 1.1):
            with self.subTest(fonts=factor):
                if factor != 1.0:
                    scale_fonts(self.root, factor)
                self.win.close()
                from gui.wizard.center_app import SetupCenter
                self.win = SetupCenter(self.root, lang=0, check=lambda: self.result, opener=self.opened.append)
                self.assertEqual(scroll_report(self.win.win), [])
                for width, height in ((1280, 720), (1536, 810)):
                    # the window as _center() sizes it on that screen
                    self.win.win.geometry(f'980x{min(660, height - 60)}')
                    self.win.win.update()
                    self.assertEqual(overflow(self.win.win), [], (factor, width, height))
                    # grid squeezes the tile rows without a cut widget: the window must not ask for more
                    self.assertLessEqual(self.win.win.winfo_reqheight(), min(660, height - 60) + 4,
                                         (factor, width, height))

    def test_all_ok_and_refresh(self):
        self.result = []
        self.win.refresh()
        self.assertTrue(any('Alles in Ordnung' in t for _m, t in self._rows()), self._rows())
        self.assertIsNone(self.win.selected())
        self.assertFalse(self.win.fix_button.winfo_ismapped())
        closed = []
        self.win._on_close = lambda: closed.append(1)
        self.win.close()
        self.win.close()
        self.assertEqual(closed, [1])


if __name__ == '__main__':
    unittest.main()
