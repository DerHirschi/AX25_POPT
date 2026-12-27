"""R74 H6 (GUI audit R72, GUI-2-246): the switch share_private_enabled of Settings > File transfer has a tooltip -
"private is not confidential" - as the schema's help says (cfg/schema/ft.py). The real page (as
tests/test_ft_settings_tab), its tooltip on the switch, the text in 11 languages."""
import tkinter as tk
import unittest
from unittest import mock

from cfg.ft_cfg import getNew_ft_cfg


class TestPrivateTip(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)

    def page(self, lang=0):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiFTSettings import FTSettings
        with mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: dict(getNew_ft_cfg())), \
                mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: {'ft_log': False, 'level': 'INFO'}), \
                mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
            return FTSettings(self.tk)

    def test_the_switch_has_the_tooltip(self):
        from fnc.str_fnc import get_strTab
        for lang in (0, 1, 3):
            tab = self.page(lang)
            tip = tab._tips['share_private_enabled']
            self.assertEqual(tip._text, get_strTab('ft_tip_share_private_enabled', lang))
            self.assertIn('data/ft_share_private/<CALL>/', tip._text)
            label = get_strTab('ft_f_share_private_enabled', lang)
            boxes = [w for w in _all(tab) if isinstance(w, tk.ttk.Checkbutton) and w.cget('text') == label]
            self.assertEqual(len(boxes), 1)
            self.assertIs(tip._widget, boxes[0])
            tab.destroy()

    def test_as_the_schema_and_in_all_languages(self):
        from cfg.schema import ft as schema
        from fnc.str_fnc import get_strTab
        entry = next(e for e in schema.ENTRIES if e['path'] == 'ft_cfg.share_private_enabled')
        texts = [get_strTab('ft_tip_share_private_enabled', lang) for lang in range(11)]
        self.assertIn('Privat heißt nicht vertraulich', texts[0])
        self.assertIn('Private is not confidential', texts[1])
        self.assertIn('Privat heißt nicht vertraulich', entry['help'][0])
        self.assertIn('Private is not confidential', entry['help'][1])
        self.assertEqual(len(set(texts)), 11)                     # each language its own
        for text in texts:
            self.assertIn('data/ft_share_private/<CALL>/', text)
            self.assertIn('PRIVAT/', text)


def _all(widget):
    out = []
    for child in widget.winfo_children():
        out.append(child)
        out += _all(child)
    return out


if __name__ == '__main__':
    unittest.main()
