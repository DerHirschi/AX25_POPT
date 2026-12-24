"""Port group window (PRIO 12, gui/portgroup/window.py) with Tk, a fake port manager and fake groups."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from fake_ui_client import FakeUiClient
from gui.portgroup import window as w

PORTS = {
    1: dict(parm_PortName='VHF', parm_PortTyp='KISSTCP'),
    2: dict(parm_PortName='UHF', parm_PortTyp='KISSSER'),
    3: dict(parm_PortName='SDR', parm_PortTyp='KISSTCP'),
    4: dict(parm_PortName='Net', parm_PortTyp='AXIP'),
}


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class FakeGroup:
    def __init__(self, primary, cfg_primary=None):
        self.primary = primary
        self.cfg_primary = primary if cfg_primary is None else cfg_primary
        self.resets = 0

    def snapshot(self):
        return dict(primary=self.primary, cfg_primary=self.cfg_primary, name='', tx_mode='primary', on_air=None,
                    stations=1, warn=[],
                    members=[dict(port=1, rx_only=False, rx=5, first=3, dup=2, echo=0, tx=1, tx_wait=0, only_here=1),
                             dict(port=2, rx_only=False, rx=4, first=2, dup=2, echo=0, tx=0, tx_wait=0, only_here=0)])

    def station_rows(self):
        return [dict(call='MD1XYZ', ports={1: 2, 2: 1}, first_port=1, tx_port=1, tx_reason='primary', age_s=3)]

    def reset_counters(self):
        self.resets += 1


class PgFacade(FakeUiClient):
    """ Fern-S2 order 8: cfg.set and portgroup.apply as the core does them, job_done at once (next drain);
    portgroup.state and portgroup.reset_counters by the real functions of DEV-Core on the test's port manager """

    def __init__(self, test):
        from core.ui_port import portgroup_port as pp
        self._pp = pp
        self.test = test
        super().__init__(queries={'portgroup.state': lambda port_id: pp._state(self._core(), port_id)})
        self.set_error = ''             # cfg.set fails with this text (e.g. StaleVersion)

    def _core(self):
        return SimpleNamespace(port_manager=self.test.port_manager)

    def call(self, name, /, **args):
        job_id = super().call(name, **args)
        if name == 'cfg.set' and not self.set_error:
            self.test.saved.update(cfg=args['value'])
        elif name == 'portgroup.apply':
            self.test.port_manager.set_portGroup_fm_cfg()
        elif name == 'portgroup.reset_counters':
            self._pp._reset_counters(self._core(), args['port_id'])
        self.finish(ok=not (name == 'cfg.set' and self.set_error), error=self.set_error, job_id=job_id)
        return job_id


class TestPortGroupWindow(unittest.TestCase):

    def setUp(self):
        self.tk_root = _tk_root()
        self.saved = {}
        self.groups_cfg = {1: dict(primary=1, members=[1, 2], name='Ost')}
        self.live = {1: FakeGroup(1)}
        self.port_manager = SimpleNamespace(get_port_groups=lambda: dict(self.live),
                                            set_portGroup_fm_cfg=mock.Mock())
        self.manager = SimpleNamespace(port_group_win=None, open_window=mock.Mock())
        self.ui = PgFacade(self)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager,
                                        get_PH_mainGUI=mock.Mock(side_effect=AssertionError('core access')),
                                        get_ui_client=lambda: self.ui)
        patches = [
            mock.patch.object(POPT_CFG, 'get_portGroup_CFG', lambda: dict(self.groups_cfg)),
            mock.patch.object(POPT_CFG, 'get_port_CFGs', lambda: dict(PORTS)),
            mock.patch.object(POPT_CFG, 'set_portGroup_CFG', mock.Mock(side_effect=AssertionError('direct write'))),
            mock.patch.object(POPT_CFG, 'request_save', mock.Mock(side_effect=AssertionError('direct save'))),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.win = w.PortGroupWin(self.root_win)
        self.tk_root.update_idletasks()

    def tearDown(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass
        self.tk_root.destroy()

    def _port_widget(self, row, col):
        return self.win.settings.ports_f.grid_slaves(row=row, column=col)[0]

    def test_opens_with_the_configured_group(self):
        self.assertIs(self.manager.port_group_win, self.win)
        self.assertEqual(self.win.group_list.get(0, tk.END), ('Ost (' + self.win.tr('pg_port').format(1) + ')',))
        self.assertEqual(self.win.gid, self.win.form.ids()[0])
        self.assertEqual(self.win.settings.name_var.get(), 'Ost')
        self.assertEqual(self.win.settings.prim_var.get(), 1)
        # rows: header + ports 1-3 (AXIP port 4 is not listed, the hint names it)
        self.assertEqual(int(self._port_widget(3, 0).cget('text')), 3)
        self.assertEqual(self.win.settings.ports_f.grid_slaves(row=4), [])
        self.assertIn('4', self.win.settings.radio_hint.cget('text'))

    def test_new_group_with_one_port_can_not_be_saved(self):
        self.win.new_group()
        self.assertEqual(self.win.form.cfg(self.win.gid)['primary'], 3)
        self.assertFalse(self.win.save())
        self.assertNotIn('cfg', self.saved)
        self.assertIn(self.win.tr('pg_save_blocked'), self.win.msg_text())
        self.assertIn(self.win.tr('pg_err_less_2'), self.win.msg_text())
        # ports 1 and 2 are in group "Ost": their member box is disabled
        self.assertIn(tk.DISABLED, str(self._port_widget(1, 3).cget('state')))
        self.assertIn(tk.NORMAL, str(self._port_widget(3, 3).cget('state')))

    def test_member_rx_only_and_save(self):
        self._port_widget(3, 3).invoke()        # port 3 member
        self._port_widget(3, 5).invoke()        # port 3 rx only
        self.win.settings.num_vars['dedup_ms'].set('99999')     # still in the spinbox: pulled on save
        self.assertTrue(self.win.save())
        self.assertNotIn(self.win.tr('pg_saved'), self.win.msg_text())      # not before the core said so
        self.win.tasker()                                                   # job_done: cfg.set, portgroup.apply
        cfg = self.saved['cfg'][1]
        self.assertEqual((cfg['members'], cfg['rx_only'], cfg['dedup_ms']), ([1, 2, 3], [3], 5000))
        self.assertEqual([n for n, _a, _i in self.ui.calls], ['cfg.set', 'portgroup.apply'])
        self.assertEqual(self.ui.calls[0][1]['area'], 'portGroup_cfg')
        self.port_manager.set_portGroup_fm_cfg.assert_called_once_with()
        self.assertFalse(self.win.form.changed())
        self.assertIn(self.win.tr('pg_saved'), self.win.msg_text())
        self.assertEqual(self.win.settings.num_vars['dedup_ms'].get(), '5000')

    def test_primary_can_not_be_rx_only(self):
        self.assertIn(tk.DISABLED, str(self._port_widget(1, 5).cget('state')))
        self._port_widget(2, 4).invoke()        # port 2 primary
        cfg = self.win.form.cfg(self.win.gid)
        self.assertEqual(cfg['primary'], 2)
        self.assertIn(tk.DISABLED, str(self._port_widget(2, 5).cget('state')))

    def test_tx_mode_enables_its_fields(self):
        settings = self.win.settings
        self.assertIn(tk.DISABLED, str(settings.fixed_cb.cget('state')))
        settings.mode_var.set(self.win.tr('pg_mode_fixed'))
        settings._set_mode()
        self.assertEqual(str(settings.fixed_cb.cget('state')), 'readonly')
        settings.fixed_cb.current(1)
        settings._set_fixed()
        self.assertEqual(self.win.form.cfg(self.win.gid)['tx_fixed'], 2)
        settings.mode_var.set(self.win.tr('pg_mode_distance'))
        settings._set_mode()
        self.assertEqual(str(settings.fallback_cb.cget('state')), 'readonly')
        self.assertIn(tk.NORMAL, str(self._port_widget(2, 6).cget('state')))
        settings.dist_vars[2][0].set('50')
        settings.pull()
        self.assertEqual(self.win.form.cfg(self.win.gid)['dist_km'], {2: [50, 0]})

    def test_delete_group(self):
        with mock.patch.object(w.messagebox, 'askyesno', return_value=True):
            self.win.delete_group()
        self.assertEqual(self.win.form.ids(), [])
        self.assertIsNone(self.win.gid)
        self.assertTrue(self.win.save())
        self.win.tasker()
        self.assertEqual(self.saved['cfg'], {})

    def test_save_refused_by_the_core_stays_changed(self):
        self.ui.set_error = 'StaleVersion: portGroup_cfg: base version 3, current 4'
        self.win.settings.name_var.set('West')
        self.assertTrue(self.win.save())
        self.win.tasker()
        self.assertNotIn('cfg', self.saved)
        self.assertEqual([n for n, _a, _i in self.ui.calls], ['cfg.set'])          # no apply
        self.assertTrue(self.win.form.changed())
        self.assertIn('StaleVersion', self.win.msg_text())
        self.assertIn(self.win.tr('rt_cfg_not_saved'), self.win.msg_text())

    def test_apply_not_there_yet_saved_with_a_warning(self):
        self.ui.refuse.add('portgroup.apply')
        self.assertTrue(self.win.save())
        self.win.tasker()
        self.assertIn('cfg', self.saved)
        self.assertFalse(self.win.form.changed())
        self.assertNotIn(self.win.tr('pg_saved'), self.win.msg_text())
        self.assertIn('portgroup.apply', self.win.msg_text())

    def test_no_core_nothing_saved(self):
        self.win._mirror = None
        self.assertFalse(self.win.save())
        self.assertIn(self.win.tr('rt_cfg_not_saved'), self.win.msg_text())

    def test_status_tab(self):
        self.win.tabs.select(self.win.status)
        self.win.refresh_live()
        rows = self.win.status.table.tree.get_children()
        self.assertEqual(list(rows), ['1', '2'])
        self.assertEqual(self.win.status.table.tree.set('1', 'name'), 'VHF')
        self.assertIn(self.win.tr('pg_primary_is').format(1), self.win.status.head_var.get())
        with mock.patch.object(w.messagebox, 'askyesno', return_value=True):
            self.win.status._reset()
        self.assertEqual(self.live[1].resets, 1)

    def test_status_follows_a_stand_in(self):
        self.live = {2: FakeGroup(2, cfg_primary=1)}
        self.win.tabs.select(self.win.status)
        self.win.refresh_live()
        self.assertIn(self.win.tr('pg_stand_in').format(2, 1), self.win.status.head_var.get())

    def test_status_inactive(self):
        self.live = {}
        self.win.tabs.select(self.win.status)
        self.win.refresh_live()
        self.assertEqual(self.win.status.head_var.get(), self.win.tr('pg_inactive'))
        self.assertIn(tk.DISABLED, str(self.win.status.reset_btn.cget('state')))

    def test_status_state_refused(self):
        """ viewer: portgroup.state (operator) refused - shown as not running, logged once """
        del self.ui.queries['portgroup.state']
        self.win.tabs.select(self.win.status)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.win.refresh_live()
            self.win.refresh_live()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(self.win.status.head_var.get(), self.win.tr('pg_inactive'))

    def test_live_only_through_the_facade(self):
        self.win.tabs.select(self.win.status)
        self.win.refresh_live()
        self.assertIn(('portgroup.state', {'port_id': 1}), self.ui.asked)
        with open(w.__file__, encoding='utf-8') as file:
            source = file.read()
        for word in ('get_PH_mainGUI', 'port_manager', 'get_port_groups'):
            self.assertNotIn(word, source)

    def test_stations_tab_and_station_tx(self):
        self.win.tabs.select(self.win.stations)
        self.win.refresh_live()
        self.assertEqual(list(self.win.stations.table.tree.get_children()), ['MD1XYZ'])
        entries = self.win.stations.menu_entries('MD1XYZ')
        self.assertEqual([p for _label, p in entries], [1, 2])
        self.assertTrue(self.win.set_station_tx('MD1XYZ', 2))
        self.win.tasker()
        self.assertEqual(self.saved['cfg'][1]['station_tx'], {'MD1XYZ': 2})
        self.assertEqual(self.win.stations.table.tree.set('MD1XYZ', 'fixed'), '2')
        self.assertEqual([p for _label, p in self.win.stations.menu_entries('MD1XYZ')], [1, 2, None])
        # unsaved changes in the settings tab: refused, nothing saved
        self.win.form.set_field(self.win.gid, 'name', 'West')
        self.saved.clear()
        self.assertFalse(self.win.set_station_tx('MD1XYZ', None))
        self.assertNotIn('cfg', self.saved)
        self.assertIn(self.win.tr('pg_save_first'), self.win.msg_text())

    def test_close_asks_only_with_changes(self):
        self.win.settings.name_var.set('West')
        with mock.patch.object(w.messagebox, 'askyesno', return_value=False) as ask:
            self.win.close()
        ask.assert_called_once()
        self.assertIs(self.manager.port_group_win, self.win)
        # PoPT shutting down: the manager calls destroy_win(), never a question
        with mock.patch.object(w.messagebox, 'askyesno', side_effect=AssertionError('asked')):
            self.win.destroy_win()
        self.assertIsNone(self.manager.port_group_win)

    def test_theme_colours(self):
        from gui.guiToplevelBase import theme_mismatches
        self.assertEqual(theme_mismatches(self.win), [])
        self.assertEqual(self.win.winfo_rgb(self.win.group_list.cget('background')),
                         self.win.winfo_rgb(w.theme_background(self.win)))

    def test_monitor_button_opens_the_old_monitor(self):
        self.win._open_monitor()
        self.manager.open_window.assert_called_once_with('dualPort_monitor')

    def test_tasker_every_2_s(self):
        self.win._next = 0.0
        self.win.tasker()
        self.assertFalse(self.win.tasker())


if __name__ == '__main__':
    unittest.main()
