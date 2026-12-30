import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R56 (KOORDINATION>CONFIG-76): settings pages without direct core access - what they read and send goes over the
facade (gui/settings/core_link.py). The core's own handlers run on fake parts (gui_fake_client.CoreRowsClient);
each case has its counter-check without a client. Tk only for the link holder window. Inventions only (MD<n>xxx).
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import schedule.beacon_ui_port  # noqa: F401  (registers beacon.reinit)
from gui.settings import core_link
from gui_fake_client import CoreRowsClient
from tests.display_ok import display_ok


def ports_manager(*port_ids, virtual=()):
    return SimpleNamespace(ax25_ports={pid: SimpleNamespace(port_id=pid, is_virtual_port=pid in virtual)
                                       for pid in port_ids})


class CoreLinkTest(unittest.TestCase):
    def test_owner_is_the_window_with_a_client_else_its_main_window(self):
        client = CoreRowsClient(dict)
        main = SimpleNamespace(ui_client=client)
        settings_win = SimpleNamespace(get_root_gui=lambda: main)
        self.assertIs(core_link.owner_of(settings_win), main)
        self.assertIs(core_link.owner_of(main), main)
        self.assertTrue(core_link.connected(settings_win))
        self.assertFalse(core_link.connected(SimpleNamespace()))           # counter-check
        self.assertFalse(core_link.connected(None))

    def test_without_client_nothing_is_sent(self):
        win = SimpleNamespace()
        self.assertEqual(core_link.call(win, 'beacon.reinit'), 0)
        self.assertEqual(core_link.call_then(win, 'beacon.reinit', lambda ok, error: None), 0)
        self.assertIsNone(core_link.query(win, 'ports'))
        self.assertIsNone(core_link.snapshot(None, 'ports'))


class LocalSourceTest(unittest.TestCase):
    """ the port page's source: the running port from settings.port_live, never the core handler """

    def _src(self, client):
        import cfg.settings_ui_port  # noqa: F401  (registers settings.*)
        from gui.settings.cfg_source import LocalCfgSource
        return LocalCfgSource(SimpleNamespace(ui_client=client) if client else SimpleNamespace())

    def test_live_port_from_the_core(self):
        from test_settings_ui_port import FakePort
        pm = ports_manager(1)
        pm.ax25_ports[2] = FakePort()
        pm.get_multi_ch_master_ports = lambda: {1: object()}
        pm.get_dualPort_primary_PH = lambda pid: SimpleNamespace(port_id=1) if pid == 2 else None
        client = CoreRowsClient(dict, port_manager=pm, get_mcast_server=lambda: None)
        src = self._src(client)
        port = src.port_obj(2)
        self.assertEqual((port.device_is_running, port.device_state, port.device_status()['retries']),
                         (False, 'reconnecting', 3))
        from gui.settings.port_settings import agw_model, device_model, mesh_model, model, tnc2emu_model
        self.assertEqual(model.port_state(port), ('wait', 't2e_dev_state_reconnecting'))
        self.assertEqual(model.port_state_args(port), (4,))
        self.assertEqual(tnc2emu_model.live_device(port), ('/dev/pts/7', ''))
        self.assertEqual(device_model.probe_text(port), 'KISS TNC-X 1.2')
        self.assertEqual(agw_model.port_missing(port), (2, 1))
        self.assertEqual(mesh_model.status_values(port), ('up', '!a1b2', 3, 3, 0, 0))
        self.assertEqual((src.multi_ch_master_ids(), src.dual_primary_of(2), src.mcast_port_id()), ([1], 1, None))
        self.assertIsNone(src.port_obj(5))                                  # not running
        self.assertEqual(client.queries[0], ('settings.port_live', {'port_id': 2}))

    def test_without_core(self):
        """ counter-check: no client - no running port, no masters, the page still opens """
        src = self._src(None)
        self.assertIsNone(src.port_obj(1))
        self.assertEqual((src.multi_ch_master_ids(), src.dual_primary_of(1), src.mcast_port_id()), ([], None, None))
        from gui.settings.port_settings import mesh_model, model
        self.assertEqual(model.port_state(None), ('down', 'pset_state_not_init'))
        self.assertIsNone(mesh_model.status_values(live_port_without_mesh()))


def live_port_without_mesh():
    from gui.settings.cfg_source import LivePort
    return LivePort({'exists': True, 'running': True})


class BeaconTest(unittest.TestCase):
    def _page(self, client):
        from gui.settings.guiBeaconSettings import BeaconSettings
        page = SimpleNamespace(is_remote=False, _main_win=SimpleNamespace(ui_client=client) if client else None,
                               _src=None, _tasks=[])
        return BeaconSettings, page

    def test_port_choice_from_the_ports_snapshot(self):
        client = CoreRowsClient(dict, port_manager=ports_manager(0, 1, 3, virtual=(1,)))
        cls, page = self._page(client)
        self.assertEqual(cls.port_options(page), [0, 3])                    # Telnet & Co. have no radio
        self.assertIn(('ports', {}), client.queries)

    def test_port_choice_without_core_from_the_config(self):
        cls, page = self._page(None)
        cfgs = {0: {'parm_PortTyp': 'KISSSER'}, 1: {'parm_PortTyp': 'TELNET'}, 2: {'parm_PortTyp': 'AXIP'}}
        with patch('gui.settings.guiBeaconSettings.POPT_CFG') as cfg:
            cfg.get_port_CFGs.return_value = cfgs
            self.assertEqual(cls.port_options(page), [0, 2])

    def test_reinit_over_the_facade(self):
        seen = []
        client = CoreRowsClient(dict, run_commands=True, reinit_beacon_task=lambda: seen.append(1))
        cls, page = self._page(client)
        cls._re_init_beacons(page)
        self.assertEqual(client.calls, [('beacon.reinit', {})])
        self.assertEqual(seen, [1])
        cls, page = self._page(None)                                        # counter-check: no client
        cls._re_init_beacons(page)
        self.assertEqual(seen, [1])


class GeneralTest(unittest.TestCase):
    def test_autosave_over_the_facade(self):
        from gui.settings.guiGeneralSettings import GeneralSettings
        seen = []
        client = CoreRowsClient(dict, run_commands=True, api=SimpleNamespace(set_autosave_param=lambda: seen.append(1)))
        GeneralSettings._apply_autosave(SimpleNamespace(_root_win=SimpleNamespace(ui_client=client)))
        self.assertEqual(client.calls, [('core.autosave_reinit', {})])
        self.assertEqual(seen, [1])
        GeneralSettings._apply_autosave(SimpleNamespace(_root_win=SimpleNamespace()))       # counter-check
        self.assertEqual(seen, [1])


if __name__ == '__main__':
    unittest.main()


class StationDeleteTest(unittest.TestCase):
    """ R56: a saved station is deleted by the core (stat.delete); its tab goes once the core answered """
    def setUp(self):
        import core.ui_port.settings_port  # noqa: F401  (registers stat.delete)
        from cfg.popt_config import POPT_CFG
        import gui.settings.guiStationSettings as gss
        from settings_fake import settings_owner
        self.gss = gss
        self.deleted = []
        for p in (patch.object(gss, 'AskMsg', lambda **k: True),
                  patch.object(gss.messagebox, 'showwarning'),
                  patch.object(POPT_CFG, 'get_stat_CFGs', return_value={'MD2ABC': {}}),
                  patch.object(POPT_CFG, 'del_stat_CFG_fm_call', side_effect=lambda call: self.deleted.append(call)
                               or True)):
            p.start()
            self.addCleanup(p.stop)
        self.owner = settings_owner()
        self.forgotten = []

    def win(self, call):
        tabs = [SimpleNamespace(call_var=SimpleNamespace(get=lambda: 'MD1XYZ'), own_tab='t0'),
                SimpleNamespace(call_var=SimpleNamespace(get=lambda: call), own_tab='t1')]
        win = SimpleNamespace(_tab_list=tabs, _getTabStr=lambda k: k, ui_client=self.owner.ui_client,
                              ui_collector=self.owner.ui_collector,
                              _tabControl=SimpleNamespace(index=lambda what: 1, forget=self.forgotten.append))
        win._get_config = lambda: self.gss.StationSettingsWin._get_config(win)
        win._station_deleted = lambda tab, ok, error: self.gss.StationSettingsWin._station_deleted(win, tab, ok, error)
        self.gss.StationSettingsWin._del_station_btn(win)
        return win

    def test_saved_station_over_the_core(self):
        from settings_fake import answer_jobs
        win = self.win('MD2ABC')
        self.assertEqual(self.owner.ui_client.calls, [('stat.delete', {'call': 'MD2ABC'})])
        self.assertEqual(self.deleted, ['MD2ABC'])              # the core's handler ran
        self.assertEqual(len(win._tab_list), 2)                 # the tab waits for the answer
        answer_jobs(self.owner)
        self.assertEqual(([t.own_tab for t in win._tab_list], self.forgotten), (['t0'], ['t1']))
        self.gss.messagebox.showwarning.assert_called_once()

    def test_refused_keeps_the_tab(self):
        """ counter-check: the core refused - tab stays, logged """
        from settings_fake import answer_jobs
        win = self.win('MD2ABC')
        with self.assertLogs('PoPT', 'ERROR'):
            answer_jobs(self.owner, ok=False, error='MD2ABC: no such station')
        self.assertEqual((len(win._tab_list), self.forgotten), (2, []))

    def test_unsaved_station_only_its_tab(self):
        win = self.win('MD3NEW')
        self.assertEqual(self.owner.ui_client.calls, [])
        self.assertEqual(([t.own_tab for t in win._tab_list], self.deleted), (['t0'], []))


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class LinkholderTest(unittest.TestCase):
    """ R56: the link holder window reads the channel's state row and sets it with chan.linkholder """
    def setUp(self):
        import tkinter as tk
        try:
            self.tk = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)
        self.conn = SimpleNamespace(link_holder_on=False, link_holder_text='hold\rline 2', link_holder_interval=15,
                                    link_holder_timer=0)
        self.root = SimpleNamespace(main_win=self.tk, toplevel_manager=SimpleNamespace(), style=None,
                                    style_name='default', channel_index=1, link_holder_var=tk.BooleanVar(self.tk),
                                    ui_client=CoreRowsClient(lambda: {1: self.conn}, run_commands=True))

    def test_reads_and_sets_the_channel(self):
        from gui.settings.guiLinkholderSettings import LinkHolderSettings
        win = LinkHolderSettings(self.root)
        self.assertEqual(win.text.get('1.0', 'end')[:-1], 'hold\nline 2')
        self.assertEqual((win.intervall_var.get(), win.l_holder_chk_var.get()), (15, False))
        win.l_holder_chk_var.set(True)
        win.intervall_var.set(20)
        win.ok_btn_cmd()
        # R78 F2 (fad241fe0): it goes with the connection reference of the channel shown (uid / gen, P151)
        from gui.guiMain import ui_access
        ref = ui_access.conn_ref(self.root, 1)
        self.assertTrue(ref)
        self.assertEqual(self.root.ui_client.calls, [('chan.linkholder', dict(
            {'ch_id': 1, 'on': True, 'interval_min': 20, 'text': 'hold\nline 2'}, **ref))])
        self.assertEqual((self.conn.link_holder_on, self.conn.link_holder_interval, self.conn.link_holder_text),
                         (True, 20, 'hold\rline 2'))
        self.assertTrue(self.root.link_holder_var.get())

    def test_no_channel_nothing_sent(self):
        """ counter-check: channel 0 (monitor) - the fields are locked, OK sends nothing """
        from gui.settings.guiLinkholderSettings import LinkHolderSettings
        self.root.channel_index = 0
        win = LinkHolderSettings(self.root)
        self.assertEqual(str(win.text.cget('state')), 'disabled')
        win.ok_btn_cmd()
        self.assertEqual(self.root.ui_client.calls, [])


class McastLinkTest(unittest.TestCase):
    """ R56: the MCast settings window's view of the server (gui/settings/mcast_link.py) """
    def setUp(self):
        from mcast_fake import settings_owner
        cfgs = {'mcast_default_ch': 0, 'mcast_ch_conf': {0: {'ch_id': 0, 'ch_members': ['MD2ABC']}},
                'mcast_axip_list': {'MD2ABC': ('192.0.2.10', 10093)}}
        self.srv = SimpleNamespace(get_mcast_cfgs=lambda: cfgs, get_mcast_port_id=lambda: 3,
                                   get_mcast_timeout_list=lambda: {'MD2ABC': 5.0}, is_fixed=lambda c: c == 'MD2ABC',
                                   get_member_channel=lambda c: 0 if c == 'MD2ABC' else None,
                                   del_member=lambda member_call: cfgs['mcast_ch_conf'][0]['ch_members'].remove(
                                       member_call) or True)
        self.owner = settings_owner(self.srv)

    def test_reads_and_changes(self):
        from gui.settings.mcast_link import McastLink
        from mcast_fake import answer_jobs
        link = McastLink(self.owner)
        self.assertTrue(link.available())
        self.assertEqual(link.get_mcast_cfgs()['mcast_axip_list'], {'MD2ABC': ('192.0.2.10', 10093)})   # tuples
        self.assertEqual((link.get_mcast_port_id(), link.get_default_channel(), link.is_fixed('MD2ABC'),
                          link.get_member_channel('MD2ABC'), link.get_mcast_timeout_list()),
                         (3, 0, True, 0, {'MD2ABC': 5.0}))
        got = []
        self.assertTrue(link.change('mcast.del_member', lambda ok, error: got.append(
            link.get_mcast_cfgs()['mcast_ch_conf'][0]['ch_members']), member_call='MD2ABC'))
        answer_jobs(self.owner)
        self.assertEqual(got, [[]])                         # fresh read after the answer

    def test_no_core(self):
        """ counter-check: no client - no server, nothing sent """
        from gui.settings.mcast_link import McastLink
        link = McastLink(SimpleNamespace())
        self.assertFalse(link.available())
        self.assertEqual((link.get_mcast_cfgs(), link.is_fixed('MD2ABC')), ({}, False))
        self.assertEqual(link.change('mcast.del_member', None, member_call='MD2ABC'), 0)
