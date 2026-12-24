"""R50 (user live, KOORDINATION>GUI-159): Settings > radio/ports > beacons stayed EMPTY at the usual window size -
no 'new beacon', no 'delete' - until the window was resized. The page laid everything out with place(), so it asked
for 1x1 px; shown after another page in the page area of the same size, grid did not lay it out again and it stayed
1x1. Now the head row and the notebook are gridded. Checked in the real settings window (factory size 1200x660,
1280x720, 1536x810), opened from another page and as the start page, 0 and 3 beacons, 11 languages, +10 % fonts.
Also every other page of the window is shown with its real size (no place-only page). Calls MD<n>xxx only.
Needs a display (xvfb)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest.mock import patch

import gui.settings.port_settings.device_model  # noqa: F401  (patched below)
import test_gui_settings_nav as nav
from settings_fit_base import all_langs
from test_bbs_settings_bs3 import wider_fonts

SIZES = ((1200, 660), (1280, 720), (1536, 810))


class _Win(nav._Window):
    def open(self, size, lang=0, start=''):
        from cfg.popt_config import POPT_CFG
        lang_patch = patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang)
        lang_patch.start()
        self.addCleanup(lang_patch.stop)
        if start:
            POPT_CFG._config['gui_main_parm'] = dict(POPT_CFG._config['gui_main_parm'],
                                                     gui_parm_settings_page=start)
        return self.window(lang, size)

    def check_shown(self, win, name):
        """ [problems] of the shown page: mapped, as large as the page area """
        page = win._tabControl.page(name)
        area = win._tabControl._area
        bad = []
        if not page.winfo_ismapped():
            bad.append('not mapped')
        if (page.winfo_width(), page.winfo_height()) != (area.winfo_width(), area.winfo_height()):
            bad.append(('size', page.winfo_width(), page.winfo_height(), area.winfo_width(), area.winfo_height()))
        return bad

    def beacon_problems(self, win):
        win._tabControl.select('beacon_settings')
        for _ in range(3):
            win.update()
        bad = self.check_shown(win, 'beacon_settings')
        page = win._tabControl.page('beacon_settings')
        buttons = [w for w in page.winfo_children()[0].winfo_children()]          # the head row
        if len(buttons) != 2:
            bad.append(('head', len(buttons)))
        for btn in buttons:
            x = btn.winfo_rootx() - page.winfo_rootx()
            if not btn.winfo_ismapped() or x < 0 or x + btn.winfo_width() > page.winfo_width():
                bad.append(('button', str(btn.cget('text')), btn.winfo_ismapped(), x, btn.winfo_width()))
            if btn.winfo_reqwidth() > btn.winfo_width():
                bad.append(('cut', str(btn.cget('text')), btn.winfo_reqwidth(), btn.winfo_width()))
        if not page.tabControl.winfo_ismapped():
            bad.append('notebook not mapped')
        return bad


class TestBeaconPageShown(_Win):
    def test_after_another_page(self):
        """ the user's way: the window opens on another page, then 'beacons' """
        for size in SIZES:
            win = self.open(size)
            self.assertEqual(win._tabControl.select(), 'general_settings')
            self.assertEqual(self.beacon_problems(win), [], size)
            win.destroy()

    def test_as_start_page(self):
        win = self.open(SIZES[0], start='beacon_settings')
        self.assertEqual(self.beacon_problems(win), [])

    def test_no_beacon(self):
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['beacon_tasks'] = []
        win = self.open(SIZES[0])
        self.assertEqual(self.beacon_problems(win), [])
        self.assertEqual(win._tabControl.page('beacon_settings').tabControl.tabs(), ())

    def test_every_language_wider_fonts(self):
        from cfg.popt_config import POPT_CFG
        bad = []
        with wider_fonts(self.root):
            for beacons in (3, 0):
                if not beacons:
                    POPT_CFG._config['beacon_tasks'] = []
                for lang in all_langs():
                    for size in (SIZES[0], SIZES[1]):
                        win = self.open(size, lang)
                        bad += [(beacons, lang, size, p) for p in self.beacon_problems(win)]
                        win.destroy()
        self.assertEqual(bad, [], bad[:5])


class TestEveryPageShown(_Win):
    def test_every_page_has_its_size(self):
        """ point 4 of the order: no other page stays empty the same way (place() only, 1x1) """
        win = self.open(SIZES[0])
        bad = {}
        for name in win._tabControl.names():
            win._tabControl.select(name)
            for _ in range(3):
                win.update()
            problems = self.check_shown(win, name)
            page = win._tabControl.page(name)
            if page.winfo_reqwidth() <= 1 or page.winfo_reqheight() <= 1:
                problems.append(('asks for', page.winfo_reqwidth(), page.winfo_reqheight()))
            if problems:
                bad[name] = problems
        self.assertEqual(bad, {})


for _cls in (TestBeaconPageShown, TestEveryPageShown):
    for _name in [n for n in dir(nav._Window) if n.startswith('test')]:
        setattr(_cls, _name, None)

if __name__ == '__main__':
    unittest.main()
