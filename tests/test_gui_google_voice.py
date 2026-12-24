import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""B-0195: quick settings 'Google voice (online)': asks before switching on, shows the engine really used, saved."""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.guiMain import guiMain as gm
from sound.speech import ENGINE_GTTS, ENGINE_LOCAL


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Sound:
    def __init__(self, available=True):
        self.available = available
        self.engine = ENGINE_LOCAL

    def is_gTTS(self):
        return self.available

    def set_speech_engine(self, engine):
        self.engine = engine if (engine == ENGINE_LOCAL or self.available) else ENGINE_LOCAL
        return self.engine

    def get_speech_engine(self):
        return self.engine


def gui(want):
    return SimpleNamespace(setting_sprech_gtts=_Var(want), main_win=None, _getTabStr=lambda k: k)


class TestGoogleVoice(unittest.TestCase):
    def run_switch(self, want, answer, sound):
        g = gui(want)
        with mock.patch.object(gm, 'SOUND', sound), \
                mock.patch.object(gm.messagebox, 'askyesno', return_value=answer) as ask:
            gm.PoPT_GUI_Main.set_google_voice(g)
        return g, ask

    def test_switch_on_needs_a_yes(self):
        sound = _Sound()
        g, ask = self.run_switch(True, False, sound)
        self.assertEqual(ask.call_args.kwargs.get('default'), 'no')
        self.assertFalse(g.setting_sprech_gtts.get())
        self.assertEqual(sound.engine, ENGINE_LOCAL)
        g, _ask = self.run_switch(True, True, sound)
        self.assertTrue(g.setting_sprech_gtts.get())
        self.assertEqual(sound.engine, ENGINE_GTTS)

    def test_switch_off_asks_nothing(self):
        sound = _Sound()
        sound.engine = ENGINE_GTTS
        g, ask = self.run_switch(False, True, sound)
        ask.assert_not_called()
        self.assertEqual(sound.engine, ENGINE_LOCAL)

    def test_without_gtts_the_box_falls_back(self):
        with mock.patch.object(gm.messagebox, 'showinfo') as info:
            g, ask = self.run_switch(True, True, _Sound(available=False))
        self.assertFalse(g.setting_sprech_gtts.get())
        ask.assert_not_called()                                     # no privacy question for nothing
        self.assertEqual(info.call_args.args[1], 'sprech_gtts_missing')     # gap audit R42 K: says why

    def test_saved_only_with_gtts(self):
        from tests.test_gui_mon_filter_gui import _GuiStub
        for available, expected in ((True, ENGINE_GTTS), (False, 'gtts-kept')):
            store = {'gui_cfg_sprech_engine': 'gtts-kept'}
            sound = _Sound(available)
            sound.engine = ENGINE_GTTS
            with mock.patch.object(gm.POPT_CFG, 'load_guiPARM_main', side_effect=lambda: dict(store)), \
                    mock.patch.object(gm, 'gui_cfg_set', side_effect=lambda _o, _a, value: store.update(value)), \
                    mock.patch.object(gm, 'SOUND', sound):
                gm.PoPT_GUI_Main._save_GUIvars(_GuiStub())
            self.assertEqual(store['gui_cfg_sprech_engine'], expected)

    def test_texts(self):
        for key in ('sprech_gtts', 'sprech_gtts_hint', 'sprech_gtts_missing'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        self.assertIn('Google', STR_TABLE['sprech_gtts_hint'][0])


if __name__ == '__main__':
    unittest.main()
