"""R50 (user, KOORDINATION>GUI-155), window "Overall system":
1) the connection table (with its hint and buttons) can be hidden - header switch or F11 - so the schema gets the
   full width; the state is kept over restarts (gui_main_parm 'gui_schema_table').
2) the ROUTER box is as high as its text and sits at the top of its row: the HOST-ROUTER line is long and easy to
   see (live 1536x810: a stub of ~12-25 px). No line through a foreign box (test_gui_schema_no_box_crossing).
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.schema import model as m
from gui.schema.canvas import SchemaCanvas, edge_routes
from test_gui_schema_no_box_crossing import cases, crossings
from tests.display_ok import display_ok

# canvas of the schema in a 1280x720 / 1536x810 window, with the table (about 265 px) and without it
CANVAS_SIZES = ((1010, 640), (1275, 640), (1265, 730), (1530, 730))
MIN_HOST_ROUTER = 30            # px of visible line between the boxes
MIN_CROWDED = 20                # nine rows of ports (case many_ip): the rows are low, before 12 px


def host_router_length(view, width, height) -> float:
    boxes = SchemaCanvas._layout(None, view, width, height)
    return boxes['host'][1] - (boxes['router'][1] + boxes['router'][3])


class TestRouterLine(unittest.TestCase):
    def test_host_router_line_is_long(self):
        short = []
        for name, inp in cases().items():
            view = m.build_view(inp, None, lambda k: k)
            if 'router' not in view.nodes:
                continue
            for width, height in CANVAS_SIZES:
                length = host_router_length(view, width, height)
                crowded = ('many_ip', 'mail_many_ip', 'aprs_srv_many_ip', 'rgui_on', 'all_services',
                           'all_services_few_ports')       # nine rows (PRIO 133: the same nine)
                if length < (MIN_CROWDED if name in crowded else MIN_HOST_ROUTER):
                    short.append((name, width, height, round(length)))
        self.assertEqual(short, [])

    def test_router_keeps_its_place_and_lines(self):
        view = m.build_view(cases()['digi_axip'], None, lambda k: k)
        for width, height in CANVAS_SIZES:
            boxes = SchemaCanvas._layout(None, view, width, height)
            rx, ry, rw, rh = boxes['router']
            self.assertEqual((rx, rw), (boxes['host'][0], boxes['host'][2]))      # same column, same width
            self.assertLess(ry, boxes['security'][1])                              # lifted out of its row
            self.assertGreater(ry, boxes['digi'][1] + 10)                          # but not to the digi row top
            self.assertGreaterEqual(rh, 15 * (len(view.nodes['router'].lines) + 1))  # every text line fits
            self.assertEqual(crossings(view, width, height), [])
            line = [pts for e, pts, *_r in edge_routes(view, boxes) if {e.a, e.b} == {'host', 'router'}]
            self.assertEqual(len(line), 1)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTableSwitch(unittest.TestCase):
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
        self.saved = {}
        self.stored = None
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang),
                      mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key',
                                        lambda key: self.stored if key == 'gui_schema_table' else None),
                      mock.patch('gui.schema.frame.gui_cfg_merge',
                                 lambda owner, area, data: self.saved.update(data) if area == 'gui_main_parm' else None)):
            patch.start()
            self.addCleanup(patch.stop)

    def window(self, geo='1536x810'):
        from gui.schema.frame import SystemSchemaFrame
        top = tk.Toplevel(self.root)
        top.geometry(geo + '+0+0')
        inp = cases()['digi_axip']
        frame = SystemSchemaFrame(top, mock.MagicMock(), source=lambda *a, **k: dict(inp))
        frame.pack(fill='both', expand=True)
        frame.tick()
        for _ in range(3):
            top.update()
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        return top, frame

    def test_switch_hides_the_table_and_the_schema_grows(self):
        top, frame = self.window()
        self.assertTrue(frame.table_shown())
        width = frame.canvas.winfo_width()
        self.assertTrue(frame.canvas.find_withtag('tbl_toggle'), 'switch in the header')
        frame.toggle_table()
        top.update()
        self.assertFalse(frame.table_shown())
        self.assertGreater(frame.canvas.winfo_width(), width + 200)
        self.assertEqual(self.saved, {'gui_schema_table': False})
        self.assertEqual(frame.canvas.itemcget(frame.canvas.find_withtag('tbl_toggle')[0], 'text'), '⇤')
        top.event_generate('<F11>')                 # the key shows it again
        top.update()
        self.assertTrue(frame.table_shown())
        self.assertEqual(self.saved, {'gui_schema_table': True})
        self.assertEqual(frame.canvas.full_text('tbl_toggle'), frame._tr('sy_tip_table'))

    def test_state_kept_over_a_restart(self):
        self.stored = False
        top, frame = self.window()
        self.assertFalse(frame.table_shown())
        self.assertEqual(self.saved, {}, 'reading the state does not write it')

    def test_compact_frame_has_no_switch(self):
        from gui.schema.frame import SystemSchemaFrame
        frame = SystemSchemaFrame(self.root, mock.MagicMock(), source=lambda *a, **k: dict(cases()['demo']),
                                  compact=True)
        self.addCleanup(frame.destroy)
        self.assertIsNone(frame.canvas._on_toggle)

    def test_fits_with_and_without_the_table(self):
        """ 1280x720 and 1536x810, 11 languages, +10 % fonts """
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in range(len(LANG_IND)):
                self.lang = lang
                top, frame = self.window('1280x720')
                for shown in (True, False):
                    frame.show_table(shown)
                    bad += [(lang, shown, r) for r in guiCL_fit.fit_report(top)]
                top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])


if __name__ == '__main__':
    unittest.main()
