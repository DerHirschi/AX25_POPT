import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 184 (rest a, idea.txt lines 44/46, sketch DEV-GUI/SKIZZE_P184_REST.md): the line wrap of QSO and monitor can
be switched off - menu View and Settings > General > Display, both on from the factory (as before).
QSO on: a line breaks after 100 characters, also the text of a channel in the background; off: no hard break.
Monitor on: wrap at the window width; off: no wrap and a horizontal scroll bar under the text. The window of the
station keeps the values in its GUI config, a remote GUI in remote_gui.json. Counter-checks: on (the factory) every
QSO line still breaks at 100. Calls invented (MD<n>xxx)."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import PARAM_MAX_MON_WIDTH
from fnc import gui_fnc
from gui.guiMain import menubar_model as mb
from gui.guiMain.frames import text_wrap
from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.remote_connect import connect_model
from gui.settings import general_model as model

LONG = 'MD2ABC ' + 'x' * 243            # 250 characters, no space after the first word


class _Values:
    """ each test starts from the factory (both on) and leaves it so """
    def setUp(self):
        super().setUp()
        saved = dict(text_wrap._values)
        text_wrap._values.clear()
        self.addCleanup(lambda: (text_wrap._values.clear(), text_wrap._values.update(saved)))


class TestSwitches(_Values, unittest.TestCase):
    def test_factory_both_on(self):
        self.assertTrue(text_wrap.is_on(text_wrap.QSO_KEY))
        self.assertTrue(text_wrap.is_on(text_wrap.MON_KEY))
        self.assertEqual(text_wrap.width(), PARAM_MAX_MON_WIDTH)
        lines = text_wrap.hard_wrap(LONG, '\n').split('\n')
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= PARAM_MAX_MON_WIDTH for line in lines), lines)

    def test_qso_off_keeps_the_line(self):
        text_wrap._values[text_wrap.QSO_KEY] = False
        self.assertEqual(text_wrap.width(), 0)
        self.assertEqual(text_wrap.hard_wrap(LONG + '\n', '\n'), LONG + '\n')

    def test_local_values_from_the_gui_config(self):
        main = SimpleNamespace(ui_client=None)
        for stored, want in ((None, True), (True, True), (False, False)):
            cfg = {} if stored is None else {text_wrap.QSO_KEY: stored, text_wrap.MON_KEY: stored}
            with self.subTest(stored=stored), \
                    mock.patch('gui.guiMain.ui_access.mirror_of', return_value=FakeMirror(cfg)):
                text_wrap.load(main)
                self.assertEqual((text_wrap.is_on(text_wrap.QSO_KEY), text_wrap.is_on(text_wrap.MON_KEY)),
                                 (want, want))

    def test_local_switch_stored_in_the_gui_config(self):
        main = SimpleNamespace(ui_client=None)
        mirror = FakeMirror({text_wrap.QSO_KEY: True, 'gui_parm_other': 1})
        with mock.patch('gui.guiMain.ui_access.mirror_of', return_value=mirror):
            self.assertTrue(text_wrap.set_on(main, text_wrap.MON_KEY, False))
        self.assertEqual(mirror.sets, [(text_wrap.AREA, {text_wrap.QSO_KEY: True, 'gui_parm_other': 1,
                                                         text_wrap.MON_KEY: False})])
        self.assertFalse(text_wrap.is_on(text_wrap.MON_KEY))

    def test_remote_window_uses_remote_gui_json(self):
        store = mock.Mock()
        store.setting.side_effect = {'qso_wrap': False, 'mon_wrap': True}.get
        with mock.patch.object(text_wrap, '_is_remote', return_value=True), \
                mock.patch.object(text_wrap, '_store', return_value=store), \
                mock.patch('gui.guiMain.ui_access.mirror_of') as local:
            text_wrap.load(SimpleNamespace())
            self.assertFalse(text_wrap.is_on(text_wrap.QSO_KEY))
            self.assertTrue(text_wrap.set_on(SimpleNamespace(), text_wrap.QSO_KEY, True))
        store.set_setting.assert_called_once_with('qso_wrap', True)
        store.save.assert_called_once_with()
        local.assert_not_called()                       # never the config of the core it is logged in to

    def test_remote_settings_default_on(self):
        for name in ('qso_wrap', 'mon_wrap'):
            norm = connect_model.SETTINGS[name]
            self.assertEqual((norm(None), norm(True), norm(False), norm('x')), (True, True, False, True))

    def test_store_failure_keeps_it_for_this_run(self):
        with mock.patch('gui.guiMain.ui_access.mirror_of', return_value=FakeMirror({}, fail=OSError)), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(text_wrap.set_on(SimpleNamespace(ui_client=None), text_wrap.QSO_KEY, False))
        self.assertFalse(text_wrap.is_on(text_wrap.QSO_KEY))


class FakeMirror:
    """ the GUI's config mirror (cfg/cfg_mirror.CfgMirror): get_CFG_by_key / set_gui """
    def __init__(self, area, fail=None):
        self.area, self.fail, self.sets = dict(area), fail, []

    def get_CFG_by_key(self, key):
        return dict(self.area) if key == text_wrap.AREA else None

    def set_gui(self, key, value):
        if self.fail:
            raise self.fail('disk')
        self.sets.append((key, value))


class TestBackgroundChannel(unittest.TestCase):
    def ch(self, n):
        return SimpleNamespace(output_win=''.join(f'{i:04d} {LONG}\n' for i in range(n)), new_tags=[],
                               output_win_tags={})

    def test_at_the_limit_the_lines_stay_whole_when_off(self):
        cv = self.ch(30)
        gui_fnc.limit_ch_vars_output(cv, 10, 0)
        lines = cv.output_win.split('\n')[:-1]
        self.assertEqual(len(lines), 10)
        self.assertTrue(all(len(line) == len(LONG) + 5 for line in lines), lines[:2])

    def test_on_breaks_as_before(self):
        cv = self.ch(30)
        gui_fnc.limit_ch_vars_output(cv, 10)            # the default width: as before
        self.assertTrue(all(len(line) <= PARAM_MAX_MON_WIDTH for line in cv.output_win.split('\n')))


class TkCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


class TestQsoWindow(_Values, TkCase):
    def fake_qso(self):
        from tests.test_gui_monitor_g2 import TestQsoFrame
        return TestQsoFrame.fake_qso(self, text='')

    def rx(self, on, channel=1):
        """ the reception path of a connection (QsoFrame._update_qso_rx), shown (channel 1) or in the background """
        text_wrap._values[text_wrap.QSO_KEY] = on
        fake, qso, ch_var = self.fake_qso()
        fake._gui_root.channel_index = channel
        fake._all_tag_calls = ['MD1ABC']
        ch_var.last_tag_name = 'MD1ABC'
        ch_var.t2speech = False
        ch_var.output_win_tags = {}
        conn = SimpleNamespace(user_db_ent=None, my_call_str='MD1ABC', my_call='MD1ABC', ch_index=1)
        QsoFrame._update_qso_rx(fake, conn, (LONG + '\n').encode())
        text = qso.get('1.0', 'end-1c') if channel == 1 else ch_var.output_win
        return [line for line in text.split('\n') if line]

    def test_on_breaks_after_100(self):
        lines = self.rx(True)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= PARAM_MAX_MON_WIDTH for line in lines), lines)

    def test_off_one_line(self):
        self.assertEqual(self.rx(False), [LONG])

    def test_background_channel_off_one_line(self):
        self.assertEqual(self.rx(False, channel=2), [LONG])


class TestMonitorWindow(_Values, TkCase):
    def fake_mon(self):
        frame = ttk.Frame(self.root)
        frame.pack(fill='both', expand=True)
        txt = tk.Text(frame)
        txt.pack(side='left', fill='both', expand=True)
        fake = SimpleNamespace(mon_txt=txt, _mon_xbar=ttk.Scrollbar(frame, orient='horizontal', command=txt.xview))
        return fake, txt

    def test_off_no_wrap_and_a_scroll_bar_on_as_before(self):
        fake, txt = self.fake_mon()
        MonitorFrame.set_wrap(fake, False)
        self.assertEqual(str(txt.cget('wrap')), 'none')
        self.assertEqual(fake._mon_xbar.winfo_manager(), 'pack')
        MonitorFrame.set_wrap(fake, False)              # twice: still one bar
        MonitorFrame.set_wrap(fake, True)
        self.assertEqual(str(txt.cget('wrap')), 'char')
        self.assertEqual(fake._mon_xbar.winfo_manager(), '')

    def test_apply_reaches_the_main_window_monitor(self):
        fake, txt = self.fake_mon()
        text_wrap._values[text_wrap.MON_KEY] = False
        text_wrap.apply(SimpleNamespace(monFrame=SimpleNamespace(set_wrap=lambda on: MonitorFrame.set_wrap(fake, on))))
        self.assertEqual(str(txt.cget('wrap')), 'none')

    def test_the_frame_builds_the_bar(self):
        import inspect
        src = inspect.getsource(MonitorFrame._init_frame)
        self.assertIn("orient='horizontal'", src)
        self.assertIn('xscrollcommand', src)


class TestSettingsAndMenu(unittest.TestCase):
    def test_form_and_result(self):
        for stored, want in ((None, True), (False, False)):
            gui = {} if stored is None else {model.QSO_WRAP_KEY: stored, model.MON_WRAP_KEY: stored}
            for field, key in model.WRAP_KEYS.items():
                with self.subTest(field=field, stored=stored):
                    self.assertEqual(model._normalized_gui(gui, key), want)

    def test_menu_view_has_both_switches(self):
        view = dict(mb.MENUBAR)['mb_view']
        actions = [it[1] for it in view if isinstance(it, tuple)]
        self.assertIn(mb.QSO_WRAP, actions)
        self.assertIn(mb.MON_WRAP, actions)
        self.assertIn(mb.QSO_WRAP, mb.CHECK_ACTIONS)
        self.assertIn(mb.MON_WRAP, mb.CHECK_ACTIONS)

    def test_texts_in_eleven_languages(self):
        from cfg.string_tab_gui_r83 import _FULL_P184_WRAP
        for key in ('gui_wrap_qso', 'gui_wrap_mon', 'gui_wrap_qso_tip', 'gui_wrap_mon_tip'):
            self.assertEqual(len(_FULL_P184_WRAP[key]), 11, key)

    def test_default_config_and_schema(self):
        from cfg.default_config import getNew_maniGUI_parm
        cfg = getNew_maniGUI_parm()
        self.assertIs(cfg[model.QSO_WRAP_KEY], True)
        self.assertIs(cfg[model.MON_WRAP_KEY], True)


if __name__ == '__main__':
    unittest.main()
