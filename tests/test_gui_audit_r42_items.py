import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Gap audit R42, the GUI items of the coordinator (KOORDINATION, 22.12.):
U9  'mark all as read' in the MSG center was commented out, the handler a TODO
L21 sound / speech switched on without a player / voice: alarms stayed silent without a word
S1  msg_box_mh_delete: the Portuguese text stood in the Italian place
S3  leftovers of the station settings (commented calls, unused text) removed
Tk is only needed for the menu test (skipped without a display)."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_MSGcenter_gui import guiBBS_MSG_c_base as base_mod
from gui.bbs_gui.bbs_MSGcenter_gui import guiBBS_MSG_center as center_mod
from gui.guiMain import guiMain as gm
from gui.guiMain.frames import guiMain_TabbedSideFrame as side_mod
from sound import popt_sound
from sound.null_sound import NullSound

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Var:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Nb:
    """ notebook stand-in: index(select()) gives the shown tab """
    def __init__(self, ind):
        self.ind = ind

    def select(self):
        return 'tab'

    def index(self, _sel):
        if self.ind is None:
            raise tk.TclError('no tab')
        return self.ind


# --------------------------------------------------------------------------- U9
class TestMarkAllRead(unittest.TestCase):
    def frame(self, inner_ind, bbs):
        frame = SimpleNamespace(_tabControl=_Nb(inner_ind), _bbs_obj=bbs, on_bbsTab_select=mock.Mock())
        return frame

    def test_private_and_bulletin_list(self):
        for ind, name in ((0, 'set_all_pn_msg_notNew'), (1, 'set_all_bl_msg_notNew')):
            bbs = mock.Mock()
            frame = self.frame(ind, bbs)
            base_mod.MSG_Center_base.set_all_to_oldMSG(frame)
            getattr(bbs, name).assert_called_once_with()
            frame.on_bbsTab_select.assert_called_once_with()        # the list is drawn again

    def test_other_list_or_no_bbs_nothing(self):
        bbs = mock.Mock()
        frame = self.frame(2, bbs)
        base_mod.MSG_Center_base.set_all_to_oldMSG(frame)
        bbs.set_all_pn_msg_notNew.assert_not_called()
        bbs.set_all_bl_msg_notNew.assert_not_called()
        frame = self.frame(0, None)
        base_mod.MSG_Center_base.set_all_to_oldMSG(frame)           # no BBS: no exception
        frame.on_bbsTab_select.assert_not_called()

    def test_center_uses_the_shown_frame(self):
        pms, bbs_frame = mock.Mock(), mock.Mock()
        for ind, expect in ((0, pms), (1, bbs_frame)):
            pms.reset_mock()
            bbs_frame.reset_mock()
            win = SimpleNamespace(_tabControl_type=_Nb(ind), _PMS_tab_frame=pms, _BBS_tab_frame=bbs_frame,
                                  bbs_obj=object())
            win._selected_type_frame = lambda w=win: center_mod.MSG_Center._selected_type_frame(w)
            center_mod.MSG_Center._set_all_to_oldMSG(win)
            expect.set_all_to_oldMSG.assert_called_once_with()
        win = SimpleNamespace(_tabControl_type=_Nb(2), _PMS_tab_frame=pms, _BBS_tab_frame=bbs_frame, bbs_obj=object())
        win._selected_type_frame = lambda: center_mod.MSG_Center._selected_type_frame(win)
        pms.reset_mock()
        center_mod.MSG_Center._set_all_to_oldMSG(win)                # APRS tab: nothing
        pms.set_all_to_oldMSG.assert_not_called()

    def test_menu_entry_is_there_and_calls_it(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        self.addCleanup(root.destroy)
        win = tk.Toplevel(root)
        win._getTabStr = lambda k: k
        win._set_all_to_oldMSG = mock.Mock()
        center_mod.MSG_Center._init_Menu(win)
        menubar = win.nametowidget(win.cget('menu'))
        labels = [menubar.entrycget(i, 'label') for i in range(menubar.index('end') + 1)]
        self.assertIn('edit', labels)
        edit = menubar.nametowidget(menubar.entrycget(labels.index('edit'), 'menu'))
        self.assertEqual(edit.entrycget(0, 'label'), 'mark_all_read')
        edit.invoke(0)
        win._set_all_to_oldMSG.assert_called_once_with()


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

    def test_sound_switch_on_without_player_says_it(self):
        snd = SimpleNamespace(master_sound_on=False, player_available=lambda: False)
        with mock.patch.object(side_mod, 'SOUND', snd):
            side = self.side(True)
            side_mod.SideTabbedFrame._chk_sound(side)
        self.assertTrue(snd.master_sound_on)                        # the switch stays as chosen
        side._root_class.hint_silent.assert_called_once_with('Sound', 'sound_no_player')

    def test_sound_switch_with_player_or_off_quiet(self):
        snd = SimpleNamespace(master_sound_on=False, player_available=lambda: True)
        with mock.patch.object(side_mod, 'SOUND', snd):
            side = self.side(True)
            side_mod.SideTabbedFrame._chk_sound(side)
            side.__dict__['_root_class'].setting_sound.set(False)
            snd.player_available = lambda: False
            side_mod.SideTabbedFrame._chk_sound(side)
        self.assertFalse(snd.master_sound_on)
        side._root_class.hint_silent.assert_not_called()

    def gui(self, on):
        t2 = SimpleNamespace(t2speech=mock.Mock())
        return SimpleNamespace(setting_sprech=_Var(on), tabbed_sideFrame=t2, tabbed_sideFrame2=t2,
                               guiChannels=mock.Mock(), hint_silent=mock.Mock(), _getTabStr=lambda k: k)

    def test_speech_switch_on_without_voice_says_it(self):
        snd = SimpleNamespace(master_sprech_on=False, speech_available=lambda: False)
        with mock.patch.object(gm, 'SOUND', snd):
            g = self.gui(True)
            gm.PoPT_GUI_Main.chk_master_sprech_on(g)
        self.assertTrue(snd.master_sprech_on)
        g.hint_silent.assert_called_once_with('gtab_glb_speech', 'sprech_no_voice')

    def test_speech_with_voice_quiet(self):
        snd = SimpleNamespace(master_sprech_on=False, speech_available=lambda: True)
        with mock.patch.object(gm, 'SOUND', snd):
            g = self.gui(True)
            gm.PoPT_GUI_Main.chk_master_sprech_on(g)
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
