"""PRIO 4 SY6: the BBS box of the system schema shows the forward throughput (B/s up and down) from bbs.fwd_state
rx_bytes / tx_bytes (sums of all forward links since the start, DEV-BBS f2cf73441), as the port boxes: a rate only
from two views, '–' before, none after a counter restart; an older core without the fields: no line at all. The box
fits (demo station, 11 languages, +10 % fonts, both window sizes). Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock

from gui.schema import model as m
from gui.schema.model import NBSP
from tests.display_ok import display_ok

BASE = {'active': 1, 'queued': 2, 'held': 0, 'last_error': None}


def view(ts, bbs, prev=None):
    return m.build_view({'ts': ts, 'bbs': bbs, 'ports': []}, prev)


class TestModel(unittest.TestCase):
    def test_rate_from_two_views(self):
        first = view(10.0, dict(BASE, rx_bytes=1000, tx_bytes=5000))
        self.assertEqual(first.nodes['bbs'].lines[1:], ['▲ –', '▼ –'])
        second = view(12.0, dict(BASE, rx_bytes=1400, tx_bytes=9000), first)
        self.assertEqual(second.nodes['bbs'].lines[1:], [f'▲ 2.0{NBSP}kB/s', f'▼ 200{NBSP}B/s'])
        self.assertEqual(second.rates['bbs'], (200.0, 2000.0))

    def test_counter_restart_no_rate(self):
        first = view(10.0, dict(BASE, rx_bytes=1000, tx_bytes=5000))
        again = view(12.0, dict(BASE, rx_bytes=10, tx_bytes=20), first)          # the core restarted
        self.assertEqual(again.nodes['bbs'].lines[1:], ['▲ –', '▼ –'])

    def test_older_core_no_line(self):
        first = view(10.0, dict(BASE))
        second = view(12.0, dict(BASE), first)
        self.assertEqual(second.nodes['bbs'].lines, ['sy_fwd_active 1  sy_queue 2'])
        self.assertNotIn('bbs', second.rates)
        bad = view(14.0, dict(BASE, rx_bytes='12', tx_bytes=None), second)        # not numbers: nothing guessed
        self.assertEqual(len(bad.nodes['bbs'].lines), 1)

    def test_error_line_stays_last(self):
        got = view(10.0, dict(BASE, rx_bytes=1, tx_bytes=1, last_error='MD2BBS: refused'))
        self.assertEqual(got.nodes['bbs'].lines[-1], 'MD2BBS: refused')
        self.assertEqual(got.nodes['bbs'].state, m.WARN)

    def test_demo_has_a_rate(self):
        from gui.schema.demo import demo_inputs
        a = m.build_view(demo_inputs(1000.0, 3))
        b = m.build_view(demo_inputs(1002.0, 4), a)
        self.assertIsNotNone(b.rates.get('bbs'))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFits(unittest.TestCase):
    def test_bbs_box_not_cut(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from fake_ui_client import FakeUiClient
        from gui.gui_classes import guiCL_fit
        from gui.schema import sources as src
        from gui.schema.demo import demo_inputs
        from gui.schema.frame import SystemSchemaFrame
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        lang = [0]
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: lang[0]),
                      mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', lambda key: None),
                      mock.patch('gui.schema.frame.gui_cfg_merge', lambda *a: None)):
            patch.start()
            self.addCleanup(patch.stop)
        ui = FakeUiClient(queries={'schema.state': lambda: demo_inputs(1000.0, 3)})
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            guiCL_fit.scale_fonts(root, 1.1)
            for lang[0] in range(len(LANG_IND)):
                for geo in ('1280x720', '1536x810'):
                    top = tk.Toplevel(root)
                    top.geometry(geo + '+0+0')
                    frame = SystemSchemaFrame(top, mock.MagicMock(), source=src.FacadeSource(ui))
                    frame.pack(fill='both', expand=True)
                    frame.tick()
                    for _ in range(3):
                        top.update()
                    canvas = frame.canvas
                    shown = canvas.itemcget(canvas._texts['bbs'], 'text')
                    # the two new lines whole; the first line is cut in NL at 1280 on the base already (R48:
                    # with the tooltip) - not made worse here
                    lines = shown.split('\n')
                    if not any(line.startswith('▲ ') for line in lines) or \
                            any('…' in line for line in lines if line[:1] in '▲▼'):
                        bad.append((lang[0], geo, shown))
                    bad += [(lang[0], geo, r) for r in guiCL_fit.fit_report(top)]
                    top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])


if __name__ == '__main__':
    unittest.main()
