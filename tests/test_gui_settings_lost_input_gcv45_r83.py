import cli  # noqa: F401  (import order: avoids circular imports)
"""GCV-45 (Testwache 471, class B): the remote operator changed a field on a page built without the core's values
(GCV-12: OK leaves such a page out) and pressed Save - the refusal stood only as a monitor line, then 'Praise: You did
well!!' came and _save_btn said True: the user believed it was saved. Now a page left out that holds input gives a
dialog in the window (11 languages), no praise, and _save_btn is False (OK does not close the window). A page left
out without input loses nothing: as before. Counter-check: a save of read pages praises as before. Tk-free."""
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.settings import guiSettingsMain as sm
from test_gui_settings_unread_page_gcv12 import _Mirror, _Page, _win


class TestLostInput(unittest.TestCase):
    def setUp(self):
        self.mirror = _Mirror({'onewire'})
        self.pages = {'general_settings': _Page(), 'beacon_settings': _Page()}
        self.win = _win(self.mirror, self.pages)
        self.addCleanup(self.win._patch.stop)
        self.win._save_cfg = lambda: sm.SettingsMain._save_tabs(self.win)[0]
        for name, p in (('is_lost', False),):
            patcher = mock.patch(f'gui.remote_connect.remote_link.{name}', return_value=p)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(sm, 'shows_local_config', return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.win._built_unread = {'general_settings': ['onewire']}

    def save(self):
        with mock.patch.object(sm.messagebox, 'showwarning') as warn:
            ok = sm.SettingsMain._save_btn(self.win)
        return ok, warn

    def test_input_on_a_left_out_page_dialog_no_praise(self):
        self.pages['general_settings'].changed = True
        ok, warn = self.save()
        self.assertFalse(ok)
        self.assertEqual(warn.call_count, 1)
        text = warn.call_args[0][1]
        self.assertIn(get_strTab('general_settings', 0).strip(), text)
        self.assertEqual(text, get_strTab('cfg_page_unread_lost', 0).format(
            pages=get_strTab('general_settings', 0).strip()))
        self.assertEqual(len(self.win.lines), 1)                # the monitor line of GCV-12, no praise after it
        self.assertEqual(self.pages['general_settings'].saved, 0)
        self.assertEqual(self.pages['beacon_settings'].saved, 1)

    def test_left_out_page_without_input_as_before(self):
        ok, warn = self.save()
        self.assertTrue(ok)
        self.assertEqual(warn.call_count, 0)
        self.assertEqual(len(self.win.lines), 2)                # GCV-12 line + praise

    def test_read_pages_praise_as_before(self):
        self.win._built_unread = {}
        ok, warn = self.save()
        self.assertTrue(ok)
        self.assertEqual((warn.call_count, len(self.win.lines)), (0, 1))

    def test_ok_keeps_the_window_open(self):
        self.pages['general_settings'].changed = True
        self.win.destroy_win = mock.Mock()
        with mock.patch.object(sm.messagebox, 'showwarning'):
            sm.SettingsMain._ok_btn(self.win)
        self.win.destroy_win.assert_not_called()

    def test_text_eleven_languages(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        row = STR_TABLE_GUI_R83['cfg_page_unread_lost']
        self.assertEqual(len(set(row)), 11)
        self.assertTrue(all('{pages}' in t for t in row))


if __name__ == '__main__':
    unittest.main()
