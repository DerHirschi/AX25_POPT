"""F-texts Shift+F1 ... Shift+F12 on Linux, Windows and macOS (Plattform-Audit R42 P10; KOORDINATION>GUI-2-9).

Before, a keycode table per platform decided which F key was pressed: Windows knew F1-F10 only (F11/F12 dead),
macOS took the Windows table (every F-text dead). Now event.keysym decides, the same on every platform; the
keycode tables are only the fallback for an event without keysym."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import F_KEY_TAB_LINUX, F_KEY_TAB_WIN
from gui.gui_classes.f_keys import f_key_number, ftext_binds

# keycodes Tk reports for F1..F12 (X11; Windows virtual keys; macOS: char code << 24 | virtual key)
KEYCODES = {
    'linux': [67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 95, 96],
    'win':   list(range(112, 124)),
    'mac':   [0x7a00007a, 0x78000078, 0x63000063, 0x76000076, 0x60000060, 0x61000061,
              0x62000062, 0x64000064, 0x65000065, 0x6d00006d, 0x67000067, 0x6f00006f],
}


def _event(keysym, keycode):
    return SimpleNamespace(keysym=keysym, keycode=keycode)


def _old_lookup(event, linux):
    """ the lookup before P10 (keycode table per platform; macOS used the Windows table) """
    try:
        return int((F_KEY_TAB_LINUX if linux else F_KEY_TAB_WIN)[event.keycode])
    except (ValueError, KeyError):
        return None


class TestFKeyNumber(unittest.TestCase):

    def test_every_f_key_on_every_platform(self):
        for platform, codes in KEYCODES.items():
            for number, code in enumerate(codes, start=1):
                event = _event(f'F{number}', code)
                self.assertEqual(f_key_number(event, linux=platform == 'linux'), number, (platform, number))

    def test_counter_check_the_old_tables_lost_keys(self):
        """ Gegenprobe: with the old lookup F11/F12 were dead on Windows and every F key on macOS """
        win = [_old_lookup(_event(f'F{n}', c), linux=False) for n, c in enumerate(KEYCODES['win'], 1)]
        self.assertEqual(win[10:], [None, None])
        mac = [_old_lookup(_event(f'F{n}', c), linux=False) for n, c in enumerate(KEYCODES['mac'], 1)]
        self.assertEqual(mac, [None] * 12)
        linux = [_old_lookup(_event(f'F{n}', c), linux=True) for n, c in enumerate(KEYCODES['linux'], 1)]
        self.assertEqual(linux, list(range(1, 13)))

    def test_other_keys_are_no_f_keys(self):
        # Windows: 'c' has keycode 67, which is F1 on X11 - the keysym decides, never the keycode
        for keysym, code in (('c', 67), ('Return', 13), ('F13', 124), ('F0', 0), ('Fx', 112), ('', 'x')):
            self.assertIsNone(f_key_number(_event(keysym, code), linux=True), keysym)

    def test_keycode_only_as_fallback_without_keysym(self):
        self.assertEqual(f_key_number(SimpleNamespace(keycode=96), linux=True), 12)
        self.assertEqual(f_key_number(_event('??', 121), linux=False), 10)
        self.assertIsNone(f_key_number(None))

    def test_binds_f1_to_f12_on_every_platform(self):
        self.assertEqual(ftext_binds(), [f'<Shift-F{n}>' for n in range(1, 13)])


class TestInsertFText(unittest.TestCase):
    """ the main window and the BBS editor insert the F-text of the key on Windows and macOS (is_linux False) """

    def _run(self, module, fnc, keysym, keycode):
        asked = []

        def get_f_text(f_id):
            asked.append(f_id)
            return b'', 'UTF-8'         # empty: nothing is inserted, only the lookup is checked
        from gui.guiMain import ui_access
        # R63: both windows read over the config mirror; a mock owner has none, so they share the local one -
        # a fresh one per run, else the second window gets the first one's cached F-text and asks nothing
        with mock.patch(f'{module}.is_linux', return_value=False), \
                mock.patch.object(ui_access, '_LOCAL_MIRROR', []), \
                mock.patch(f'{module}.POPT_CFG.get_f_text_fm_id', side_effect=get_f_text):
            fnc(mock.MagicMock(), _event(keysym, keycode))
        return asked

    def test_main_window_and_bbs_editor(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        for module, fnc in (('gui.guiMain.guiMain_Utilities', GuiUtilities._insert_ftext),
                            ('gui.bbs_gui.guiBBS_newMSG', BBS_newMSG._insert_ftext)):
            self.assertEqual(self._run(module, fnc, 'F12', KEYCODES['win'][11]), [12], module)
            self.assertEqual(self._run(module, fnc, 'F3', KEYCODES['mac'][2]), [3], module)
            self.assertEqual(self._run(module, fnc, 'c', 67), [], module)


class TestNumpadEnter(unittest.TestCase):
    """ Numpad Enter sends the input line by its keysym KP_Enter (P10 side finding, KOORDINATION>GUI-2): keycode
    104 is KP_Enter only on X11; on Windows it is Numpad 8, which sent the line instead of typing an 8 """

    def _sends(self, keysym, keycode):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        me = mock.MagicMock()
        GuiUtilities._any_key(me, _event(keysym, keycode))
        return me._root_cl.snd_text.called

    def test_numpad_enter_on_every_platform(self):
        self.assertTrue(self._sends('KP_Enter', 104))           # X11
        self.assertTrue(self._sends('KP_Enter', 0x4c00004c))    # macOS (keycode as Tk/aqua reports it)

    def test_numpad_8_on_windows_sends_nothing(self):
        """ Gegenprobe: the old check (keycode == 104) sent the line on Windows' Numpad 8 """
        self.assertTrue(_event('KP_8', 104).keycode == 104)    # what the old code looked at
        self.assertFalse(self._sends('KP_8', 104))
        self.assertFalse(self._sends('8', 104))
        self.assertFalse(self._sends('a', 65))


if __name__ == '__main__':
    unittest.main()
