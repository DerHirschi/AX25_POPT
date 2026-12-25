"""Fern-GUI S2 (KOORDINATION>GUI-177): the main window's monitor parts and its start over the specialists' names -
the tree's km and DX icon (userdb.distance of DEV-UserDB, snapshot mh_recent), the monitor's start lines (snapshot
ports, after set_gui), the User-DB start notice (userdb.state in the first tasker round), the WX window's refresh
(aprs.state wx_version), the status bar's planner field (sched.next), the manual forward (bbs.state). Through the
real area modules on a stand-in core. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order: avoids circular imports)
import datetime
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from tkinter import ttk
from unittest import mock

import UserDB.userdb_ui_port  # noqa: F401  (registers userdb.*)
import core.ui_port.mh_port  # noqa: F401  (registers mh_recent)
from core.ui_port import LocalClient
from gui.guiMain import guiMain
from gui.guiMain.frames import guiMain_MonTreeFrame as mt
from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from test_ui_port_s2_facade import fake_core, tasker_round


class MH:
    def __init__(self, heard, dx):
        self.heard, self.dx = heard, set(dx)

    def output_sort_entr(self, n):
        return [SimpleNamespace(own_call=c, last_seen=datetime.datetime(2026, 12, 24, 20, 0), distance=-1,
                                port='AXIP', port_id=1, pac_n=1, route=[]) for c in self.heard[:n]]

    def is_dx_alarm_f_call(self, call):
        return call in self.dx


class UDB:
    def __init__(self, km, blocked=False):
        self.km, self.save_blocked = km, blocked

    def get_entry(self, call, add_new=False):
        return SimpleNamespace(Distance=self.km[call]) if call in self.km else None


class World:
    def __init__(self, test, km=None, heard=(), dx=(), blocked=False):
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.ui_jobs._ensure_worker = lambda *_a: None
        self.core.get_userDB = lambda: UDB(km or {}, blocked)
        self.core.get_mh = lambda: MH(list(heard), dx)
        self.client = LocalClient(self.core, role='admin')
        test.addCleanup(self.client.close)
        tasker_round(self.core)
        self.root = SimpleNamespace(ui_client=self.client, get_PH_mainGUI=mock.Mock(side_effect=AssertionError))


class TestBatchLookups(unittest.TestCase):
    def test_distances_and_dx_from_the_names(self):
        world = World(self, km={'MD2XYZ': 123.456, 'MD3XYZ': 0}, heard=['MD2XYZ', 'MD4XYZ'], dx=['MD2XYZ'])
        dist, dx = mt.batch_lookups(world.root, ['md2xyz', 'MD3XYZ', 'MD5XYZ', 'MD2XYZ', ''])
        self.assertEqual(dist, {'MD2XYZ': 123.5, 'MD3XYZ': None, 'MD5XYZ': None})
        self.assertEqual(dx, {'MD2XYZ'})

    def test_many_calls_in_parts(self):
        calls = [f'MD{i % 10}X{i:03d}' for i in range(450)]
        with mock.patch.object(mt, 'core_query', return_value={}) as ask, \
                mock.patch.object(mt, 'snapshot', return_value=None):
            self.assertEqual(mt.batch_lookups(None, calls), ({}, set()))
        self.assertEqual([len(c[1]['calls']) for c in ask.call_args_list], [200, 200, 50])

    def test_no_client_no_km_no_dx(self):
        self.assertEqual(mt.batch_lookups(SimpleNamespace(ui_client=None), ['MD2XYZ']), ({}, set()))


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)


class Icons(dict):
    def __init__(self, image):
        super().__init__()
        self.image, self.asked = image, []

    def get(self, key, _default=None):
        self.asked.append(key)
        return self.image


class TestMonitorTree(TkCase):
    def test_km_and_dx_icon_in_the_rows(self):
        world = World(self, km={'MD2XYZ': 42.0}, heard=['MD2XYZ'], dx=['MD2XYZ'])
        icons = Icons(tk.PhotoImage(master=self.tk, width=2, height=2))
        world.root.guiIcon = SimpleNamespace(rx_tx_icons=icons)
        tree = ttk.Treeview(self.tk, columns=tuple(range(11)))
        fake = SimpleNamespace(_mon_tree=tree, _gui_root=world.root, _mon_tree_port_filter_var=tk.StringVar(value=''),
                               _mon_tree_fm_call_filter_var=tk.StringVar(value=''),
                               _mon_tree_to_call_filter_var=tk.StringVar(value=''))
        conf = dict(port=1, from_call_str='MD2XYZ', to_call_str='MD3XYZ', rx_time=datetime.datetime(2026, 12, 24),
                    payload=b'hi', ctl_flag='UI', pid_flag='F0', tx=False)
        with mock.patch.object(mt.POPT_CFG, 'get_block_list', return_value={}), \
                mock.patch.object(mt.POPT_CFG, 'get_stat_CFG_fm_call', return_value=None):
            mt.MonitorTreeFrame.monitor_tree_update_task(fake, [conf])
        values = tree.item(tree.get_children()[0], 'values')
        self.assertEqual((values[2], values[3]), ('MD2XYZ(42.0km)', 'MD3XYZ'))
        self.assertEqual(icons.asked, ['rx-dx'])


class TestStartLines(unittest.TestCase):
    def test_ports_from_the_snapshot(self):
        world = World(self)
        world.core.port_manager.ax25_ports[2] = SimpleNamespace(portname='KISS', port_typ='KISSSER',
                                                                device_is_running=False,
                                                                device_status=lambda: {'state': 'reconnecting',
                                                                                       'retries': 2})
        world.core.ui_snapshots.mark_dirty()
        tasker_round(world.core)
        lines = []
        mon = SimpleNamespace(_gui_root=world.root, sysMsg_to_monitor_task=lines.append, _getTabStr=lambda k: k)
        cfg = {'parm_PortName': 'P', 'parm_PortTyp': 'T', 'parm_PortParm': ('x', 1)}
        pcfg = mock.Mock()                  # S2 rest (R57): the config of the core over the window's mirror
        pcfg.get_stat_CFG_keys.return_value = []
        pcfg.get_port_CFG_fm_id.return_value = cfg
        with mock.patch('gui.guiMain.frames.guiMain_MonFrame.mirror_of',
                        lambda owner: pcfg if owner is world.root else None):
            MonitorFrame.monitor_start_msg(mon)
        ports = [line for line in lines if line.startswith('Info: Port') and 'Parameter' not in line]
        self.assertEqual(ports, ['Info: Port 1: P - T mon_start_msg3',
                                 'Info: Port 2: P - T t2e_dev_state_reconnecting'])


class TestUserDbNotice(unittest.TestCase):
    def notice(self, blocked):
        world = World(self, blocked=blocked)
        gui = guiMain.PoPT_GUI_Main.__new__(guiMain.PoPT_GUI_Main)
        gui.ui_client = world.client
        with mock.patch('gui.UserDB.userdb_notice.show_startup_notice', return_value=blocked) as show:
            self.assertEqual(gui._userdb_start_notice(), blocked)
        return show.call_args[0][1].save_blocked

    def test_blocked_shown(self):
        self.assertIs(self.notice(True), True)

    def test_not_blocked(self):
        self.assertIs(self.notice(False), False)

    def test_asked_after_set_gui_in_a_tasker_round(self):
        import inspect
        src = inspect.getsource(guiMain.PoPT_GUI_Main._init_and_run)
        self.assertLess(src.index('self.core_boot.attach(self)'), src.index('self.monFrame.monitor_start_msg()'))
        self.assertIn('add_tasker_q(self._userdb_start_notice', src)
        self.assertNotIn('get_userDB', src)


class TestWxWindow(unittest.TestCase):
    """ new weather data: the WX window's table again when aprs.state wx_version goes up (no AIS object) """
    def test_follows_wx_version(self):
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        tm = ToplevelManager.__new__(ToplevelManager)
        tm._gui_root = SimpleNamespace(get_PH_mainGUI=mock.Mock(side_effect=AssertionError('direct core access')))
        tm._wx_version, tm.wx_window = None, mock.Mock()
        answers = [None, {'available': False, 'wx_version': 0}, {'available': True, 'wx_version': 3},
                   {'available': True, 'wx_version': 3}, {'available': True, 'wx_version': 4}]
        with mock.patch('gui.guiMain.guiMain_ToplevelManager.snapshot', side_effect=answers) as asked:
            for _ in answers:
                tm._aprs_wx_tree_task()
        self.assertEqual(tm.wx_window.update_tree_data.call_count, 2)       # 3 and 4
        self.assertEqual({c[0][1] for c in asked.call_args_list}, {'aprs.state'})
        tm.wx_window = None                                                 # closed: the version still counts
        with mock.patch('gui.guiMain.guiMain_ToplevelManager.snapshot', return_value={'available': True,
                                                                               'wx_version': 5}):
            tm._aprs_wx_tree_task()
        self.assertEqual(tm._wx_version, 5)


class TestWiring(unittest.TestCase):
    def test_status_bar_and_manager_without_core(self):
        import inspect
        from gui.guiMain.frames import guiMain_ConnStatusFrame as bar
        from gui.guiMain import guiMain_ToplevelManager as tlm, guiMain_Utilities as gu
        self.assertIn("snapshot(self._gui_root, 'sched.next')", inspect.getsource(bar.ConnStatusBar.update_next))
        for cls in (bar.ConnStatusBar, tlm.ToplevelManager, gu.GuiUtilities):
            self.assertNotIn('_popt_handler', inspect.getsource(cls), cls.__name__)


if __name__ == '__main__':
    unittest.main()
