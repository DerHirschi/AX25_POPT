import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Gap audit R42, the GUI items of the coordinator (KOORDINATION, 22.12.):
L21 sound / speech switched on without a player / voice: alarms stayed silent without a word
S1  msg_box_mh_delete: the Portuguese text stood in the Italian place
S3  leftovers of the station settings (commented calls, unused text) removed
(U9 'mark all as read' was built by DEV-BBS, 679ce25d.)"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain import guiMain as gm
from gui.guiMain.frames import guiMain_TabbedSideFrame as side_mod
from sound import popt_sound
from sound.null_sound import NullSound
from gui.guiMain.sound_access import STATE_OFF
from tests.gui_sound_fake import CoreSound

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


# --------------------------------------------------------------------------- L21
class TestSilentHint(unittest.TestCase):
    def sound(self, player=True, voice=True, engine=popt_sound.ENGINE_LOCAL):
        snd = popt_sound.POPT_Sound.__new__(popt_sound.POPT_Sound)
        snd._player = mock.Mock(available=mock.Mock(return_value=player))
        snd._local_speech = mock.Mock(available=mock.Mock(return_value=voice))
        snd._engine = engine
        return snd

    def test_sound_says_what_it_can(self):
        self.assertTrue(self.sound().player_available())
        self.assertFalse(self.sound(player=False).player_available())
        self.assertFalse(self.sound(voice=False).speech_available())
        with mock.patch.object(popt_sound, 'GTTS_AVAILABLE', True):
            # Google voice: the MP3 needs a player, the local voice does not matter
            self.assertTrue(self.sound(voice=False, engine=popt_sound.ENGINE_GTTS).speech_available())
            self.assertFalse(self.sound(player=False, engine=popt_sound.ENGINE_GTTS).speech_available())
        self.assertFalse(NullSound().player_available())
        self.assertFalse(NullSound().speech_available())

    def side(self, on):
        root = SimpleNamespace(setting_sound=_Var(on), hint_silent=mock.Mock())
        return SimpleNamespace(_root_class=root)

    def chk_sound(self, side, player_ok, answered=True):
        """ R63 S2: _chk_sound sends sound.set over sound_access; the fake answers with the new state """
        sent = []

        def set_flags(owner, done, **flags):
            sent.append((owner, flags))
            if answered:
                done(dict(STATE_OFF, sound_on=flags['sound_on'], player_ok=player_ok), '')
            else:
                done(None, 'refused')
            return True
        with mock.patch.object(side_mod.sound_access, 'set_flags', set_flags):
            side_mod.SideTabbedFrame._chk_sound(side)
        return sent

    def test_sound_switch_on_without_player_says_it(self):
        side = self.side(True)
        sent = self.chk_sound(side, player_ok=False)
        self.assertEqual(sent, [(side._root_class, {'sound_on': True})])     # the switch stays as chosen
        side._root_class.hint_silent.assert_called_once_with('Sound', 'sound_no_player')

    def test_sound_switch_with_player_or_off_quiet(self):
        side = self.side(True)
        self.chk_sound(side, player_ok=True)
        side._root_class.setting_sound.set(False)
        self.assertEqual(self.chk_sound(side, player_ok=False), [(side._root_class, {'sound_on': False})])
        side._root_class.setting_sound.set(True)
        self.chk_sound(side, player_ok=False, answered=False)       # refused: no state, no hint
        side._root_class.hint_silent.assert_not_called()

    def gui(self, on):
        t2 = SimpleNamespace(t2speech=mock.Mock())
        return SimpleNamespace(setting_sprech=_Var(on), tabbed_sideFrame=t2, tabbed_sideFrame2=t2,
                               guiChannels=mock.Mock(), hint_silent=mock.Mock(), _getTabStr=lambda k: k)

    def test_speech_switch_on_without_voice_says_it(self):
        sound = CoreSound(speech_on=False, speech_ok=False).patch(self)        # R63 S2: sound.set of the core
        g = self.gui(True)
        gm.PoPT_GUI_Main.chk_master_sprech_on(g)
        self.assertEqual(sound.sets, [{'speech_on': True}])
        g.hint_silent.assert_called_once_with('gtab_glb_speech', 'sprech_no_voice')

    def test_speech_with_voice_or_off_quiet(self):
        sound = CoreSound(speech_on=False, speech_ok=True).patch(self)
        g = self.gui(True)
        gm.PoPT_GUI_Main.chk_master_sprech_on(g)
        sound.st['speech_ok'] = False
        g.setting_sprech.set(False)
        gm.PoPT_GUI_Main.chk_master_sprech_on(g)
        self.assertEqual(sound.sets, [{'speech_on': True}, {'speech_on': False}])
        g.hint_silent.assert_not_called()

    def test_hint_shows_the_text(self):
        g = SimpleNamespace(main_win=None, _getTabStr=lambda k: f'<{k}>')
        with mock.patch.object(gm.messagebox, 'showinfo') as info:
            gm.PoPT_GUI_Main.hint_silent(g, 'Sound', 'sound_no_player')
        info.assert_called_once_with('Sound', '<sound_no_player>', parent=None)

    def test_texts_in_every_language(self):
        for key in ('sound_no_player', 'sprech_no_voice'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertNotIn(key, texts, key)
            self.assertEqual(len(set(texts)), 11, key)


# --------------------------------------------------------------------------- S1 / S3
class TestTexts(unittest.TestCase):
    def test_mh_delete_in_its_own_language(self):
        self.assertEqual(get_strTab('msg_box_mh_delete', 6), 'Apagar a lista de MH')     # PT
        self.assertEqual(get_strTab('msg_box_mh_delete', 7), 'Elimina lista MH')         # IT
        for lang in range(11):
            self.assertTrue(get_strTab('msg_box_mh_delete', lang))

    def test_station_settings_leftovers_gone(self):
        with open(os.path.join(ROOT, 'gui', 'settings', 'guiStationSettings.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn("STR_TABLE['del_station_hint']", src)
        self.assertNotIn("STR_TABLE['hin2']", src)
        from cfg.string_tab import STR_TABLE
        self.assertNotIn('del_station_hint', STR_TABLE)
        self.assertIn('hin2', STR_TABLE)                    # still used by other settings windows


if __name__ == '__main__':
    unittest.main()
