"""Fern-GUI S2 Auftrag 3, step 1 (main window pilot, SKIZZE_FERN_GUI §3): the main window has a UiClient
(LocalClient) and a CfgMirror; its frames reach the core over gui/guiMain/ui_access. The GUI's own config
(gui_main_parm, gui_channel_vars) is written by the mirror (GUI areas, never sent to the core), the config save is
the command cfg.save. Checked Tk-free with a test config and a recording client; the architecture guard S2 counts
the writes as gone (baseline lowered)."""
import cli  # noqa: F401  (test convention: import cli first)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs

from cfg.cfg_mirror import CfgMirror, MirrorWriteError
from cfg.popt_config import Main_CFG
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryTimeout
from gui.guiMain import ui_access
from gui_fake_client import FakeUiClient


class RecClient(UiClient):
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, refuse=False, answer=None, error=None):
        self.calls, self.queries, self.closed = [], [], False
        self.refuse, self.answer, self.error = refuse, answer, error

    def call(self, name, /, **args):
        if self.refuse:
            raise CommandRefused(f'{name}: needs role admin')
        self.calls.append((name, args))
        return len(self.calls)

    def query(self, name, /, **args):
        self.queries.append((name, args))
        if self.error is not None:
            raise self.error
        return self.answer

    def close(self):
        self.closed = True


class TestAccess(unittest.TestCase):
    def test_client_found_on_the_window_and_through_a_frame(self):
        client = RecClient()
        win = SimpleNamespace(ui_client=client)
        for owner in (win, SimpleNamespace(_gui_root=win), SimpleNamespace(_root_class=win),
                      SimpleNamespace(_root_cl=win), SimpleNamespace(_gui=win)):
            self.assertIs(ui_access.client_of(owner), client)
        self.assertIsNone(ui_access.client_of(SimpleNamespace(ui_client=lambda *a: None)))    # no UiClient

    def test_call(self):
        client = RecClient()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(ui_client=client), 'alarm.reset', name='dx'), 1)
        self.assertEqual(client.calls, [('alarm.reset', {'name': 'dx'})])

    def test_refused_or_no_client_logged_not_raised(self):
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(ui_client=RecClient(refuse=True)), 'cfg.save'), 0)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(ui_access.core_call(SimpleNamespace(), 'cfg.save_x'), 0)

    def test_query(self):
        client = RecClient(answer={'ch_id': 3})
        self.assertEqual(ui_access.core_query(SimpleNamespace(ui_client=client), 'channel', ch_id=3), {'ch_id': 3})
        self.assertIsNone(ui_access.core_query(SimpleNamespace(), 'channel', ch_id=3))
        with self.assertLogs('PoPT', 'WARNING'):
            bad = SimpleNamespace(ui_client=RecClient(error=QueryTimeout('busy')))
            self.assertIsNone(ui_access.core_query(bad, 'channel_x', ch_id=3))


class TestGuiConfig(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True
        self.client = RecClient()
        self.win = SimpleNamespace(ui_client=self.client, cfg_mirror=CfgMirror(client=self.client, cfg=self.cfg))

    def test_set_gui_area_locally_never_to_the_core(self):
        value = dict(self.cfg.load_guiPARM_main(), gui_parm_text_size=17)
        ui_access.gui_cfg_set(SimpleNamespace(_gui_root=self.win), 'gui_main_parm', value)
        self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_text_size'], 17)
        self.assertEqual(self.client.calls, [])
        value['gui_parm_text_size'] = 3                     # the config holds its own copy
        self.assertEqual(self.cfg.load_guiPARM_main()['gui_parm_text_size'], 17)
        with self.assertRaises(MirrorWriteError):
            ui_access.gui_cfg_set(self.win, 'aprs_ais', {})  # a core area: only cfg.set

    def test_merge_keeps_the_other_keys_and_ignores_unknown(self):
        before = self.cfg.load_guiPARM_main()
        self.assertTrue(ui_access.gui_cfg_merge(self.win, 'gui_main_parm',
                                                {'gui_cfg_beacon': not before['gui_cfg_beacon'], 'no_such': 1}))
        after = self.cfg.load_guiPARM_main()
        self.assertEqual(after['gui_cfg_beacon'], not before['gui_cfg_beacon'])
        self.assertNotIn('no_such', after)
        self.assertEqual({k: v for k, v in after.items() if k != 'gui_cfg_beacon'},
                         {k: v for k, v in before.items() if k != 'gui_cfg_beacon'})
        self.assertFalse(ui_access.gui_cfg_merge(self.win, 'gui_main_parm', {}))
        self.assertEqual(self.win.cfg_mirror.tampered(), [])            # the mirror's copy stayed untouched

    def test_channel_vars_area(self):
        ui_access.gui_cfg_set(self.win, 'gui_channel_vars', {1: {'qso': 'x'}})
        self.assertEqual(self.cfg.get_CFG_by_key('gui_channel_vars'), {1: {'qso': 'x'}})

    def test_beacon_switch_of_the_side_frame(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        icons = []
        root = SimpleNamespace(setting_bake=SimpleNamespace(get=lambda: True), set_Beacon_icon=icons.append,
                               ui_client=self.client, cfg_mirror=self.win.cfg_mirror)
        ui_access.gui_cfg_merge(self.win, 'gui_main_parm', {'gui_cfg_beacon': False})
        SideTabbedFrame._chk_beacon(SimpleNamespace(_root_class=root))
        self.assertIs(self.cfg.load_guiPARM_main()['gui_cfg_beacon'], True)
        self.assertEqual(icons, [True])
        self.assertEqual(self.client.calls, [])


class TestMainWindow(unittest.TestCase):
    def win(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        win = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        win._logTag = 'GUI-Main: '
        return win

    def test_save_all_sends_cfg_save(self):
        win = self.win()
        win.ui_client = RecClient()
        win.monFrame = SimpleNamespace(sysMsg_to_monitor_task=lambda text: None)
        win.guiChannels = SimpleNamespace(save_Channel_Vars=lambda: None)
        with mock.patch.object(type(win), '_save_GUIvars'), mock.patch.object(type(win), '_save_pw_pos'):
            win.save_all_data()
            self.assertEqual(win.ui_client.calls, [('cfg.save', {})])
            win.save_all_data(save_cfg=False)                     # at shutdown close_popt saves once
            self.assertEqual(len(win.ui_client.calls), 1)

    def test_local_client_from_the_core(self):
        win = self.win()
        from gui.guiMain.core_boot import CoreBoot
        win.core_boot = CoreBoot(SimpleNamespace())          # GUI-177 B6: the client from core_boot
        client, mirror = win._make_ui_client()
        self.assertEqual(client.origin, 'local')
        self.assertTrue(client.client_id)
        self.assertIs(mirror._client, client)
        win.ui_client = client
        self.assertIs(win.get_ui_client(), client)              # KOORDINATION>GUI-162: one client for all windows
        win.close_ui_client()
        self.assertIsNone(win.get_ui_client())
        self.assertIsNone(win.ui_client)
        win.close_ui_client()                                     # twice: nothing

    def test_window_without_ui_port(self):
        win = self.win()
        win._popt_handler = SimpleNamespace()
        with mock.patch('core.ui_port.client.LocalClient', side_effect=AttributeError('no registry')), \
                self.assertLogs('PoPT', 'WARNING'):
            client, mirror = win._make_ui_client()
        self.assertIsNone(client)
        self.assertIsInstance(mirror, CfgMirror)

    def test_save_all_event_without_window_task(self):
        """ the U8 collector: if the window does not plan the save (quitting), the core decides - command
        core.save_declined (CORE-64 b), the window writes nothing itself """
        from core.ui_port.events import UiEvents
        from gui.guiMain import ui_events_tk
        client = RecClient()
        gui = SimpleNamespace(ui_client=client, add_save_all_data_task=lambda: False)
        with mock.patch('cfg.popt_config.POPT_CFG.request_save') as rs:
            ui_events_tk.TkUiCollector(gui, UiEvents()).handle('save_all', {})
            gui.add_save_all_data_task = lambda: True
            ui_events_tk.TkUiCollector(gui, UiEvents()).handle('save_all', {})
            rs.assert_not_called()
            gui.add_save_all_data_task = lambda: False
            del gui.ui_client                               # no UI client (its making failed): saved over core_boot
            from gui.guiMain.core_boot import CoreBoot
            gui.core_boot = CoreBoot(None)                  # KOORDINATION>GUI-181
            ui_events_tk.TkUiCollector(gui, UiEvents()).handle('save_all', {})
            rs.assert_called_once_with()
        self.assertEqual(client.calls, [('core.save_declined', {})])


class TestChannels(unittest.TestCase):
    """ step 2: presence, calls and alarms over the snapshot 'channels', the query 'channel' and commands """

    def test_snapshot_read_once_per_version(self):
        client = FakeUiClient({1: {}, 4: {}})
        win = SimpleNamespace(ui_client=client)
        for _ in range(5):
            self.assertEqual(ui_access.busy_channels(win), {1, 4})
        self.assertEqual(client.queries, [('channels', {})])             # no rate token per round
        client.set_channels({2: {}})
        self.assertEqual(ui_access.busy_channels(win), {2})
        self.assertEqual(len(client.queries), 2)
        self.assertEqual(ui_access.busy_channels(SimpleNamespace()), frozenset())

    def test_snapshot_refused_keeps_the_last(self):
        client = FakeUiClient({1: {}})
        win = SimpleNamespace(ui_client=client)
        self.assertEqual(ui_access.busy_channels(win), {1})
        client.version += 1
        client.query = mock.Mock(side_effect=CommandRefused('too many queries'))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(ui_access.busy_channels(win), {1})

    def test_channel_row(self):
        win = SimpleNamespace(ui_client=FakeUiClient({3: {'to_call': 'MD2ABC'}}))
        self.assertEqual(ui_access.channel_row(win, 3)['to_call'], 'MD2ABC')
        self.assertIsNone(ui_access.channel_row(win, 4))
        self.assertIsNone(ui_access.channel_row(win, 0))

    def test_free_channels(self):
        from gui.guiMain.guiMain_ChVars import GUIChannels as MainGuiChVars
        client = FakeUiClient({1: {}, 2: {}, 4: {}})
        vars_ = SimpleNamespace(_gui_root=SimpleNamespace(ui_client=client))
        self.assertEqual(MainGuiChVars.get_free_channel(vars_, 1), 3)
        self.assertEqual(MainGuiChVars.get_free_channel(vars_, 5), 5)
        self.assertEqual(MainGuiChVars.get_free_channel(vars_, 0), 3)
        free = MainGuiChVars.get_all_free_channels(vars_)
        self.assertNotIn(4, free)
        self.assertEqual(free[:2], [3, 5])
        self.assertEqual(len(client.queries), 1)

    def test_bell_ack_is_a_command(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        win = SimpleNamespace(ui_client=FakeUiClient({3: {'bell': True}}), channel_index=3)
        PoPT_GUI_Main._reset_noty_bell(win)
        self.assertEqual(win.ui_client.calls, [('chan.bell_ack', {'ch_id': 3})])
        win.channel_index = 0
        PoPT_GUI_Main._reset_noty_bell(win)
        self.assertEqual(len(win.ui_client.calls), 1)

    def test_mh_window_resets_the_dx_alarm(self):
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager as GuiToplevelManager
        client = FakeUiClient()
        root = SimpleNamespace(ui_client=client, reset_tracer_alarm=mock.Mock())
        mgr = SimpleNamespace(_gui_root=root, mh_window=SimpleNamespace(lift=mock.Mock()))
        GuiToplevelManager.open_MH_win(mgr)
        self.assertEqual(client.calls, [('alarm.reset', {'name': 'dx'})])
        mgr.mh_window.lift.assert_called_once_with()

    def test_user_db_window_for_the_station_of_the_channel(self):
        from gui.guiMain import guiMain_ToplevelManager as tm
        root = SimpleNamespace(ui_client=FakeUiClient({2: {'to_call': 'MD2ABC'}}), channel_index=2)
        mgr = SimpleNamespace(_gui_root=root, userdb_win=None)
        with mock.patch.object(tm, 'UserDB') as udb:
            tm.ToplevelManager.open_user_db_win(mgr)
        udb.assert_called_once_with(root, 'MD2ABC')

    def test_connect_button(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        btn = mock.Mock()
        btn.cget.return_value = 'green'
        win = SimpleNamespace(ui_client=FakeUiClient({2: {}}), channel_index=2, _conn_btn=btn,
                              disco_conn=object(), chBtn_frame=mock.Mock(),
                              toplevel_manager=SimpleNamespace(open_new_conn_win=object()))
        PoPT_GUI_Main.conn_btn_update_task(win)
        btn.configure.assert_called_once_with(bg='red', text='Disconnect', command=win.disco_conn)
        btn.reset_mock()
        btn.cget.return_value = 'red'
        win.channel_index = 5
        PoPT_GUI_Main.conn_btn_update_task(win)
        btn.configure.assert_called_once_with(text='Connect', bg='green',
                                              command=win.toplevel_manager.open_new_conn_win)

    def test_rnr_switch(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        root = SimpleNamespace(ui_client=FakeUiClient({2: {}}), channel_index=2)
        side = SimpleNamespace(_root_class=root, _rnr_var=SimpleNamespace(get=lambda: 1))
        SideTabbedFrame._chk_rnr(side)
        side._rnr_var = SimpleNamespace(get=lambda: 0)
        SideTabbedFrame._chk_rnr(side)
        self.assertEqual(root.ui_client.calls, [('chan.set_rnr', {'ch_id': 2, 'on': True}),
                                                ('chan.set_rnr', {'ch_id': 2, 'on': False})])
        root.channel_index = 4                                         # no connection: nothing, as before
        SideTabbedFrame._chk_rnr(side)
        self.assertEqual(len(root.ui_client.calls), 2)

    def test_qso_export_title(self):
        from gui.guiMain.guiMain_QsoExportWin import QsoExportWin
        root = SimpleNamespace(ui_client=FakeUiClient({2: {'my_call': 'MD1XYZ', 'to_call': 'MD2ABC'}}),
                               channel_index=2)
        win = SimpleNamespace(_root_win=root, _getTabStr=lambda k: k)
        self.assertIn('MD1XYZ > MD2ABC', QsoExportWin._title_line(win))
        root.channel_index = 3
        self.assertNotIn('>', QsoExportWin._title_line(win))



class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Text:
    """ the input field of PreTxtFrame: one line typed, cursor at its end """
    def __init__(self, text):
        self.text = text

    def index(self, where):
        return '1.%d' % len(self.text) if where == 'insert' else '2.0'

    def get(self, start, end):
        return self.text

    def tag_remove(self, *_a):
        pass

    def tag_add(self, *_a):
        pass

    def delete(self, *_a):
        pass


class TestCommands(unittest.TestCase):
    """ step 4 (KOORDINATION>CORE-62 C1-C6): sending, disconnecting and the channel settings are commands """

    def _side(self, ch_id=2, channels=None, **vars_):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        root = SimpleNamespace(ui_client=FakeUiClient(channels if channels is not None else {2: {}}),
                               channel_index=ch_id, link_holder_var=_Var(vars_.pop('link_holder', 0)),
                               on_channel_status_change=mock.Mock(), main_win=SimpleNamespace(bell=mock.Mock()))
        side = SimpleNamespace(_root_class=root, _t2=mock.Mock(), _cliRemote=mock.Mock(),
                               **{'_%s_var' % k: _Var(v) for k, v in vars_.items()})
        side._ch_with_link = lambda: SideTabbedFrame._ch_with_link(side)
        return SideTabbedFrame, side, root.ui_client

    def test_channel_settings(self):
        cls, side, client = self._side(max_frame='4', pac_len=128, t2='900', t2_auto=0, cliRemote=0, link_holder=1)
        cls._set_max_frame(side)
        cls._set_pac_len(side, None)
        cls._set_t2(side, None)
        cls._chk_t2auto(side)
        side._t2_auto_var.set(1)
        cls._chk_t2auto(side)
        cls._chk_cliRemote(side)
        cls._chk_link_holder(side)
        self.assertEqual(client.calls, [
            ('chan.set_maxframe', {'ch_id': 2, 'max_frame': 4}),
            ('chan.set_paclen', {'ch_id': 2, 'pac_len': 128}),
            ('chan.set_t2', {'ch_id': 2, 'auto': False, 'ms': 900}),
            ('chan.set_t2', {'ch_id': 2, 'auto': False, 'ms': 900}),
            ('chan.set_t2', {'ch_id': 2, 'auto': True}),
            ('chan.cli_remote', {'ch_id': 2, 'on': False}),
            ('chan.linkholder', {'ch_id': 2, 'on': True}),
        ])
        side._root_class.on_channel_status_change.assert_called_once_with()

    def test_channel_settings_without_connection_send_nothing(self):
        cls, side, client = self._side(ch_id=3, max_frame='4', pac_len=128, t2='900', t2_auto=1, cliRemote=0)
        cls._set_max_frame(side)
        cls._set_pac_len(side, None)
        cls._set_t2(side, None)
        cls._chk_t2auto(side)
        cls._chk_link_holder(side)
        cls._chk_cliRemote(side)
        self.assertEqual(client.calls, [])
        self.assertTrue(side._cliRemote_var.get())                    # as before: switch shown on, disabled
        side._cliRemote.configure.assert_called_once_with(state='disabled')
        cls, side, client = self._side(ch_id=0, max_frame='4')        # channel 0 (monitor): nothing
        cls._set_max_frame(side)
        self.assertEqual(client.calls, [])

    def test_disconnect(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        from gui.guiMain import guiMain
        win = SimpleNamespace(ui_client=FakeUiClient({2: {}}), channel_index=2, main_win=None, _getTabStr=str)
        PoPT_GUI_Main.disco_conn(win)
        win.channel_index = 5
        PoPT_GUI_Main.disco_conn(win)                                  # no connection: nothing
        with mock.patch.object(guiMain.messagebox, 'askokcancel', side_effect=[False, True]):
            PoPT_GUI_Main.disco_all(win)
            PoPT_GUI_Main.disco_all(win)
        self.assertEqual(win.ui_client.calls, [('chan.disconnect', {'ch_id': 2}), ('chan.disconnect_all', {})])

    def test_disconnect_all_of_the_side_frame(self):
        from gui.guiMain.frames import guiMain_TabbedSideFrame as sf
        client = FakeUiClient()
        side = SimpleNamespace(_root_class=SimpleNamespace(ui_client=client, main_win=None), _getTabStr=str)
        with mock.patch.object(sf.messagebox, 'askokcancel', side_effect=[False, True]):
            sf.SideTabbedFrame._disco_all(side)
            sf.SideTabbedFrame._disco_all(side)
        self.assertEqual(client.calls, [('chan.disconnect_all', {})])

    def test_rx_echo(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        client = FakeUiClient()
        root = SimpleNamespace(ui_client=client, setting_rx_echo=_Var(1), set_rxEcho_icon=mock.Mock())
        SideTabbedFrame._set_rx_echo(SimpleNamespace(_root_class=root))
        self.assertEqual(client.calls, [('monitor.rx_echo', {'on': True})])
        root.set_rxEcho_icon.assert_called_once_with(1)

    def _pre(self, channels, ch_id, text, enc='CP437', ports=None):
        from gui.guiMain.frames.guiMain_PreTxtFrame import PreTxtFrame
        ch_vars = SimpleNamespace(input_win_index='')
        root = SimpleNamespace(ui_client=FakeUiClient(channels, ports=ports), channel_index=ch_id,
                               get_ch_var=lambda ch_index=0: ch_vars, stat_info_encoding_var=_Var(enc),
                               mon_port_var=_Var('0'), mon_to_add_var=_Var('md2abc'), mon_call_var=_Var('MD1XYZ'),
                               mon_poll_var=_Var(0), mon_cmd_var=_Var(1), mon_pid_var=_Var('F0>NoL3'))
        pre = SimpleNamespace(_gui_root=root, _inp_txt=_Text(text), _line_limit=mock.Mock())
        pre._send_UI = lambda: PreTxtFrame._send_UI(pre)
        pre._station = lambda ch: PreTxtFrame._station(pre, ch)       # PRIO 117
        return PreTxtFrame, pre, root.ui_client

    def test_send_text_to_the_station(self):
        cls, pre, client = self._pre({2: {}}, 2, 'hallo')
        cls.snd_text(pre)
        cls, pre2, client2 = self._pre({2: {'userdb': {'encoding': 'LATIN-1'}}}, 2, 'hallo')
        cls.snd_text(pre2)
        self.assertEqual(client.calls, [('chan.send', {'ch_id': 2, 'text': 'hallo', 'encoding': 'CP437',
                                                       'use_prp': True})])
        # with a UserDB entry its encoding wins: '' lets the core take it
        self.assertEqual(client2.calls, [('chan.send', {'ch_id': 2, 'text': 'hallo', 'encoding': '',
                                                        'use_prp': True})])
        cls, pre, client = self._pre({}, 2, 'hallo')                   # channel without connection: nothing
        cls.snd_text(pre)
        self.assertEqual(client.calls, [])

    def test_send_ui_frames_on_channel_0(self):
        cls, pre, client = self._pre({}, 0, 'cq', ports={0: {'name': 'MD-P0'}})
        cls.snd_text(pre)
        self.assertEqual(client.calls, [('ui.send', {'port_id': 0, 'own_call': 'MD1XYZ', 'dest': 'MD2ABC',
                                                     'text': 'cq', 'cmd': True, 'poll': False, 'pid': 0xF0})])
        cls, pre, client = self._pre({}, 0, 'cq', ports={1: {'name': 'MD-P1'}})   # port 0 not there
        cls.snd_text(pre)
        self.assertEqual(client.calls, [])

    def test_window_start_commands(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        client = FakeUiClient()
        win = mock.Mock()                           # the window's Tk variables and the rest of its settings
        win.ui_client = client
        win.setting_rx_echo = _Var(0)
        win.mon_port_on_vars = {}
        with mock.patch('gui.guiMain.guiMain.POPT_CFG') as cfg:
            cfg.load_guiPARM_main.return_value = {'gui_cfg_rx_echo': True}
            PoPT_GUI_Main._init_GUI_vars_fm_CFG(win)
        self.assertEqual(client.calls, [('monitor.rx_echo', {'on': True})])


class TestStateRows(unittest.TestCase):
    """ step 5: the side frame and the status bars read the state of a channel from the snapshots channel_states /
    channels and the query channel_detail (rows the core's own builders make, gui_fake_client.CoreRowsClient) """

    def conn(self, **kw):
        import time
        conn = SimpleNamespace(my_call_str='MD1XYZ', to_call_str='MD2ABC', l3_state_id=0, n2=0, parm_N2=20, vs=0,
                               vr=0, get_unACK_buff_len=0, parm_MaxFrame=3, parm_MaxFrameAuto=False, parm_PacLen=120,
                               modulo=8, t1=0, t3=0, _parm_T3=180, get_param_T2=0.7,
                               get_port_cfg={'parm_T2': 1500, 'parm_T2_auto': False},
                               RTT_Timer=SimpleNamespace(rtt_last=0.0, rtt_average=0.0), get_tx_buff_len=2048,
                               tx_byte_count=0, rx_byte_count=0, is_RNR=True, is_link=False, pipe=None, ft_obj=None,
                               cli=SimpleNamespace(sysop_priv=False, time_start=time.time() - 65, cli_name=''),
                               link_holder_on=True, cli_remote=False, user_db_ent=None, port_id=0)
        conn.__dict__.update(kw)
        return conn

    def side(self, conns):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        from gui_fake_client import CoreRowsClient
        root = mock.Mock(channel_index=2, link_holder_var=_Var(0))
        root.ui_client = CoreRowsClient(lambda: conns)
        root.get_ch_var.return_value = SimpleNamespace(t2speech=False, autoscroll=True)
        side = mock.Mock(_root_class=root, _ch_is_disc=True, _t2speech_var=_Var(False), _autoscroll_var=_Var(True),
                         **{'_%s_var' % k: _Var(None) for k in ('max_frame', 'pac_len', 'rnr', 'cliRemote', 'tx_buff',
                                                                't2', 't2_auto', 'tx_count', 'rx_count')})
        side._page_now.return_value = 'kanal'
        side.show_channel_checks.return_value = False
        return SideTabbedFrame, side, root

    def test_side_frame_shows_the_state_row(self):
        cls, side, root = self.side({2: self.conn()})
        self.assertTrue(cls.on_ch_stat_change(side))
        got = {k: getattr(side, '_%s_var' % k).get() for k in ('max_frame', 'pac_len', 'rnr', 'cliRemote', 'tx_buff',
                                                                 't2', 't2_auto')}
        self.assertEqual(got, {'max_frame': '3', 'pac_len': 120, 'rnr': True, 'cliRemote': False,
                               'tx_buff': 'TX-Buffer: ' + __import__('fnc.str_fnc', fromlist=['x']
                                                                     ).get_kb_str_fm_bytes(2048),
                               't2': '1500', 't2_auto': False})
        self.assertTrue(root.link_holder_var.get())
        self.assertFalse(side._ch_is_disc)

    def test_no_job_per_round(self):
        cls, side, root = self.side({2: self.conn()})
        for _ in range(4):
            cls.on_ch_stat_change(side)
        self.assertEqual({q[0] for q in root.ui_client.queries}, {'channel_states'})   # snapshot only

    def test_t2_field_shows_the_set_value_also_in_auto_mode(self):
        cls, side, root = self.side({2: self.conn(get_port_cfg={'parm_T2': 1500, 'parm_T2_auto': True})})
        cls.on_ch_stat_change(side)
        self.assertEqual((side._t2_var.get(), side._t2_auto_var.get()), ('1500', True))

    def test_rtt_page(self):
        import time
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        from gui_fake_client import CoreRowsClient
        conn = self.conn(RTT_Timer=SimpleNamespace(rtt_last=1.24, rtt_average=2.0, rtt_best=0.5, rtt_worst=3.0),
                         time_start=time.time() - 125, tx_byte_count=3000, rx_byte_count=0,
                         ft_obj=SimpleNamespace(dir='RX'))
        root = SimpleNamespace(ui_client=CoreRowsClient(lambda: {2: conn}), channel_index=2)
        names = ('status_label', 'rtt_best', 'rtt_worst', 'rtt_avg', 'rtt_last', 'conn_duration', 'tx_buff',
                 'tx_count', 'rx_count')
        side = SimpleNamespace(_root_class=root, _getTabStr=lambda k: 'Zeit',
                               **{'_%s_var' % k: _Var('') for k in names})
        SideTabbedFrame._update_rtt(side)
        got = {k: getattr(side, '_%s_var' % k).get() for k in names}
        self.assertEqual(got['status_label'], 'Receiving File')
        self.assertEqual([got[k] for k in ('rtt_best', 'rtt_worst', 'rtt_avg', 'rtt_last')],
                         ['Best: 0.5', 'Worst: 3.0', 'AVG: 2.0', 'Last: 1.2'])
        self.assertIn(got['conn_duration'], ('Zeit: 0:02:05', 'Zeit: 0:02:06'))
        conn.RTT_Timer.rtt_best = 999.0                     # none yet
        side._conn_duration_var.set('')
        SideTabbedFrame._update_rtt(side)
        self.assertEqual(side._rtt_best_var.get(), 'Best: -1')

    def test_station_typ_and_encoding_are_commands(self):
        from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
        from gui_fake_client import CoreRowsClient
        conns = {2: self.conn(user_db_ent=SimpleNamespace(Name='', QTH='', LOC='', Distance=0, TYP='', Software='',
                                                          Encoding='UTF-8'))}
        root = SimpleNamespace(ui_client=CoreRowsClient(lambda: conns), channel_index=2)
        bar = SimpleNamespace(_gui_root=root, _stat_info_typ_var=_Var('BBS'), _stat_info_encoding_var=_Var('CP437'))
        bar._station_with_entry = lambda: ConnStatusBar._station_with_entry(bar)
        ConnStatusBar._set_stat_typ(bar)
        ConnStatusBar._change_txt_encoding(bar)
        ConnStatusBar._change_txt_encoding(bar, enc='LATIN-1')
        # R83-1 B6: the charset choice goes to the running connection (chan.set_encoding, the core keeps it in the
        # UserDB entry as before); 'gen' is the client's channel generation, not part of the choice
        calls = [(name, {k: v for k, v in args.items() if k != 'gen'}) for name, args in root.ui_client.calls]
        self.assertEqual(calls, [('userdb.set_typ', {'call': 'MD2ABC', 'typ': 'BBS'}),
                                 ('chan.set_encoding', {'ch_id': 2, 'encoding': 'CP437'}),
                                 ('chan.set_encoding', {'ch_id': 2, 'encoding': 'LATIN-1'})])
        conns[2].user_db_ent = None                         # no UserDB entry: nothing, as before
        ConnStatusBar._set_stat_typ(bar)
        self.assertEqual(len(root.ui_client.calls), 3)
        conns.clear()                                       # no connection: the fields show the neutral value
        ConnStatusBar._set_stat_typ(bar)
        ConnStatusBar._change_txt_encoding(bar)
        self.assertEqual((bar._stat_info_typ_var.get(), bar._stat_info_encoding_var.get()), ('-----', 'UTF-8'))

    def test_side_frame_without_connection(self):
        cls, side, root = self.side({})
        side._ch_is_disc = False
        self.assertTrue(cls.on_ch_stat_change(side))
        self.assertTrue(side._ch_is_disc)
        self.assertEqual(side._tx_buff_var.get(), 'TX-Buffer: --- kb')

    def test_connection_timer_from_the_channels_snapshot(self):
        from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
        from gui_fake_client import CoreRowsClient
        conns = {2: self.conn()}
        bar = SimpleNamespace(_gui_root=SimpleNamespace(ui_client=CoreRowsClient(lambda: conns), channel_index=2),
                              _stat_info_timer_var=_Var('--:--:--'))
        ConnStatusBar.update_stat_info_conn_timer(bar)
        self.assertIn(bar._stat_info_timer_var.get(), ('0:01:05', '0:01:06'))      # a slow host: one second more
        conns.clear()
        ConnStatusBar.update_stat_info_conn_timer(bar)
        self.assertEqual(bar._stat_info_timer_var.get(), '--:--:--')

    def test_upper_status_bar_from_the_state_row(self):
        from gui.guiMain.frames.guiMain_AX25StatusFrame import AX25StatusFrame
        from gui_fake_client import CoreRowsClient
        import time
        conn = self.conn(vs=2, vr=5, n2=3, get_unACK_buff_len=1, t1=time.time() + 30.9, t3=time.time() + 100.9)
        root = SimpleNamespace(ui_client=CoreRowsClient(lambda: {2: conn}), channel_index=2)   # no get_conn
        names = ('name', 'status', 'unack', 'vs', 'n2', 't1', 't2', 'rtt', 't3')
        bar = mock.Mock(_gui_root=root, details_enabled=False, _status_text_tab={},
                        _get_colorMap=lambda: ('#000000', '#d9d9d9'),
                        **{'_status_%s_var' % k: _Var('') for k in names})
        self.assertTrue(AX25StatusFrame.update_status_bar(bar))
        got = {k: getattr(bar, '_status_%s_var' % k).get() for k in names}
        self.assertEqual(got, {'name': 'MD1XYZ', 'status': '', 'unack': ' nACK: 1 ', 'vs': 'VS/VR: 2/5',
                               'n2': 'N2: 3', 't1': 'T1: 30', 't2': 'T2: 700', 'rtt': 'RTT: 0.0/0.0',
                               't3': 'T3: 100'})

    def test_priv_click(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main

        class _Priv(FakeUiClient):
            priv = None

            def query(self, name, /, **args):
                if name == 'chan_priv':
                    self.queries.append((name, args))
                    return self.priv
                return super().query(name, **args)

        client = _Priv({2: {}})
        win = SimpleNamespace(ui_client=client, channel_index=2, toplevel_manager=mock.Mock())
        PoPT_GUI_Main.do_priv(win)                                      # no UserDB entry: nothing
        client.priv = {'to_call': 'MD2ABC', 'sys_pw': '', 'attempts': 1, 'fill': 80, 'login_cmd': 'SYS'}
        PoPT_GUI_Main.do_priv(win)                                      # no password: the Priv window
        win.toplevel_manager.open_settings_window.assert_called_once_with('priv_win')
        client.priv = dict(client.priv, sys_pw='geheim-test')
        PoPT_GUI_Main.do_priv(win)
        self.assertEqual(client.calls, [('chan.priv_login', {'ch_id': 2, 'sys_pw': 'geheim-test', 'attempts': 1,
                                                             'fill': 80, 'login_cmd': 'SYS'})])
        win.channel_index = 0
        PoPT_GUI_Main.do_priv(win)
        self.assertEqual(len(client.queries), 3)

    def test_dw_monitor_port_of_the_channel(self):
        from gui.guiMain.frames.guiMain_DwMonitor import DwMonitorHost
        conns = {2: self.conn(port_id=4)}
        from gui_fake_client import CoreRowsClient
        pane = SimpleNamespace(_gui=SimpleNamespace(ui_client=CoreRowsClient(lambda: conns), channel_index=2))
        self.assertEqual(DwMonitorHost._current_port(pane), 4)
        pane._gui.channel_index = 3
        self.assertIsNone(DwMonitorHost._current_port(pane))

class TestMonitorPortTags(unittest.TestCase):
    """ order 3 step 11: the monitor's port colours for the ports of the snapshot ports """

    def test_tags_per_port_of_the_snapshot(self):
        from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
        from gui_fake_client import CoreRowsClient
        cfgs = {1: {'parm_PortTyp': 'KISSSER', 'parm_mon_clr_tx': '#111111'}, 3: {'parm_PortTyp': 'AXIP'}}
        ports = {pid: SimpleNamespace(portname=f'P{pid}', _port_cfg=c) for pid, c in cfgs.items()}
        client = CoreRowsClient(dict, port_manager=SimpleNamespace(ax25_ports=ports),
                                api=SimpleNamespace(get_stat_calls_fm_port=lambda _p: []))
        frame = SimpleNamespace(mon_txt=mock.Mock(), _gui_root=SimpleNamespace(ui_client=client),
                                set_category_tags=lambda: None)
        with mock.patch('gui.guiMain.frames.guiMain_MonFrame.POPT_CFG.get_port_CFG_fm_id',
                        side_effect=lambda pid: cfgs.get(pid, {})):
            MonitorFrame.set_tags(frame)
        tags = [c.args[0] for c in frame.mon_txt.tag_config.call_args_list]
        self.assertEqual(tags[:4], ['tx1', 'rx1', 'tx3', 'rx3'])
        frame._gui_root = SimpleNamespace()                         # no client: no port tags, no error
        frame.mon_txt.reset_mock()
        MonitorFrame.set_tags(frame)
        self.assertNotIn('tx1', [c.args[0] for c in frame.mon_txt.tag_config.call_args_list])

    def test_tags_again_after_set_gui(self):
        """ the monitor is built before set_gui, which builds the snapshots: its port tags once more after it """
        import inspect
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain.PoPT_GUI_Main)
        self.assertLess(src.index('self.core_boot.attach(self)'), src.index('self.monFrame.set_tags()'))


class TestFtInfo(unittest.TestCase):
    """ order 3: the file transfer lines of the side frame from channel_states (ft_dir) and channel_detail (ft
    rows, last_tx) - the same text as from the transfer object before """

    def gui(self, conns):
        import datetime as dt
        from gui.guiMain.guiMain import PoPT_GUI_Main
        from gui_fake_client import CoreRowsClient
        var = lambda: mock.Mock(get=mock.Mock(return_value=''))         # noqa: E731
        g = SimpleNamespace(channel_index=2, ui_client=CoreRowsClient(lambda: conns),
                            ft_duration_var=var(), ft_progress_var=var(), ft_size_var=var(), ft_bps_var=var(),
                            ft_next_tx_var=var(), tabbed_sideFrame=SimpleNamespace(ft_progress={}),
                            tabbed_sideFrame2=SimpleNamespace(ft_progress={}))
        g._ft_running_row = lambda: PoPT_GUI_Main._ft_running_row(g)
        PoPT_GUI_Main.update_ft_info(g)
        self.dt = dt
        return g

    def test_running_transfer(self):
        dt = __import__('datetime')
        now = time.time()
        ft = SimpleNamespace(dir='TX', raw_data_len=20480, time_start=now - 65, param_wait=30, last_tx=now + 12.2,
                             param_filename='a.txt', param_protocol='AutoBin', ft_tx_buf=b'',
                             get_ft_infos=lambda: (50.0, 20480, 10240, dt.timedelta(seconds=65),
                                                   dt.timedelta(seconds=65), 157.5))
        conn = SimpleNamespace(ch_index=2, ft_obj=ft, ft_queue=[], my_call_str='MD1XYZ', to_call_str='MD2ABC')
        g = self.gui({2: conn})
        self.assertEqual(g.ft_progress_var.set.call_args.args[0], '50.0 %')
        self.assertEqual(g.ft_size_var.set.call_args.args[0], 'Size: 10.00 kb / 20.00 kb')
        self.assertEqual(g.ft_duration_var.set.call_args.args[0], 'Time: 00:01:05 / 00:01:05')
        from fnc.str_fnc import format_number
        self.assertEqual(g.ft_bps_var.set.call_args.args[0], f'BPS: {format_number(157.5)}')     # as before
        self.assertIn(g.ft_next_tx_var.set.call_args.args[0], ('TX in: 12 s', 'TX in: 11 s'))
        self.assertEqual(g.tabbed_sideFrame.ft_progress['value'], 50.0)

    def test_no_transfer_no_detail_query(self):
        conn = SimpleNamespace(ch_index=2, ft_obj=None, ft_queue=[], my_call_str='MD1XYZ', to_call_str='MD2ABC')
        g = self.gui({2: conn})
        self.assertEqual(g.ft_next_tx_var.set.call_args.args[0], 'TX in: --- s')
        self.assertNotIn('channel_detail', [q for q, _a in g.ui_client.queries])


class TestPrivWindow(unittest.TestCase):
    """ the Priv window: chan_priv fills it, OK is the command chan.priv_login (store, with a password log in) """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def win(self, conns):
        from gui.guiPriv import PrivilegWin
        from gui_fake_client import CoreRowsClient
        main = SimpleNamespace(channel_index=2, ui_client=CoreRowsClient(lambda: conns, run_commands=True),
                               main_win=self.root, style=None, style_name='default',
                               toplevel_manager=SimpleNamespace(settings_win=None),
                               get_PH_mainGUI=lambda: self.fail('direct read'))
        w = PrivilegWin(main)
        self.addCleanup(lambda: w.winfo_exists() and w.destroy())
        return w, main

    def test_fill_and_ok(self):
        ent = SimpleNamespace(sys_pw='geheim', sys_pw_parm=[3, 40, 'PRIV'])
        cli = SimpleNamespace(start_baycom_login=mock.Mock())
        conn = SimpleNamespace(ch_index=2, to_call_str='MD2ABC', user_db_ent=ent, cli=cli)
        w, main = self.win({2: conn})
        self.assertEqual((w.fake_attempts_var.get(), w.fill_char_var.get(), w.login_cmd_var.get()),
                         ('3', '40', 'PRIV'))
        w.fake_attempts_var.set('4')
        w.ok_btn_cmd()
        self.assertEqual((ent.sys_pw, ent.sys_pw_parm), ('geheim', [4, 40, 'PRIV']))
        cli.start_baycom_login.assert_called_once_with()
        self.assertEqual(main.ui_client.calls[-1][0], 'chan.priv_login')

    def test_no_connection_disabled(self):
        w, main = self.win({})
        w.ok_btn_cmd()
        self.assertEqual(main.ui_client.calls, [])


class TestUserDbChannelEntry(unittest.TestCase):
    """ UserDB window: the entry of the channel's station comes from the snapshot channels (to_call), looked up
    like the core does it (the call, else its base call) """

    def pick(self, conns, db):
        from gui.UserDB.guiUserDB import UserDB
        from gui_fake_client import CoreRowsClient
        root = SimpleNamespace(channel_index=2, ui_client=CoreRowsClient(lambda: conns),
                               get_conn=lambda *_a: self.fail('direct read'))
        win = SimpleNamespace(_root_win=root, _user_db=SimpleNamespace(keys=db.keys, get_entry=db.get), current_ent=None, shown=[])
        win._set_var_to_ent = lambda: win.shown.append(win.current_ent)
        win._select_entry_fm_key = lambda key: UserDB._select_entry_fm_key(win, key)
        UserDB._select_entry_fm_ch_id(win)
        return win.shown

    def test_entry_of_the_station(self):
        conn = SimpleNamespace(ch_index=2, my_call_str='MD1USR', to_call_str='MD2ABC-7')
        self.assertEqual(self.pick({2: conn}, {'MD2ABC': 'base'}), ['base'])
        self.assertEqual(self.pick({2: conn}, {'MD2ABC-7': 'exact', 'MD2ABC': 'base'}), ['exact'])

    def test_no_connection_keeps_the_entry(self):
        self.assertEqual(self.pick({}, {'MD2ABC': 'base'}), [])


class TestGuard(unittest.TestCase):
    def test_no_config_write_left_in_the_main_window(self):
        import tests.test_ui_port_arch_s2 as guard
        found = guard.scan()
        writes = {f: c['POPT_CFG_write'] for f, c in found.items()
                  if f.startswith('gui/guiMain/') and c.get('POPT_CFG_write')}
        # left: the last resort for a window without UI client (else core.save_declined), in core_boot since
        # KOORDINATION>GUI-181 - the one place of the window with the live core
        self.assertEqual(writes, {'gui/guiMain/core_boot.py': 1})


if __name__ == '__main__':
    unittest.main()
