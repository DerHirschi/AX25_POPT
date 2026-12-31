import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G4: monitor filter in the GUI – dialog collects the model config, tasker and table use the filter,
port on/off and filter are saved."""
import json
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.mon_filter_model import MonitorFilter, describe
from gui.guiMain import guiMain_MonFilterWin as fw
from gui.guiMain.guiMain_Tasker import GuiTasker
from cfg.string_tab import STR_TABLE


def frame(fm, port=0, ctl='I'):
    return {'from_call_str': fm, 'to_call_str': 'TEST01', 'via_calls_str': [], 'ctl_flag': ctl,
            'ctl_pid': ctl in ('I', 'UI'), 'pid_hex': '0xf0', 'port': port}


class _Root:
    """Just enough of PoPT_GUI_Main for the dialog."""
    def __init__(self, tk_root):
        self.main_win = tk_root
        self.toplevel_manager = SimpleNamespace(mon_filter_win=None)
        self.mon_filter = MonitorFilter({'enabled': True, 'calls': {'mode': 'hide', 'patterns': ['MD1*']}})
        self.applied = []

    def set_mon_filter(self, cfg):
        self.applied.append(cfg)
        self.mon_filter = MonitorFilter(cfg)


class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.root = _Root(self.tk)

    def tearDown(self):
        self.tk.destroy()

    def test_dialog_shows_and_collects_config(self):
        win = fw.MonFilterWin(self.root)
        self.assertIs(self.root.toplevel_manager.mon_filter_win, win)
        self.assertEqual(win.collect(), self.root.mon_filter.to_config())     # unchanged round trip
        win._calls_text.set('db0*, test02-3, ###')
        win._ctl_mode.set('show')
        win._ctl_vars['UI'].set(True)
        win._apply()
        cfg = self.root.applied[-1]
        self.assertEqual(cfg['calls']['patterns'], ['DB0*', 'TEST02-3'])
        self.assertEqual(cfg['ctl'], {'mode': 'show', 'types': ['UI']})
        self.assertEqual(win._calls_text.get(), 'DB0*, TEST02-3')
        json.dumps(cfg)
        win._reset()
        win._ok()
        self.assertFalse(self.root.applied[-1]['enabled'])
        self.assertIsNone(self.root.toplevel_manager.mon_filter_win)


class TestTaskerAndTable(unittest.TestCase):
    def test_tasker_applies_port_and_filter(self):
        on = mock.Mock(get=lambda: True)
        off = mock.Mock(get=lambda: False)
        mon_tree = SimpleNamespace(mon_pack_buff=[])
        gui = SimpleNamespace(mon_port_on_vars={0: on, 1: off}, mon_tree_frame=mon_tree,
                              mon_filter=MonitorFilter({'enabled': True, 'ctl': {'mode': 'hide', 'types': ['S']}}),
                              monitor_tree_update=mock.Mock(), monFrame=SimpleNamespace(monitor_q_task=None))
        frames = [frame('MD1XYZ'), frame('MD1XYZ', ctl='RR'), frame('MD1XYZ', port=1)]
        tasker = object.__new__(GuiTasker)
        tasker._gui_root = gui
        gui.ui_streams = SimpleNamespace(monitor_confs=lambda: frames)        # Fern-GUI S2: the monitor stream
        tasker._logTag = ''
        tasker.add_tasker_q = mock.Mock()
        self.assertTrue(tasker._monitor_task())
        shown = gui.monitor_tree_update.call_args[0][0]
        self.assertEqual(shown, [frames[0]])
        self.assertEqual(len(mon_tree.mon_pack_buff), 3)          # buffer keeps all (for a later rebuild)

    def test_table_rebuild_uses_filter(self):
        from gui.guiMain.frames.guiMain_MonTreeFrame import MonitorTreeFrame
        on = mock.Mock(get=lambda: True)
        updates = []
        gui = SimpleNamespace(mon_port_on_vars={0: on},
                              mon_filter=MonitorFilter({'enabled': True, 'calls': {'mode': 'show',
                                                                                    'patterns': ['DB0*']}}),
                              monitor_tree_update=updates.append)
        tf = object.__new__(MonitorTreeFrame)
        tf._gui_root = gui
        tf._mon_tree = SimpleNamespace(get_children=lambda: (), delete=None)
        tf.mon_pack_buff = [frame('MD1XYZ'), frame('DB0ABC')]
        tf.rebuild()
        self.assertEqual([f['from_call_str'] for batch in updates for f in batch], ['DB0ABC'])


class _Var:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _GuiStub:
    """PoPT_GUI_Main attributes for _save_GUIvars/_init_GUI_vars_fm_CFG: unknown ones are vars/mocks."""
    def __init__(self):
        self.mon_port_on_vars = {0: _Var(True), 1: _Var(True), 2: _Var(True)}
        self._mon_ports_off = set()         # GCV-21: the stored 'monitor off'
        self.mon_filter = MonitorFilter()

    def _mon_ports_off_now(self):
        from gui.guiMain import guiMain as gm
        return gm.PoPT_GUI_Main._mon_ports_off_now(self)
        self.channel_index = 1
        self.text_size = 13
        self.connect_history = {}

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        if name.startswith(('setting_', 'mon_')) and name.endswith('_var') or name.startswith('setting_'):
            v = _Var('Auto' if 'encoding' in name else ('short' if 'prp' in name else False))
        else:
            v = mock.MagicMock()
        object.__setattr__(self, name, v)
        return v


class TestSaveLoad(unittest.TestCase):
    def test_ports_off_and_filter_roundtrip(self):
        from gui.guiMain import guiMain as gm
        store = {}
        with mock.patch.object(gm.POPT_CFG, 'load_guiPARM_main', side_effect=lambda: dict(store)), \
                mock.patch.object(gm, 'gui_cfg_set', side_effect=lambda _o, area, value: store.update(value)
                                  if area == 'gui_main_parm' else None):          # S2: the GUI area via the mirror
            gui = _GuiStub()
            gui.mon_port_on_vars[1].set(False)
            gui.mon_filter = MonitorFilter({'enabled': True, 'pid': {'mode': 'show', 'pids': ['0xcf']}})
            gm.PoPT_GUI_Main._save_GUIvars(gui)
            self.assertEqual(store['gui_cfg_mon_ports_off'], [1])
            json.dumps(store['gui_cfg_mon_filter'])
            store['gui_cfg_mon_ports_off'] = [1, 7]          # port 7 no longer exists
            new = _GuiStub()
            gm.PoPT_GUI_Main._init_GUI_vars_fm_CFG(new)
            self.assertEqual({p: v.get() for p, v in new.mon_port_on_vars.items()}, {0: True, 1: False, 2: True})
            self.assertTrue(new.mon_filter.active)
            self.assertEqual(new.mon_filter.cfg['pid']['pids'], ['0xcf'])

    def test_old_config_without_keys(self):
        from gui.guiMain import guiMain as gm
        with mock.patch.object(gm.POPT_CFG, 'load_guiPARM_main', return_value={}):
            gui = _GuiStub()
            gm.PoPT_GUI_Main._init_GUI_vars_fm_CFG(gui)
        self.assertTrue(all(v.get() for v in gui.mon_port_on_vars.values()))
        self.assertFalse(gui.mon_filter.active)


class TestTexts(unittest.TestCase):
    def test_keys_complete(self):
        for k in ('monf_title', 'monf_enabled', 'monf_info_on', 'monf_mode_hide'):
            self.assertEqual(len(STR_TABLE[k]), 11, k)

    def test_describe(self):
        tr = lambda k: {'monf_info_off': 'off', 'monf_info_empty': 'empty', 'monf_info_on': 'F: {}'}[k]  # noqa
        self.assertEqual(describe(MonitorFilter(), tr), 'off')
        self.assertEqual(describe(MonitorFilter({'enabled': True}), tr), 'empty')
        f = MonitorFilter({'enabled': True, 'calls': {'mode': 'show', 'patterns': ['MD1*']},
                           'pid': {'mode': 'hide', 'pids': ['0xcf']}})
        self.assertEqual(describe(f, tr), 'F: +MD1* | −NET/ROM')



class TestQuickBar(unittest.TestCase):
    """GUI-71: the bar above the monitor edits the same filter as the dialog."""

    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.root = _Root(self.tk)
        self.opened = []
        self.root.toplevel_manager.open_window = self.opened.append
        from gui.guiMain.frames.guiMain_MonFilterBar import MonFilterBar

        def set_and_update(cfg, _orig=self.root.set_mon_filter):
            _orig(cfg)
            self.bar.update_view()
        self.root.set_mon_filter = set_and_update
        self.bar = MonFilterBar(self.tk, self.root)
        self.bar.pack()

    def tearDown(self):
        self.tk.destroy()

    def test_shows_current_filter(self):
        self.assertTrue(self.bar._on_var.get())
        self.assertEqual(self.bar._calls_var.get(), '-MD1*')
        self.assertIn('MD1*', self.bar._info_var.get())

    def test_calls_entry_and_preset(self):
        self.bar._calls_var.set('test0?, md2xyz')
        self.bar._on_calls()
        cfg = self.root.applied[-1]
        self.assertEqual(cfg['calls']['mode'], 'show')
        self.assertEqual(cfg['calls']['patterns'], ['TEST0?', 'MD2XYZ'])
        self.assertEqual(self.bar._calls_var.get(), 'TEST0?, MD2XYZ')
        n = len(self.root.applied)
        self.bar._on_calls()                                    # unchanged text (focus out): nothing applied
        self.assertEqual(len(self.root.applied), n)
        self.bar._preset_var.set(self.bar._labels['ui'])
        self.bar._on_preset()
        self.assertEqual(self.root.applied[-1]['ctl'], {'mode': 'show', 'types': ['UI']})
        self.assertFalse(self.root.mon_filter.match(frame('TEST01', ctl='I')))
        self.assertTrue(self.root.mon_filter.match(frame('TEST01', ctl='UI')))

    def test_toggle_and_dialog(self):
        self.bar._on_var.set(False)
        self.bar._on_toggle()
        self.assertFalse(self.root.applied[-1]['enabled'])
        self.assertEqual(self.bar._info_var.get(), describe(self.root.mon_filter, self.bar._getTabStr))
        self.bar._open_dialog()
        self.assertEqual(self.opened, ['mon_filter'])


if __name__ == '__main__':
    unittest.main()
