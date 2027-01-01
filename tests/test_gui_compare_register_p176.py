"""
PRIO 176 register (KOORDINATION>TESTWACHE-129/130, no Tk, < 1 s): the comparison local <-> remote GUI covers every
window and settings page of the GUI register gui/gui_modules.OWNER - a new window, settings window, page or menu id
without its place in tests/gui_compare/windows.py fails here (add it in the same commit). NOT_YET only shrinks.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from gui import gui_modules  # noqa: E402
from gui_compare import windows as gw  # noqa: E402


class TestRegister(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = set(gw.all_keys(ROOT))

    def test_every_window_settings_window_and_page(self):
        missing = [f'window:{k}' for k in gui_modules.OWNER['window'] if f'window:{k}' not in self.keys]
        missing += [f'sett:{k}' for k in gui_modules.OWNER['settings'] if k != 'all_sett' and f'sett:{k}' not in
                    self.keys]
        missing += [f'settings:{k}' for k in gui_modules.OWNER['page'] if f'settings:{k}' not in self.keys]
        self.assertEqual([], missing, 'not in the comparison (tests/gui_compare/windows.py)')

    def test_every_menu_id_has_its_place(self):
        menu = set(gui_modules.OWNER['menu'])
        placed = set(gw.MENU_KEY) | gw.MENU_ACTION | set(gw.NOT_YET)
        self.assertEqual([], sorted(menu - placed), 'menu id without place: MENU_KEY, MENU_ACTION or NOT_YET')
        self.assertEqual([], sorted(placed - menu), 'no such menu id any more: take it out')
        self.assertEqual([], sorted(set(gw.MENU_KEY) & (gw.MENU_ACTION | set(gw.NOT_YET))), 'placed twice')

    def test_menu_keys_are_compared(self):
        self.assertEqual([], sorted(v for v in gw.MENU_KEY.values() if v not in self.keys))

    def test_every_side_page_and_main_part(self):
        """ TESTWACHE-202 (31.12.): every page of side_pages.PAGES in both side frames, the main window parts -
            compared by test_gui_compare_main_p176 (its blocks hold every key once) """
        from gui.guiMain.frames.side_pages import PAGES
        from gui_compare import mainwin
        main = mainwin.keys()
        missing = [f'side:{n}.{p}' for n in mainwin.SIDES for p in PAGES if f'side:{n}.{p}' not in main]
        self.assertEqual([], missing, 'side page without its key (tests/gui_compare/mainwin.py)')
        for key in main:
            gw.opener(key)
        import test_gui_compare_main_p176 as tm
        blocks = [k for name in dir(tm) if name.startswith('TestMainAdmin') for k in getattr(tm, name).KEYS]
        self.assertEqual(sorted(main), sorted(blocks), 'main keys not in the blocks of test_gui_compare_main_p176')

    def test_live_cases(self):
        """ TESTWACHE-204 (31.12.): the live update cases of test_gui_compare_live_p176 - every held key opens and has
            its deadline, every trigger exists, every case is in a block of every role it names """
        import test_gui_compare_live_p176 as tl
        from gui_compare import live
        for name, (keys, steps, roles) in tl.CASES.items():
            for key in keys:
                gw.opener(key)
                self.assertIn(key, tl.LIVE_DEADLINE, f'{name}: {key} without its deadline')
            for trigger, side in steps:
                if side == 'peer':          # TESTWACHE-205: a step of the peer station, run by the test
                    self.assertIn(trigger, tl.PEER_STEPS, f'{name}: no peer step {trigger}')
                    continue
                self.assertIn(trigger, live.LIVE, f'{name}: no trigger {trigger}')
                self.assertIn(side, ('local', 'remote'))
            if name == 'gpio':
                continue
            for role in roles:
                classes = [getattr(tl, n) for n in dir(tl) if n.startswith(f'TestLive{role.capitalize()}')]
                self.assertTrue(any(name in getattr(c, 'CASES', ()) for c in classes), f'{name}: no {role} block')

    def test_every_key_opens(self):
        for key in self.keys:
            gw.opener(key)


if __name__ == '__main__':
    unittest.main()
