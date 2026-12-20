import cli  # noqa: F401
"""DEV-Direwolf S4: "Direwolf-Port" in the port settings (Tk-free model + tab), taking over a
changed instance config at port reinit. Paths, calls and ports are invented; Dire Wolf is never run."""
import os
import stat
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_port_cfg
from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessManager, ExtProcessSpec
from core.ext_process.port_link import sync_instance
from gui.settings.port_settings import direwolf_model as dm
from gui.settings.port_settings import model

CONF = "MYCALL MD1ABC\nKISSPORT 10095\nPTT GPIO 17\nPBEACON delay=1 every=30\n"


def port_cfg(pid, typ, parm, **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(kw)
    return cfg


class _Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.exe = os.path.join(self.tmp.name, 'direwolf')
        with open(self.exe, 'w') as f:
            f.write('#!/bin/sh\nexit 0\n')
        os.chmod(self.exe, os.stat(self.exe).st_mode | stat.S_IXUSR)
        self.conf = os.path.join(self.tmp.name, 'dw.conf')
        with open(self.conf, 'w') as f:
            f.write(CONF)

    def tearDown(self):
        self.tmp.cleanup()

    def inst(self, **kw):
        d = dict(name='dw-port1', exe=self.exe, conf=self.conf)
        d.update(kw)
        return dm.dw.new_instance_cfg(**d)


class TestModel(_Files):
    def test_type_list_and_kind(self):
        choices = model.type_choices(['KISSSER', 'KISSTCP', 'AXIP'])
        self.assertEqual(choices[:3], ['KISSSER', 'KISSTCP', 'DIREWOLF'])
        self.assertEqual(model.type_choices(['AXIP']), ['AXIP'])
        self.assertEqual(model.kind_of('DIREWOLF'), 'direwolf')
        self.assertIn('direwolf', model.groups_of('DIREWOLF'))
        self.assertIn('kiss', model.groups_of('DIREWOLF'))

    def test_initial_choice(self):
        self.assertEqual(model.initial_choice(port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095),
                                                       parm_ext_instance='dw1')), 'DIREWOLF')
        self.assertEqual(model.initial_choice(port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095))), 'KISSTCP')

    def test_form_and_collect_roundtrip(self):
        cfg = port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095), parm_ext_instance='dw-port1')
        ext = [self.inst(extra_args=['-q', 'd', 'a b'], restart_backoff=[2, 4])]
        with patch.object(dm, '_ext_cfgs', return_value=ext):
            form = model.form_from_cfg(cfg, 'linux', [], True)
        self.assertEqual(form['choice'], 'DIREWOLF')
        dwf = form['direwolf']
        self.assertEqual((dwf['exe'], dwf['conf']), (self.exe, self.conf))
        self.assertEqual(dwf['extra_args'], "-q d 'a b'")
        self.assertEqual(dwf['restart_backoff'], '2, 4')
        new, errors = model.collect(cfg, form, None, [])
        self.assertEqual(errors, [])
        self.assertEqual((new['parm_PortTyp'], new['parm_ext_instance'], new['parm_kiss_is_on']),
                         ('KISSTCP', 'dw-port1', True))
        inst, errs = dm.instance_from_form(dwf)
        self.assertEqual(errs, [])
        self.assertEqual(inst['extra_args'], ['-q', 'd', 'a b'])
        self.assertEqual(inst['restart_backoff'], [2.0, 4.0])

    def test_new_port_gets_default_name_and_host(self):
        cfg = port_cfg(3, 'KISSTCP', ('', 0))
        with patch.object(dm, '_ext_cfgs', return_value=[]):
            form = model.form_from_cfg(cfg, 'linux', [], True)
        self.assertEqual(form['direwolf']['name'], 'dw-port3')
        self.assertEqual(model.connection_values('direwolf', cfg), ('127.0.0.1', '8001'))
        self.assertEqual(dm.connection_values(cfg, dict(conf=self.conf)), ('127.0.0.1', '10095'))

    def test_collect_errors(self):
        cfg = port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095))
        with patch.object(dm, '_ext_cfgs', return_value=[]):
            form = model.form_from_cfg(cfg, 'linux', [], True)
        form['choice'] = 'DIREWOLF'
        form['direwolf'].update(exe='direwolf', conf='', ready_timeout='x', extra_args='"open')
        _new, errors = model.collect(cfg, form, None, [])
        fields = {f for f, _k, _a in errors}
        self.assertIn('dw_ready_timeout', fields)
        self.assertIn('dw_extra_args', fields)
        form['direwolf'].update(ready_timeout='10', extra_args='')
        _new, errors = model.collect(cfg, form, None, [])
        self.assertEqual({f for f, _k, _a in errors}, {'dw_exe', 'dw_conf'})
        self.assertTrue(all(k == 'dw_err_text' for _f, k, _a in errors))

    def test_leaving_direwolf_clears_reference(self):
        cfg = port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095), parm_ext_instance='dw-port1')
        with patch.object(dm, '_ext_cfgs', return_value=[self.inst()]):
            form = model.form_from_cfg(cfg, 'linux', [], True)
        form['choice'] = 'KISSTCP'
        new, errors = model.collect(cfg, form, None, [])
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_ext_instance'], '')

    def test_save_instance(self):
        store = SimpleNamespace(data=[])
        store.get_ext_process_cfg = lambda: [dict(i) for i in store.data]
        store.set_ext_process_cfg = lambda v: setattr(store, 'data', [dict(i) for i in v])
        form = dict(direwolf=dm.dw_form(self.inst()))
        self.assertTrue(dm.save_instance(form, store))
        self.assertFalse(dm.save_instance(form, store))
        form['direwolf']['autostart'] = True
        self.assertTrue(dm.save_instance(form, store))
        self.assertEqual(len(store.data), 1)

    def test_conf_hints(self):
        hints = dm.conf_hints(dict(conf=self.conf))
        keys = [k for _t, k, _a in hints]
        self.assertIn('dw_hint_kissport', keys)
        self.assertIn('dw_hint_gpio', keys)
        self.assertTrue(any('PBEACON' in a[0] for _t, k, a in hints if k == 'dw_err_text'))
        self.assertEqual(dm.conf_hints(dict(conf=''))[0][1], 'dw_hint_no_conf')
        self.assertEqual(dm.conf_hints(dict(conf=self.conf + 'x'))[0][0], 'down')

    def test_status(self):
        self.assertEqual(dm.status_of(None)[1], 'dw_st_not_loaded')
        snap = dict(state=m.STATE_CRASHED, next_restart_in=9.6, pid=None, restarts=1, restarts_window=1,
                    restart_max=5, last_rc=3, last_error='', note='', uptime=0)
        self.assertEqual(dm.status_of(snap), ('down', 'dw_st_crashed_wait', (10,)))
        rows = dict(dm.detail_rows(snap))
        self.assertEqual(rows['dw_restarts'], '1 (1/5)')
        self.assertEqual(rows['dw_last_rc'], '3')
        self.assertEqual(dm.buttons_enabled(snap), dict(start=True, stop=True, restart=True))
        self.assertEqual(dm.buttons_enabled(dict(snap, state=m.STATE_RUNNING))['start'], False)
        self.assertEqual(dm.buttons_enabled(None), dict(start=False, stop=False, restart=False))

    def test_leftover_pid(self):
        self.assertIsNone(dm.leftover_pid(None))
        self.assertIsNone(dm.leftover_pid(dict(state=m.STATE_FOREIGN, leftover_pid=None)))
        self.assertIsNone(dm.leftover_pid(dict(state=m.STATE_RUNNING, leftover_pid=4711)))
        self.assertIsNone(dm.leftover_pid(dict(state=m.STATE_FOREIGN, leftover_pid=True)))
        self.assertEqual(dm.leftover_pid(dict(state=m.STATE_FOREIGN, leftover_pid=4711)), 4711)
        for state in m.ALL_STATES:
            self.assertIn(state, dm.STATE_TEXT)

    def test_all_text_keys_exist(self):
        keys = set(dm.FIELD_LABELS.values()) | {k for _t, k in dm.STATE_TEXT.values()}
        keys |= {'dw_err_text', 'dw_err_args', 'dw_hint_no_conf', 'dw_hint_kissport', 'dw_hint_gpio',
                 'dw_st_not_loaded', 'dw_st_crashed_wait', 'dw_pid', 'dw_uptime', 'dw_restarts', 'dw_last_rc',
                 'dw_last_error', 'dw_note', 'dw_grp_prog', 'dw_grp_status', 'dw_autostart', 'dw_restart',
                 'dw_btn_start', 'dw_btn_stop', 'dw_btn_restart', 'dw_log', 'dw_hint_save', 'dw_hint_local',
                 'dw_browse'}
        self.assertEqual(sorted(k for k in keys if k not in STR_TABLE_DIREWOLF), [])
        self.assertTrue(all(len(v) == 11 for v in STR_TABLE_DIREWOLF.values()))
        from cfg.string_tab import STR_TABLE
        self.assertIn('dw_grp_prog', STR_TABLE)


class TestSyncInstance(_Files):
    def test_replace_on_change_only(self):
        mgr = ExtProcessManager(probe=lambda h, p: False, popen=MagicMock())
        cfg = [self.inst()]
        self.assertTrue(sync_instance(mgr, 'dw-port1', cfg))
        first = mgr.get_instance('dw-port1')
        self.assertFalse(sync_instance(mgr, 'dw-port1', cfg))
        self.assertIs(mgr.get_instance('dw-port1'), first)
        cfg[0]['extra_args'] = ['-q', 'd']
        self.assertTrue(sync_instance(mgr, 'dw-port1', cfg))
        self.assertIsNot(mgr.get_instance('dw-port1'), first)
        self.assertEqual(mgr.get_instance('dw-port1').spec.argv[-2:], ['-q', 'd'])
        mgr.shutdown(timeout=1)

    def test_invalid_or_missing_not_taken(self):
        mgr = ExtProcessManager()
        self.assertFalse(sync_instance(mgr, 'dw-port1', [self.inst(exe='relative')]))
        self.assertFalse(sync_instance(mgr, 'nope', [self.inst()]))
        self.assertEqual(mgr.get_names(), [])

    def test_replace_stops_old_process(self):
        mgr = ExtProcessManager(probe=lambda h, p: False)
        old = mgr.add_instance(ExtProcessSpec(name='x', argv=['/opt/x'], ready_port=10095))
        proc = MagicMock()
        proc.poll.return_value = None
        old._proc, old._own, old._state = proc, True, m.STATE_RUNNING
        proc.terminate.side_effect = lambda: setattr(proc.poll, 'return_value', -15)
        self.assertTrue(mgr.replace_instance(ExtProcessSpec(name='x', argv=['/opt/y'], ready_port=10095)))
        self.assertTrue(proc.terminate.called)
        self.assertEqual(mgr.get_instance('x').spec.argv, ['/opt/y'])
        mgr.shutdown(timeout=1)


class FakePort:
    def __init__(self, pid):
        self.port_id = pid
        self.device_is_running = True

    def get_dualPort_primary(self):
        return None


class TestTab(_Files):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get('DISPLAY'):
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        self.cfg_patch = patch.dict(POPT_CFG._config, {
            'stat_cfgs': {},
            'port_cfgs': {1: port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095), parm_ext_instance='dw-port1')},
            'ext_process': [self.inst()],
        })
        self.cfg_patch.start()
        self.mgr = ExtProcessManager(probe=lambda h, p: False, popen=MagicMock())
        self.mgr.add_instance(dm.dw.build_spec(self.inst()))
        pm = MagicMock()
        pm.get_all_ports_f_cfg.return_value = {1: FakePort(1)}
        pm.get_multi_ch_master_ports.return_value = {}
        pm.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = pm
        popt.get_ext_process.return_value = self.mgr
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        self.main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default',
                                    switch_mcast_chb=lambda *a: None)
        from tkinter import ttk
        self.nb = ttk.Notebook(self.root)
        from gui.settings.guiPortSettings import PortSetTab
        self.setting = POPT_CFG._config['port_cfgs'][1]
        self.tab = PortSetTab(self.main, self.setting, self.nb, 1)
        self.nb.add(self.tab.tab, text='Port 1')

    def tearDown(self):
        self.nb.destroy()
        self.cfg_patch.stop()
        self.mgr.shutdown(timeout=1)
        super().tearDown()

    def test_view_shown_and_save_unchanged(self):
        self.assertEqual(self.tab._type_var.get(), 'DIREWOLF')
        self.assertIsNotNone(self.tab._dw_view)
        self.assertEqual(self.tab._dw_view._vars['exe'].get(), self.exe)
        before = dict(self.setting)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting, before)
        self.assertFalse(self.tab.need_reinit())

    def test_change_program_setting_needs_reinit(self):
        from cfg.popt_config import POPT_CFG
        self.tab._dw_view._vars['autostart'].set(True)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertTrue(self.tab.need_reinit())
        self.assertTrue(POPT_CFG.get_ext_process_cfg()[0]['autostart'])

    def test_errors_keep_config(self):
        before = dict(self.setting)
        self.tab._dw_view._vars['exe'].set('relative/direwolf')
        self.assertFalse(self.tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        self.assertTrue(any('exe' in line for line in self.tab.error_lines()))

    def test_status_refresh_and_stop(self):
        view = self.tab._dw_view
        view._refresh()
        self.assertTrue(view._state_label.cget('text'))
        self.mgr.get_instance('dw-port1')._add_log('Dire Wolf version 1.7')
        view._refresh()
        self.assertIn('Dire Wolf version 1.7', view._log.get('1.0', 'end'))
        self.tab.destroy_win()
        self.assertIsNone(self.tab._dw_view)
        self.assertFalse(view._alive)

    def test_type_change_to_and_from_direwolf(self):
        self.tab._type_var.set('KISSTCP')
        self.tab._on_type_change()
        self.assertIsNone(self.tab._dw_view)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_ext_instance'], '')
        self.tab._type_var.set('DIREWOLF')
        self.tab._on_type_change()
        self.assertIsNotNone(self.tab._dw_view)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_ext_instance'], 'dw-port1')


class _FakeInst:
    def __init__(self):
        self.snap = dict(name='dw-port1', profile='direwolf', state=m.STATE_STOPPED, own=False, ready=False,
                         pid=None, uptime=None, last_rc=None, last_error='', restarts=0, restarts_window=0,
                         next_restart_in=None, ready_port=10095, autostart=False, note='',
                         restart_max=5, restart_window=600.0)
        self.fail = None
        self.lines = ['line 1']

    def snapshot(self):
        if self.fail is not None:
            raise self.fail
        return dict(self.snap)

    def get_log(self, last=None):
        return list(self.lines)


class _FakeMgr:
    def __init__(self):
        self.inst = _FakeInst()
        self.calls = []
        self.release = threading.Event()

    def get_instance(self, name):
        return self.inst if name == 'dw-port1' else None

    def _call(self, what, name):
        self.calls.append((what, name))
        self.release.wait(5)

    def start(self, name):
        self._call('start', name)

    def stop(self, name):
        self._call('stop', name)

    def restart(self, name):
        self._call('restart', name)

    def end_leftover(self, name):
        self._call('end_leftover', name)


class TestView(_Files):
    """ GUI>DIREWOLF-3 (4): the view alone, with a fake manager """
    @classmethod
    def setUpClass(cls):
        TestTab.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        super().setUp()
        from tkinter import ttk
        from gui.settings.port_settings.direwolf_views import DirewolfView
        from cfg.string_tab import STR_TABLE
        self.mgr = _FakeMgr()
        self.reinit = []
        self.fake_tab = SimpleNamespace(
            _get=lambda key: STR_TABLE[key][1],
            set_need_reinit=lambda: self.reinit.append(1),
            _popt_handler=SimpleNamespace(get_ext_process=lambda: self.mgr),
            port_setting={'parm_ext_instance': 'dw-port1'},
        )
        self.frame = ttk.Frame(self.root)
        left, right = ttk.Frame(self.frame), ttk.Frame(self.frame)
        left.grid(row=0, column=0)
        right.grid(row=0, column=1)
        form = dm.dw_form(self.inst(conf=''))
        self.view = DirewolfView(self.fake_tab, left, right, 0, form)

    def tearDown(self):
        self.mgr.release.set()
        self.view.stop()
        self.frame.destroy()
        super().tearDown()

    def states(self):
        return {k: str(b.cget('state')) for k, b in self.view._buttons.items()}

    def test_refresh_status_and_buttons(self):
        self.view._refresh()
        self.assertTrue(self.view._state_label.cget('text'))
        self.assertEqual(self.states(), dict(start='normal', stop='disabled', restart='disabled'))
        self.assertIn('line 1', self.view._log.get('1.0', 'end'))
        self.mgr.inst.snap['state'] = m.STATE_RUNNING
        self.view._refresh()
        self.assertEqual(self.states(), dict(start='disabled', stop='normal', restart='normal'))

    def test_detail_rows_rebuilt_only_on_change(self):
        self.view._refresh()
        first = self.view._detail.winfo_children()
        self.view._refresh()
        self.assertEqual(self.view._detail.winfo_children(), first)
        self.mgr.inst.snap['restarts'] = 2
        self.view._refresh()
        self.assertNotEqual(self.view._detail.winfo_children(), first)

    def test_stop_ends_loop(self):
        self.assertIsNotNone(self.view._after)
        self.view.stop()
        self.assertIsNone(self.view._after)
        self.view._refresh()
        self.assertIsNone(self.view._after)

    def test_error_in_snapshot_keeps_loop(self):
        self.view.stop()
        self.view._alive = True
        self.mgr.inst.fail = RuntimeError('broken')
        from cfg.logger_config import logger
        with self.assertLogs(logger, 'ERROR') as cm:
            self.view._refresh()
        self.assertTrue(any('broken' in r.getMessage() for r in cm.records))
        self.assertIsNotNone(self.view._after)
        self.mgr.inst.fail = None
        self.view._refresh()
        self.assertTrue(self.view._state_label.cget('text'))

    def _leftover(self):
        self.mgr.inst.snap.update(state=m.STATE_FOREIGN, leftover_pid=4711)

    def test_leftover_button_only_for_leftover(self):
        self.view._refresh()
        self.assertFalse(self.view._leftover_btn.winfo_manager())
        self.mgr.inst.snap['state'] = m.STATE_FOREIGN            # foreign, not ours: no button
        self.view._refresh()
        self.assertFalse(self.view._leftover_btn.winfo_manager())
        self._leftover()
        self.view._refresh()
        self.assertEqual(self.view._leftover_btn.winfo_manager(), 'grid')
        self.mgr.inst.snap['state'] = m.STATE_STOPPED
        self.view._refresh()
        self.assertFalse(self.view._leftover_btn.winfo_manager())

    def test_leftover_asks_first(self):
        from unittest import mock
        from gui.settings.port_settings import direwolf_views as dv
        self._leftover()
        self.view._refresh()
        with mock.patch.object(dv.messagebox, 'askyesno', return_value=False) as ask:
            self.view._end_leftover()
        self.assertIn('4711', ask.call_args[0][1])
        self.assertIsNone(self.view._busy)
        self.assertEqual(self.mgr.calls, [])
        self.mgr.release.set()
        with mock.patch.object(dv.messagebox, 'askyesno', return_value=True):
            self.view._end_leftover()
        self.view._busy.join(5)
        self.assertEqual(self.mgr.calls, [('end_leftover', 'dw-port1')])

    def test_double_click_one_thread(self):
        self.view._refresh()
        self.view._action('start')
        self.view._action('start')
        self.assertEqual(self.states(), dict(start='disabled', stop='disabled', restart='disabled'))
        self.view._refresh()                             # thread still runs: stays disabled
        self.assertEqual(self.states(), dict(start='disabled', stop='disabled', restart='disabled'))
        self.mgr.release.set()
        self.view._busy.join(5)
        self.view._refresh()
        self.assertEqual(self.mgr.calls, [('start', 'dw-port1')])
        self.assertEqual(self.states()['start'], 'normal')

    def test_action_error_logged_and_released(self):
        self.mgr.release.set()

        def boom(name):
            raise RuntimeError('x')
        self.mgr.stop = boom
        self.view._action('stop')
        self.view._busy.join(5)
        self.view._refresh()
        self.assertIsNone(self.view._busy)

    def test_conf_typed_by_hand_updates_hints(self):
        def texts():
            return ' '.join(w.cget('text') for w in self.view._hint_frame.winfo_children())
        self.assertNotIn('10095', texts())
        self.assertTrue(self.view._conf_entry.bind('<FocusOut>'))
        self.assertTrue(self.view._conf_entry.bind('<Return>'))
        self.view._vars['conf'].set(self.conf)
        self.view._show_hints()
        self.assertIn('10095', texts())

    def test_var_change_needs_reinit(self):
        self.assertEqual(self.reinit, [])
        self.view._vars['extra_args'].set('-q d')
        self.view._vars['restart'].set(False)
        self.assertEqual(len(self.reinit), 2)


if __name__ == '__main__':
    unittest.main()
