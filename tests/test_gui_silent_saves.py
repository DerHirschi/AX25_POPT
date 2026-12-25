""" Cleanup hunt r42 (CLEANUP>GUI-9): saving must not fail without a word (no Tk window needed). """
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from gui import guiMsgBoxes as mb
from gui.settings import guiStationSettings as gs


class TestSaveFileDialog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_umlauts_and_emoji_are_written_as_utf8(self):
        path = os.path.join(self.dir, 'qso.txt')
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=path):
            self.assertIs(mb.save_file_dialog('Grüße 73 \U0001F4E1\n'), True)
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'Grüße 73 \U0001F4E1\n')

    def test_failure_is_shown(self):
        path = os.path.join(self.dir, 'missing', 'qso.txt')
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=path), \
                mock.patch.object(mb.messagebox, 'showerror') as err:
            self.assertIs(mb.save_file_dialog('x'), False)
        err.assert_called_once()

    def test_cancel(self):
        with mock.patch.object(mb.filedialog, 'asksaveasfilename', return_value=''):
            self.assertIs(mb.save_file_dialog('x'), DeprecationWarning)


class TestStationTextFolder(unittest.TestCase):
    def test_new_station_gets_its_folder(self):
        """ R58: the core writes the texts (stat.texts_save, core/station_text_ui_port.py) and makes the folder """
        from core import station_text_ui_port as st
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch('cfg.constant.CFG_data_path', tmp + '/'), mock.patch('cfg.constant.CFG_usertxt_path', 'u/'), \
                    mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NEW']):
                self.assertEqual(st.save_texts('MD1NEW', {'MD1NEW.ctx': 'Hallo'}, []), {})
                with open(os.path.join(tmp, 'u', 'MD1NEW', 'MD1NEW.ctx'), encoding='utf-8') as f:
                    self.assertEqual(f.read(), 'Hallo')
                with self.assertRaises(ValueError):                 # no safe folder name: nothing is created
                    st.save_texts('../EVIL', {'../EVIL.ctx': 'x'}, [])
            self.assertFalse(os.path.exists(os.path.join(tmp, 'EVIL')))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)



class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class TestStationNumbers(unittest.TestCase):
    """ Cleanup hunt r42 SOLL: errors keep the window open, nothing is taken; one bad field does not drop the other;
        the old pipe configuration stays when the new one cannot be built """
    def tab(self, **kw):
        t = SimpleNamespace(_max_pac_var=_Var('3'), _len_pac_var=_Var('128'), _cli_select_var=_Var('x'),
                            _loop_timer_var=_Var('10'), _max_pac_delay_var=_Var('30'), _backend_var=_Var('serial'),
                            _baudrate_var=_Var('9600'), _addr_var=_Var(''))
        for k, v in kw.items():
            getattr(t, k).set(v)
        return t

    def test_input_errors(self):
        check = gs.StatSetTab.input_errors
        self.assertEqual(check(self.tab()), [])
        self.assertEqual(check(self.tab(_max_pac_var='x')), ['Max-Pac'])
        self.assertEqual(check(self.tab(_baudrate_var='fast')), [])                 # no pipe: not asked
        pipe = gs.CLI_TYP_PIPE
        self.assertEqual(check(self.tab(_cli_select_var=pipe, _baudrate_var='fast', _loop_timer_var='')),
                         ['TX-File Check Timer', 'Baud'])
        self.assertEqual(check(self.tab(_cli_select_var=pipe, _backend_var='tcp-client', _addr_var='192.0.2.1:abc')),
                         ['Port'])

    def test_errors_keep_the_window_open(self):
        win = SimpleNamespace(_set_all_vars_to_cfg=lambda: False, _save_cfg_to_file=mock.Mock())
        self.assertFalse(gs.StationSettingsWin.save_config(win))
        self.assertEqual(win.errors, ['stat_settings'])
        win._save_cfg_to_file.assert_not_called()

    def test_number_check_shows_the_tab(self):
        tab = SimpleNamespace(input_errors=lambda: ['Pac-Len'])
        selected = []
        win = SimpleNamespace(_tab_list=[tab], _tabControl=SimpleNamespace(select=selected.append),
                              _getTabStr=lambda k: k + ' {}')
        with mock.patch.object(gs.messagebox, 'showerror') as err:
            self.assertFalse(gs.StationSettingsWin._number_vali(win))
        self.assertEqual(selected, [0])
        self.assertIn('Pac-Len', err.call_args[0][1])



class TestPortErrors(unittest.TestCase):
    def test_port_errors_keep_the_window_open(self):
        from gui.settings import guiPortSettings as ps
        bad = SimpleNamespace(set_vars_to_cfg=lambda: False, error_lines=lambda: ['TXD'])
        good = SimpleNamespace(set_vars_to_cfg=lambda: True, need_reinit=lambda: False)
        # _retitle_tabs: save names the tabs anew (bbbe14873, GUI-121), also when a port has an error
        win = SimpleNamespace(_tab_list={0: bad, 1: good}, _lang=0, _need_GUI_reinit=False,
                              _popt_handler=SimpleNamespace(), _retitle_tabs=mock.Mock())
        with mock.patch.object(ps.messagebox, 'showerror'):
            ps.PortSettingsWin.save_config(win)
        self.assertEqual(len(win.errors), 1)
        win._tab_list = {1: good}
        ps.PortSettingsWin.save_config(win)
        self.assertEqual(win.errors, [])
        self.assertEqual(win._retitle_tabs.call_count, 2)



class TestT2Field(unittest.TestCase):
    """ Fern-GUI S2: the T2 field sends chan.set_t2; the connection keeps it within 10..5000 ms and the field shows the
    value in use again with the next status round (on_ch_stat_change) """
    def side(self, value):
        from gui_fake_client import FakeUiClient
        var = _Var(value)
        bells = []
        root = SimpleNamespace(ui_client=FakeUiClient({1: {}}), channel_index=1,
                               main_win=SimpleNamespace(bell=lambda: bells.append(1)))
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        side = SimpleNamespace(_root_class=root, _t2_var=var)
        side._ch_with_link = lambda: SideTabbedFrame._ch_with_link(side)
        return side, root.ui_client, bells

    def test_invalid_value_rings_and_sends_nothing(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        side, client, bells = self.side('abc')
        SideTabbedFrame._set_t2(side, None)
        self.assertEqual((client.calls, bells), ([], [1]))
        side, client, bells = self.side('99999')                    # clamped by the connection in the core
        SideTabbedFrame._set_t2(side, None)
        self.assertEqual((client.calls, bells), ([('chan.set_t2', {'ch_id': 1, 'auto': False, 'ms': 99999})], []))

if __name__ == '__main__':
    unittest.main()
