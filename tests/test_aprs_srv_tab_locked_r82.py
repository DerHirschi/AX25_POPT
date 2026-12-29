"""
User 29.12. (PRIO 199, R82): the APRS server alone makes no sense before the APRS-IS uplink - the page
'APRS server' of the APRS settings stays listed but locked: grey, not selectable, never saved (the server
config stays as it is, off from the factory), with a short tip in 11 languages. Same window local and remote
(it talks only over the facade). Fakes only, calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest

import test_aprs_s2_settings as s2      # module, not class: its tests stay there
from cfg.aprs_srv_cfg import getNew_APRS_srv_cfg
from fnc.str_fnc import get_strTab


class Locked(unittest.TestCase):
    setUp = s2.TestSettingsWindow.setUp
    window = s2.TestSettingsWindow.window

    def nav_and_page(self):
        win = self.window()
        return win, win._tabControl, win._tab_list['aprs_srv_settings']

    def test_listed_but_locked(self):
        win, nav, page = self.nav_and_page()
        self.assertIn(str(page), nav.tabs())
        self.assertEqual(nav.tab(page, 'state'), 'disabled')
        shown = nav.select()
        nav.select(page)
        self.assertEqual(nav.select(), shown)
        nav.nav.selection_set(str(page))                    # a click on the row
        win.update()
        self.assertEqual(nav.select(), shown)
        self.assertEqual(tuple(nav.nav.selection()), (shown,))
        self.assertIn('locked', nav.nav.item(str(page), 'tags'))
        self.assertFalse(win.show_tab('aprs_srv_settings'))
        self.assertEqual(nav.select(), shown)
        others = [t for t in nav.tabs() if t != str(page)]
        self.assertTrue(all(nav.tab(t, 'state') == 'normal' for t in others))

    def test_save_leaves_the_server_alone(self):
        win, _nav, page = self.nav_and_page()
        page.on_var.set(True)                               # even a change on the locked page goes nowhere
        before = dict(self.store['aprs_srv'])
        win._save_btn()
        args = [c for c in self.client.calls if c[0] == 'aprs.settings_save'][0][1]
        self.assertNotIn('aprs_srv', args.get('areas') or {})
        self.assertEqual(self.store['aprs_srv'], before)
        self.assertFalse(self.store['aprs_srv']['on'])

    def test_factory_server_is_off(self):
        self.assertFalse(getNew_APRS_srv_cfg()['on'])

    def test_tip_in_every_language(self):
        texts = [get_strTab('aprs_srv_locked_tip', lang) for lang in range(11)]
        self.assertTrue(all(t and 'aprs_srv_locked_tip' not in t for t in texts))
        self.assertEqual(len(set(texts)), 11)


if __name__ == '__main__':
    unittest.main()
