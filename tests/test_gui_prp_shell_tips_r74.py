"""R74 H5 (GUI audit R72, GUI-2-246): tooltips in PRP > Console (gui/settings/prp_shell_section.py) for the call
list, root_ok, the transcript, the key paste formats and "Check sudo" - before none. The real section with the fake
proxy of tests/test_gui_prp_shell_section; the facts of the tips against prp/prp_shell_const.py; 11 languages.
Needs DISPLAY (xvfb). Calls MD<n>xxx."""
import tkinter as tk
import unittest

from cfg.string_tab import STR_TABLE
from gui.gui_classes.guiCL_tooltip import Tooltip
from prp import prp_shell_const as const
from gui.settings import prp_shell_section as ps
from tests.test_gui_prp_shell_section import FakeProxy, get

TIPS = {'prp_sh_calls_tip': 'calls_var', 'prp_sh_root_ok_tip': 'root_ok_var', 'prp_sh_transcript_tip': 'transcript_var',
        'prp_sh_paste_tip': 'paste_var', 'prp_sh_check_tip': None,
        'prp_sh_session_tip': 'btn:prp_sh_session_end'}       # B17: the end button of the running console


class TestTips(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def make(self, proxy):
        return ps.PRPShellSection(self.root, get, own_calls=['MD2XYZ'], proxy=proxy, ask=lambda t, text: True)

    def test_each_field_has_its_tip(self):
        sec = self.make(FakeProxy())
        self.assertEqual(sorted(sec._tips), sorted(TIPS))
        for key, var in TIPS.items():
            with self.subTest(key=key):
                tip = sec._tips[key]
                self.assertIsInstance(tip, Tooltip)
                self.assertEqual(tip._text, get(key))
                widget = tip._widget
                if var is None:
                    self.assertEqual(widget.cget('text'), get('prp_sh_check'))
                elif var.startswith('btn:'):
                    self.assertEqual(widget.cget('text'), get(var[4:]))
                else:
                    name = str(widget.cget('textvariable') if 'textvariable' in widget.keys() else '')
                    name = name or str(widget.cget('variable'))
                    self.assertEqual(name, str(getattr(sec, var)))

    def test_the_paste_formats_are_the_real_ones(self):
        text = get('prp_sh_paste_tip')
        self.assertIn(str(const.HEX_LEN), text)
        self.assertIn(str(const.B32_LEN), text)
        hex_key = 'ab' * 16
        self.assertEqual(len(const.parse_pasted(' ' + '-'.join(hex_key[i:i + 4] for i in range(0, 32, 4)))), 16)
        self.assertEqual(const.parse_calls('MD1ABC-2 MD3QQQ,MD4ZZZ')[0], ['MD1ABC-2', 'MD3QQQ', 'MD4ZZZ'])
        for wildcard in const.NO_CALL_WILDCARDS:
            self.assertIn(wildcard, get('prp_sh_calls_tip'))
            self.assertIsNone(const.parse_calls(wildcard)[0])


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        import re
        for key in TIPS:
            with self.subTest(key=key):
                texts = STR_TABLE[key]
                self.assertEqual(len(texts), 11)
                self.assertEqual(len(set(texts)), 11)
                self.assertTrue(all(t.strip() == t and t for t in texts))
                self.assertEqual(len({tuple(re.findall(r'\d+', t)) for t in texts}), 1)



if __name__ == '__main__':
    unittest.main()
