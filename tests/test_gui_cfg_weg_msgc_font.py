"""Gap audit r53 (KOORDINATION>GUI-2-66 point 7): gui_main_parm.guiMsgC_parm_text_size in the new message center.
A- / A+ beside 'mark read after' change the font of the mail text, inside the schema's limits
(cfg/schema/gui.MSGC_TEXT_SIZE_RANGE), stored at once in the GUI config area (gui_cfg_set, never the core);
a new window reads it back (text_size_cfg). Fit: tests/test_gui_msgcenter_window (11 languages, themes)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cfg import cfg_schema
from cfg.constant import DEF_TEXTSIZE
from cfg.popt_config import POPT_CFG
from cfg.schema.gui import MSGC_TEXT_SIZE_RANGE
from fnc.str_fnc import get_strTab
from gui.msgcenter import center_win as cw
from test_gui_msgcenter_window import _Base

LOW, HIGH = MSGC_TEXT_SIZE_RANGE


class ModelTest(unittest.TestCase):
    def test_schema(self):
        entry = cfg_schema.find('gui_main_parm.guiMsgC_parm_text_size')
        self.assertEqual((entry['type'], entry['range']), ('int', MSGC_TEXT_SIZE_RANGE))
        self.assertTrue(LOW <= DEF_TEXTSIZE <= HIGH)

    def test_clamp(self):
        self.assertEqual([cw.clamp_text_size(v) for v in (LOW - 1, LOW, 14, HIGH, HIGH + 1, 'x', None)],
                         [LOW, LOW, 14, HIGH, HIGH, DEF_TEXTSIZE, DEF_TEXTSIZE])

    def test_texts(self):
        for key in ('mc_tip_font_smaller', 'mc_tip_font_bigger'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertEqual(len(set(texts)), 11, key)
            self.assertTrue(all(t.count('{}') == 3 for t in texts), key)


class WindowTest(_Base):
    def setUp(self):
        super().setUp()
        self.stored = dict(POPT_CFG.load_guiPARM_main())
        self.stored.pop(cw.TEXT_SIZE_KEY, None)
        self.writes = []

        def gui_set(_owner, area, value):
            self.writes.append((area, dict(value)))
            self.stored = dict(value)
        for patch in (mock.patch.object(POPT_CFG, 'load_guiPARM_main', lambda: dict(self.stored)),
                      mock.patch('gui.guiMain.ui_access.gui_cfg_set', gui_set)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_round_trip(self):
        self.stored[cw.TEXT_SIZE_KEY] = 12
        win = self.open()
        self.assertEqual((win.text_size, win._text_font.cget('size')), (12, 12))
        self.assertEqual(str(win._preview.cget('font')), str(win._text_font))
        win._font_btns[1].invoke()
        win._font_btns[1].invoke()
        win._font_btns[-1].invoke()
        self.assertEqual((win.text_size, win._text_font.cget('size')), (13, 13))
        self.assertEqual([v[cw.TEXT_SIZE_KEY] for _a, v in self.writes], [13, 14, 13])
        self.assertTrue(all(a == 'gui_main_parm' for a, _v in self.writes))
        win.destroy_win()
        again = self.open()                                                   # a new window reads it back
        self.assertEqual(again.text_size, 13)

    def test_limits(self):
        self.stored[cw.TEXT_SIZE_KEY] = HIGH + 5                              # hand edit: clamped
        win = self.open()
        self.assertEqual(win.text_size, HIGH)
        self.assertEqual(str(win._font_btns[1].cget('state')), 'disabled')
        win._font_btns[1].invoke()
        self.assertEqual(self.writes, [])                                     # nothing to change
        win.text_size = LOW + 1
        win._update_font_btns()
        win.change_text_size(-1)
        self.assertEqual(win.text_size, LOW)
        self.assertEqual(str(win._font_btns[-1].cget('state')), 'disabled')
        win.change_text_size(-1)
        self.assertEqual([v[cw.TEXT_SIZE_KEY] for _a, v in self.writes], [LOW])

    def test_without_a_stored_value(self):
        win = self.open()
        self.assertEqual(win.text_size, 10)                                   # the main window's size
        self.assertEqual(self.writes, [])


if __name__ == '__main__':
    unittest.main()
