"""
R67, GUI-2 reading of N131 (GUI-2>KOORDINATION-184): the setup center follows a module change on refresh (its tiles
are built again, a tile of a hidden module gives the module hint), and an assistant that finds no core logs a
throttled warning and the center says 'core not connected'.
"""
import logging
import unittest
from unittest import mock

from gui import gui_modules as gm

TERM = gm.make_cfg(gm.PROFILES['term'])
ALL = gm.make_cfg(gm.PROFILES['all'])


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class TestTilesFollowModules(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.cfg = ALL
        self.missing = False
        from gui.wizard.center_app import SetupCenter
        self.resets = []
        self.win = SetupCenter(self.root, lang=0, check=lambda: [], opener=lambda name: None,
                               modules=lambda: self.cfg, core_missing=lambda: self.missing,
                               core_reset=lambda: self.resets.append(1))
        self.addCleanup(self.win.close)

    def test_refresh_rebuilds_after_a_change(self):
        self.assertIn('aprs', self.win.tiles)
        self.cfg = TERM
        self.win.refresh()
        self.assertEqual(sorted(self.win.tiles), ['beacon', 'port'])
        self.cfg = ALL
        self.win.refresh()
        self.assertIn('aprs', self.win.tiles)

    def test_refresh_without_change_keeps_the_tiles(self):
        tile = self.win.tiles['port']
        self.win.refresh()
        self.assertIs(self.win.tiles['port'], tile)          # counter-check: no rebuild

    def test_no_core_line(self):
        self.assertEqual(self.win.no_core.cget('text'), '')
        self.missing = True
        self.win.open('port')
        self.assertIn('Kern nicht verbunden', self.win.no_core.cget('text'))
        self.missing = False
        self.win.open('port')
        self.assertEqual(self.win.no_core.cget('text'), '')
        self.assertEqual(len(self.resets), 2)                   # reset before every opener call (GUI-2 NIT 1)

    def test_heading_fonts_grow_with_the_default_font(self):
        """ GUI-2 NIT 2: no fixed heading sizes, the +10 % fit test measures them too """
        import tkinter.font as tkfont
        from gui.wizard.fonts import heading
        base = tkfont.Font(root=self.root, name='TkDefaultFont', exists=True)
        old = int(base.cget('size'))
        self.addCleanup(base.configure, size=old)
        small = heading(self.win.win, 14)
        base.configure(size=(abs(old) or 10) * 2 * (1 if old >= 0 else -1))
        big = heading(self.win.win, 14)
        self.assertGreater(abs(int(big.cget('size'))), abs(int(small.cget('size'))))
        self.assertIs(heading(self.win.win, 14), big)            # one font per size and window


class TestHiddenTileHint(unittest.TestCase):
    def test_hidden_tile_gives_the_hint(self):
        from gui.wizard import center_app
        gui = mock.Mock()
        with mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=TERM), \
                mock.patch('gui.guiMain.module_hint.ModuleHint') as hint, \
                mock.patch('gui.wizard.aprs_app.open_aprs_wizard') as aprs:
            self.assertIsNone(center_app._open_assistant(gui, 'aprs'))
        aprs.assert_not_called()
        self.assertEqual(hint.call_args[0][1], 'aprs')

    def test_shown_tile_opens(self):
        from gui.wizard import center_app
        with mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=ALL), \
                mock.patch('gui.guiMain.module_hint.ModuleHint') as hint, \
                mock.patch('gui.wizard.aprs_app.open_aprs_wizard', return_value='w'):
            self.assertEqual(center_app._open_assistant(mock.Mock(), 'aprs'), 'w')
        hint.assert_not_called()


class TestNoCore(unittest.TestCase):
    def test_reset(self):
        from gui.wizard import core_link
        core_link._STATE['no_core'] = True
        core_link.reset_core_state()
        self.assertFalse(core_link.core_missing())

    def test_warning_throttled_and_state(self):
        from cfg import log_helpers
        from gui.wizard import core_link
        with self.assertLogs(core_link.logger, logging.WARNING) as logs, \
                mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()), \
                mock.patch.object(core_link, 'ask', return_value=None):
            self.assertIsNone(core_link.build_args(object(), 'port'))
            self.assertIsNone(core_link.build_args(object(), 'aprs'))
        self.assertTrue(core_link.core_missing())
        self.assertEqual([r.levelno for r in logs.records], [logging.WARNING])     # once, not per assistant
        with mock.patch.object(core_link, 'ask', return_value={'cfg': {}}):
            self.assertEqual(core_link.build_args(object(), 'port'), {'cfg': {}})
        self.assertFalse(core_link.core_missing())


if __name__ == '__main__':
    unittest.main()
