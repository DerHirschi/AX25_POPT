import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 172 S4 (KOORDINATION>GUI-263/264, user): the settings window of a remote GUI showed this computer's config
(the config mirror reads POPT_CFG of the process). Until the mirror holds the core's copy: a red line says so and
Save / OK asks first - no lock (user). Locally, and once the mirror is remote, nothing changes. Tk-free stand-ins. """
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.settings import guiSettingsMain as sm


class TestShowsLocal(unittest.TestCase):
    def check(self, origin, mirror):
        client = mock.MagicMock() if origin is None else SimpleNamespace(origin=origin)
        with mock.patch('gui.guiMain.ui_access.client_of', return_value=client), \
                mock.patch.object(sm, 'mirror_of', return_value=mirror):
            return sm.shows_local_config(object())

    def test_cases(self):
        self.assertTrue(self.check('net', SimpleNamespace()))                 # remote GUI, local mirror
        self.assertFalse(self.check('net', SimpleNamespace(remote=True)))     # the mirror holds the core's copy
        self.assertFalse(self.check('local', SimpleNamespace()))              # local: as before
        self.assertFalse(self.check(None, SimpleNamespace()))                 # a MagicMock client of a test


class TestSaveAsks(unittest.TestCase):
    def win(self):
        win = sm.SettingsMain.__new__(sm.SettingsMain)
        win._lang, win.saved = 0, []
        win._save_cfg = lambda: win.saved.append(1) or None
        win._root_win = SimpleNamespace(sysMsg_to_monitor=lambda *_a: None)
        return win

    def test_remote_local_no_means_nothing_written(self):
        win = self.win()
        with mock.patch.object(sm, 'shows_local_config', return_value=True), \
                mock.patch.object(sm.messagebox, 'askyesno', return_value=False) as ask:
            self.assertFalse(win._save_btn())
        self.assertEqual(win.saved, [])
        self.assertEqual(ask.call_args.kwargs['message'], get_strTab('cfg_remote_local_ask', 0))

    def test_yes_saves_and_local_never_asks(self):
        win = self.win()
        with mock.patch.object(sm, 'shows_local_config', return_value=True), \
                mock.patch.object(sm.messagebox, 'askyesno', return_value=True):
            self.assertTrue(win._save_btn())
        self.assertEqual(win.saved, [1])
        with mock.patch.object(sm, 'shows_local_config', return_value=False), \
                mock.patch.object(sm.messagebox, 'askyesno') as ask:
            self.assertTrue(win._save_btn())
        ask.assert_not_called()

    def test_texts_in_every_language(self):
        for lang in range(11):
            for key in ('cfg_remote_local_note', 'cfg_remote_local_ask'):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))


if __name__ == '__main__':
    unittest.main()
