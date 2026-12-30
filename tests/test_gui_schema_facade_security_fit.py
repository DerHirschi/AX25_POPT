"""GUI-2-67: the schema window over the S2 facade shows the security box from security_lines/security_system of
schema.state (no security snapshot) and fits without scrolling: 1280x720 and 1536x810, 11 languages, +10 % fonts."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from core.security import lines as core_lines
from fake_ui_client import FakeUiClient
from gui.schema import sources as src
from test_gui_schema_no_box_crossing import cases
from fit_themes import each_theme  # noqa: E402
from tests.display_ok import display_ok

SNAP = {'status': {'running': True, 'enabled': True, 'calls': 0, 'events_1h': 41, 'bans': 2, 'notices_open': 1,
                   'incoming_mode': 'deny',
                   'per_service': {'lines': {('axip', 3): {'events_1h': 41, 'alerts_1h': 1, 'last': 880.0},
                                             ('telnet', 4): {'events_1h': 7, 'alerts_1h': 0, 'last': 870.0}},
                                   'bans': {'axip': 1, 'telnet': 1}}},
        'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp', 'local': ('192.0.2.5', 10093)},
                     {'service': 'telnet', 'port_id': 4, 'proto': 'tcp', 'local': ('192.0.2.5', 10094)},
                     {'service': 'tnc_emu', 'port_id': 5, 'proto': 'tcp', 'local': ('192.0.2.5', 10095)}],
        'bans': [{'key': '198.51.100.7', 'start': 50.0, 'service': 'axip'}],
        'alerts': [{'t': 880.0}], 'events': []}


def facade_state() -> dict:
    state = dict(cases()['digi_axip'], security=None, security_state=None)
    state['security_lines'] = core_lines.line_rows(SNAP, {}, 900.0)
    state['security_system'] = core_lines.system_facts(SNAP, 900.0)
    return state


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestFacadeSecurityFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.lang = 0
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang),
                      mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', lambda key: None),
                      mock.patch('gui.schema.frame.gui_cfg_merge', lambda *a: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ui = FakeUiClient(queries={'schema.state': facade_state})

    def window(self, geo):
        from gui.schema.frame import SystemSchemaFrame
        top = tk.Toplevel(self.root)
        top.geometry(geo + '+0+0')
        frame = SystemSchemaFrame(top, mock.MagicMock(), source=src.FacadeSource(self.ui))
        frame.pack(fill='both', expand=True)
        frame.tick()
        for _ in range(3):
            top.update()
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        return top, frame

    def test_security_box_from_the_facade(self):
        inp = src.FacadeSource(self.ui)()
        self.assertTrue({x['service'] for x in inp['security']} >= {'axip', 'telnet', 'tnc_emu'})
        self.assertEqual(inp['security_state'][1], 'busy')
        self.assertTrue(all(x['sentence'] for x in inp['security']))
        top, frame = self.window('1536x810')
        canvas = frame.canvas
        texts = ' '.join(canvas.itemcget(i, 'text') for i in canvas.find_all() if canvas.type(i) == 'text')
        self.assertIn(inp['security_state'][0].split()[0], texts)     # the centre node's sentence is drawn

    def test_fits_in_every_language(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in range(len(LANG_IND)):
                self.lang = lang
                for geo in ('1280x720', '1536x810'):
                    top, frame = self.window(geo)
                    for shown in (True, False):
                        frame.show_table(shown)
                        bad += [(lang, geo, shown, r) for r in guiCL_fit.fit_report(top)]
                    top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])


if __name__ == '__main__':
    unittest.main()
