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
from core.ext_process import direwolf
from core.ext_process import ext_ui_port
from core.ext_process.port_link import sync_instance
from gui.settings.port_settings import direwolf_model as dm
from gui.settings.port_settings import model
from tests.display_ok import display_ok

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
        return dm.dwg.new_instance_cfg(**d)

    @staticmethod
    def conf_answer(path):
        """ what the core's ext.dw_conf answers for path (CONFIG-95 F1) """
        return ext_ui_port._dw_conf(None, path)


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
        self.assertEqual(dm.connection_values(cfg, self.conf_answer(self.conf)), ('127.0.0.1', '10095'))

    def test_remote_host_becomes_local(self):
        """ GUI-2>DIREWOLF-3: a KISSTCP port to another computer switched to DIREWOLF must reach the Dire Wolf
            PoPT starts here, not the other host; a local host (127.x, localhost, ::1) stays """
        cfg = port_cfg(3, 'KISSTCP', ('192.0.2.10', 10095))
        self.assertEqual(dm.connection_values(cfg), ('127.0.0.1', '10095'))
        for host, want in (('192.0.2.10', '127.0.0.1'), ('', '127.0.0.1'), ('localhost', 'localhost'),
                           ('127.0.0.2', '127.0.0.2'), ('::1', '::1')):
            new = dict(parm_PortParm=(host, 10095))
            with patch.object(dm, 'instance_from_form', return_value=(dict(name='dw-port3'), ['stop'])):
                dm.apply_to_cfg(new, dict(direwolf={}), [])
            self.assertEqual(new['parm_PortParm'], (want, 10095), host)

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
        # KOORDINATION>DIREWOLF-65: the reason as a string key (the GUI language), not the core's English text
        self.assertEqual({k for _f, k, _a in errors}, {'dw_why_abs', 'dw_why_missing'})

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

    def test_tx_confirm_on_for_new_instance_only(self):
        """ R42: a NEW instance starts with '-d o' (TX confirmation), a stored one keeps its switch, also when the
            port is saved through the form (the form has no widget for it) """
        store = SimpleNamespace(data=[])
        store.get_ext_process_cfg = lambda: [dict(i) for i in store.data]
        store.set_ext_process_cfg = lambda v: setattr(store, 'data', [dict(i) for i in v])
        new_port = port_cfg(3, 'KISSTCP', ('', 0))
        with patch.object(dm, '_ext_cfgs', return_value=[]):
            form = model.form_from_cfg(new_port, 'linux', [], True)
        form['direwolf'].update(exe=self.exe, conf=self.conf)
        dm.save_instance(form, store)
        self.assertIs(store.data[0]['tx_confirm'], True)
        self.assertIn('-d', dm.dwg.build_argv(store.data[0]))
        for stored in (False, True):
            store.data = [self.inst(tx_confirm=stored)]
            cfg = port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095), parm_ext_instance='dw-port1')
            with patch.object(dm, '_ext_cfgs', return_value=store.get_ext_process_cfg()):
                form = model.form_from_cfg(cfg, 'linux', [], True)
            form['direwolf']['autostart'] = True
            self.assertTrue(dm.save_instance(form, store))
            self.assertIs(store.data[0]['tx_confirm'], stored)
            del form['direwolf']['tx_confirm']                  # a form without the key: the stored value stays
            form['direwolf']['autostart'] = False
            dm.save_instance(form, store)
            self.assertIs(store.data[0]['tx_confirm'], stored)

    def test_conf_hints(self):
        hints = dm.conf_hints(dict(conf=self.conf), None, self.conf_answer(self.conf))
        keys = [k for _t, k, _a in hints]
        self.assertIn('dw_hint_kissport', keys)
        self.assertIn('dw_hint_gpio', keys)
        self.assertTrue(any('PBEACON' in a[0] for _t, k, a in hints if k == 'dw_err_text'))
        self.assertEqual(dm.conf_hints(dict(conf=''))[0][1], 'dw_hint_no_conf')
        self.assertEqual(dm.conf_hints(dict(conf=self.conf + 'x'), None, self.conf_answer(self.conf + 'x'))[0][0],
                         'down')
        # without the core's answer: waiting, or no core - never a file read here
        self.assertEqual(dm.conf_hints(dict(conf=self.conf), None, dm.CONF_WAIT), [('wait', 'dw_hint_conf_wait', ())])
        self.assertEqual(dm.conf_hints(dict(conf=self.conf), None, dm.CONF_NO_CORE)[0][1], 'dw_hint_conf_unchecked')
        self.assertNotIn('dw_hint_channels', keys)                   # one channel: no hint

    def test_file_check_of_the_core(self):
        """ CONFIG-97 F6: saving takes the page's last ext.dw_check answer when it belongs to these paths """
        form = dm.dw_form(self.inst())
        new = dict(parm_PortParm=('127.0.0.1', 10095))
        inst = dm.instance_from_form(form, new)[0]
        errors = []
        dm.apply_to_cfg(new, dict(direwolf=form), errors)
        self.assertEqual(errors, [])                    # values only: no file is looked at here
        form[dm.FILE_CHECK_KEY] = {'key': list(dm.file_check_key(inst)), 'errors': ['exe: not executable'],
                                   'warnings': []}
        dm.apply_to_cfg(new, dict(direwolf=form), errors)
        self.assertEqual([f for f, _k, _a in errors], ['dw_exe'])
        self.assertEqual(dm.file_hints(form[dm.FILE_CHECK_KEY], inst), [('down', 'dw_err_text', ('exe: not executable',))])
        # counter-check: an answer for other paths is not used, the hint says the check is coming
        form[dm.FILE_CHECK_KEY]['key'][0] = '/elsewhere/direwolf'
        errors = []
        dm.apply_to_cfg(new, dict(direwolf=form), errors)
        self.assertEqual(errors, [])
        self.assertEqual(dm.file_hints(form[dm.FILE_CHECK_KEY], inst), [])
        self.assertEqual(dm.file_hints(dm.CONF_NO_CORE, inst), [])           # the state line says it instead
        self.assertEqual(dm.status_of(None, files_unchecked=True), ('wait', 'dw_hint_files_unchecked', ()))
        self.assertEqual(dm.status_of(None), ('off', 'dw_st_not_loaded', ()))

    def test_conf_hint_two_channels(self):
        """ Lückenprüfung L1: an own conf with ACHANNELS 2 - one PoPT port per channel """
        two = os.path.join(self.tmp.name, 'two.conf')
        with open(two, 'w') as f:
            f.write('ADEVICE plughw:1,0\nACHANNELS 2\nCHANNEL 0\nMYCALL MD1ABC\nMODEM 1200\n'
                    'CHANNEL 1\nMYCALL MD1ABC-1\nMODEM 9600\nKISSPORT 10095\nAGWPORT 0\n')
        hints = {k: a for _t, k, a in dm.conf_hints(dict(conf=two), None, self.conf_answer(two))}
        self.assertEqual(hints.get('dw_hint_channels'), ('0, 1',))
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            self.assertIn('0, 1', get_strTab('dw_hint_channels', lang).format('0, 1'), lang)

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
                 'dw_browse', 'dw_hint_conf_wait', 'dw_hint_conf_unchecked',
                 'dw_hint_files_unchecked'}
        self.assertEqual(sorted(k for k in keys if k not in STR_TABLE_DIREWOLF), [])
        self.assertTrue(all(len(v) == 11 for v in STR_TABLE_DIREWOLF.values()))
        from cfg.string_tab import STR_TABLE
        self.assertIn('dw_grp_prog', STR_TABLE)


class TestStage2Model(_Files):
    """ N64: conf_mode 'popt' in the form; MYCALL and KISSPORT from the port """
    def port(self, calls=('MD1ABC',), tcp=10095):
        return port_cfg(1, 'KISSTCP', ('127.0.0.1', tcp), parm_StationCalls=list(calls), parm_ext_instance='dw-port1')

    def popt_form(self, **kw):
        form = dm.dw_form(self.inst(conf=''))
        form['conf_mode'] = 'popt'
        form.update(kw)
        return form

    def test_form_roundtrip(self):
        inst = self.inst(conf_mode='popt', gen=dm.dwg.new_gen(modem=9600, ptt_type='gpio', ptt_gpio=4,
                                                            ptt_invert=True))
        form = dm.dw_form(inst)
        self.assertEqual((form['conf_mode'], form['g_modem'], form['g_ptt_type'], form['g_ptt_gpio']),
                         ('popt', '9600', 'gpio', '4'))
        self.assertIs(form['g_ptt_invert'], True)
        back, errors = dm.instance_from_form(form, self.port())
        self.assertEqual(errors, [])
        self.assertEqual(back['gen']['modem'], 9600)
        self.assertEqual(back['gen']['mycall'], 'MD1ABC')
        self.assertEqual(back['kiss_port'], 10095)

    def test_default_mode_own(self):
        form = dm.dw_form(self.inst())
        self.assertEqual(form['conf_mode'], 'own')
        inst, errors = dm.instance_from_form(form, self.port())
        self.assertEqual((inst['conf_mode'], inst['kiss_port'], errors), ('own', 0, []))

    def test_own_mode_ignores_broken_gen(self):
        form = dm.dw_form(self.inst())
        form['g_txdelay'] = 'abc'
        inst, errors = dm.instance_from_form(form, self.port())
        self.assertEqual(errors, [])
        self.assertEqual(inst['gen']['txdelay'], 30)

    def test_popt_number_error(self):
        _inst, errors = dm.instance_from_form(self.popt_form(g_dwait='3.5'), self.port())
        self.assertIn(('dw_g_dwait', 'tn_err_number', ()), errors)

    def test_timing_from_port_kiss(self):
        """ PRIO 39 D1: the form's TXDELAY etc. are ignored, the port's KISS values count """
        port = self.port()
        port.update(parm_kiss_TXD=25, parm_kiss_Pers=192, parm_kiss_Slot=5, parm_kiss_Tail=3, parm_kiss_F_Duplex=1)
        inst, errors = dm.instance_from_form(self.popt_form(g_txdelay='abc', g_fulldup=False, g_dwait='2'), port)
        self.assertEqual(errors, [])
        g = inst['gen']
        self.assertEqual((g['txdelay'], g['persist'], g['slottime'], g['txtail'], g['fulldup'], g['dwait']),
                         (25, 192, 5, 3, True, 2))
        self.assertEqual(dm.port_kiss_summary(port), (25, 192, 5, 3, True))
        text, _ = dm.gen_preview(self.popt_form(), port)
        self.assertIn('TXDELAY 25\n', text)
        self.assertIn('FULLDUP ON\n', text)

    def test_check_maps_gen_fields(self):
        inst, _ = dm.instance_from_form(self.popt_form(g_adevice='a b c'), self.port(calls=()))
        errors, _w = dm.check_instance(inst)
        fields = {f for f, _k, _a in errors}
        self.assertIn('dw_g_adevice', fields)
        self.assertIn('dw_g_mycall', fields)
        for field in fields:
            self.assertIn(field, dm.FIELD_LABELS)

    def test_collect_popt_needs_no_conf(self):
        inst, errors = dm.instance_from_form(self.popt_form(), self.port())
        self.assertEqual(errors, [])
        self.assertEqual(dm.check_instance(inst)[0], [])

    def test_save_instance_with_port(self):
        store = SimpleNamespace(data=[])
        store.get_ext_process_cfg = lambda: [dict(i) for i in store.data]
        store.set_ext_process_cfg = lambda lst: setattr(store, 'data', lst)
        self.assertTrue(dm.save_instance(dict(direwolf=self.popt_form()), cfg=store, port_cfg=self.port()))
        self.assertEqual(store.data[0]['conf_mode'], 'popt')
        self.assertEqual(store.data[0]['kiss_port'], 10095)
        self.assertFalse(dm.save_instance(dict(direwolf=self.popt_form()), cfg=store, port_cfg=self.port()))
        self.assertTrue(dm.save_instance(dict(direwolf=self.popt_form(g_modem='9600')), cfg=store,
                                         port_cfg=self.port()))

    def test_preview(self):
        text, errors = dm.gen_preview(self.popt_form(), self.port())
        self.assertEqual(errors, [])
        self.assertIn('MYCALL MD1ABC', text)
        self.assertIn('KISSPORT 10095', text)
        text, errors = dm.gen_preview(self.popt_form(), self.port(calls=()))
        self.assertEqual(text, '')
        self.assertTrue(any('mycall' in e for e in errors))
        self.assertTrue(dm.gen_preview(self.popt_form(g_arate='x'), self.port())[1])

    def test_hints_popt(self):
        keys = [k for _t, k, _a in dm.conf_hints(dict(conf_mode='popt', g_ptt_type='none'), self.port())]
        self.assertEqual(keys, ['dw_hint_gen', 'dw_hint_ptt_vox'])
        keys = [k for _t, k, _a in dm.conf_hints(dict(conf_mode='popt', g_ptt_type='gpio', g_ptt_gpio='17'),
                                                 self.port(calls=()))]
        self.assertEqual(keys, ['dw_hint_gen', 'dw_hint_gen_nocall', 'dw_hint_gpio'])

    def test_port_helpers(self):
        self.assertEqual(dm.port_mycall(dict(parm_StationCalls=['md2xyz-1'])), 'MD2XYZ-1')
        self.assertEqual(dm.port_mycall(None), '')
        self.assertEqual(dm.port_tcp(dict(parm_PortParm=('127.0.0.1', '10094'))), 10094)
        self.assertEqual(dm.port_tcp(dict(parm_PortParm=('127.0.0.1', 'x'))), 0)
        self.assertEqual(dm.audio_choices([('plughw:1,0', 'USB')]), ['plughw:1,0'])

    def test_strings_complete(self):
        keys = set(STR_TABLE_DIREWOLF)
        for key in list(dm.FIELD_LABELS.values()) + ['dw_mode_own', 'dw_mode_popt', 'dw_grp_gen', 'dw_g_scan',
                                                     'dw_hint_gen', 'dw_hint_gen_nocall', 'dw_hint_ptt_vox',
                                                     'dw_audio_not_found', 'dw_audio_failed', 'dw_audio_none',
                                                     'dw_audio_found', 'dw_preview_errors', 'dw_g_preview',
                                                     'dw_g_from_kiss'] + \
                [f'dw_ptt_{t}' for t in dm.dwg.PTT_TYPES]:
            if key.startswith('dw_'):
                self.assertIn(key, keys)
                self.assertEqual(len(STR_TABLE_DIREWOLF[key]), 11, key)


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

    def test_port_kiss_change_reaches_conf(self):
        """ PRIO 39 D1: a change in the KISS window (port reinit) rewrites the generated conf """
        from core.ext_process import direwolf_conf as dwc
        orig = dwc.CFG_data_path
        dwc.CFG_data_path = self.tmp.name + os.sep
        mgr = ExtProcessManager(probe=lambda h, p: False, popen=MagicMock())
        try:
            cfg = [self.inst(conf='', conf_mode='popt', kiss_port=10095, gen=dwc.new_gen(mycall='MD1ABC'))]
            port = dict(parm_kiss_TXD=30, parm_kiss_Pers=80, parm_kiss_Slot=40, parm_kiss_Tail=15)
            self.assertTrue(sync_instance(mgr, 'dw-port1', cfg, port))
            first = mgr.get_instance('dw-port1')
            self.assertFalse(sync_instance(mgr, 'dw-port1', cfg, dict(port)))
            port['parm_kiss_TXD'] = 50
            self.assertTrue(sync_instance(mgr, 'dw-port1', cfg, port))
            self.assertIsNot(mgr.get_instance('dw-port1'), first)
            with open(dwc.gen_conf_path('dw-port1')) as f:
                self.assertIn('TXDELAY 50\n', f.read())
        finally:
            dwc.CFG_data_path = orig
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
        if not display_ok():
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
        self.mgr.add_instance(direwolf.build_spec(self.inst()))
        pm = SimpleNamespace(ax25_ports={1: FakePort(1)}, get_multi_ch_master_ports=lambda: {},
                             get_dualPort_primary_PH=lambda port_id: None)
        # R56: the tab and its Dire Wolf view reach the core over the facade (settings.port_live, ext.*)
        import cfg.settings_ui_port  # noqa: F401
        import core.ext_process.ext_ui_port  # noqa: F401
        from settings_fake import settings_owner
        self.main = settings_owner(port_manager=pm, get_ext_process=lambda: self.mgr, get_mcast_server=lambda: None)
        self.main.style_name = 'default'
        self.main.switch_mcast_chb = lambda *a: None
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
        # KOORDINATION>DIREWOLF-65: the field's label and the reason in the GUI language, not 'exe: ...'
        get = self.tab._get
        self.assertIn(f"{get('dw_exe')}: {get('dw_why_abs')}", self.tab.error_lines())
        self.assertFalse(any('exe:' in line for line in self.tab.error_lines()))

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

    def _call(self, what, name, *args):
        self.calls.append((what, name) + args)
        self.release.wait(5)

    def start(self, name):
        self._call('start', name)

    def stop(self, name):
        self._call('stop', name)

    def restart(self, name):
        self._call('restart', name)

    def end_leftover(self, name, pid):
        self._call('end_leftover', name, pid)
        return 'ended'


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
        import core.ext_process.ext_ui_port  # noqa: F401  (registers ext.*)
        from settings_fake import settings_owner
        self.mgr = _FakeMgr()
        self.mgr.release.set()              # R56: the commands run at once (the core's ext.* on the fake manager)
        self.reinit = []
        self.win = settings_owner(get_ext_process=lambda: self.mgr)
        self.fake_tab = SimpleNamespace(
            _get=lambda key: STR_TABLE[key][1],
            set_need_reinit=lambda: self.reinit.append(1),
            _main_cl=self.win,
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

    def test_focus_field_p99(self):
        """ P99 (DEV-GUI-2): the hint button brings the FEC field forward; it sets and switches nothing """
        import core.ext_process.direwolf_gen as dwg
        from tkinter import ttk
        from gui.settings.port_settings.direwolf_views import DirewolfView
        self.assertFalse(self.view.focus_field('fx25tx'))           # own conf: the field is not shown
        self.assertFalse(self.view.focus_field('nope'))
        nb = ttk.Notebook(self.frame)
        nb.grid(row=1, column=0)
        first, gen = ttk.Frame(nb), ttk.Frame(nb)
        nb.add(first, text='a')
        nb.add(gen, text='b')
        left, right = ttk.Frame(first), ttk.Frame(self.frame)
        left.grid(row=0, column=0)
        form = dm.dw_form(self.inst(conf=''))
        form['conf_mode'] = dwg.CONF_MODE_POPT
        view = DirewolfView(self.fake_tab, left, right, 0, form, gen_page=gen, show_page=lambda on: None)
        self.addCleanup(view.stop)
        before = (view._vars['g_fx25tx'].get(), view._vars['conf_mode'].get())
        self.assertEqual(nb.select(), str(first))
        self.assertTrue(view.focus_field('il2ptx'))
        self.assertEqual(nb.select(), str(gen))
        self.assertTrue(view.focus_field('fx25tx'))
        self.assertEqual((view._vars['g_fx25tx'].get(), view._vars['conf_mode'].get()), before)
        self.assertEqual(self.reinit, [])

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
        def yes_but_changed(*_a, **_kw):               # leftover changes while the dialog is open
            self.mgr.inst.snap['leftover_pid'] = 4712
            return True
        with mock.patch.object(dv.messagebox, 'askyesno', side_effect=yes_but_changed):
            self.view._end_leftover()
        self.assertEqual([c for c in self.win.ui_client.calls if not c[0].startswith('ext.dw_')],
                         [('ext.end_leftover', {'name': 'dw-port1', 'pid': 4711})])
        self.assertEqual(self.mgr.calls, [('end_leftover', 'dw-port1', 4711)])   # the confirmed PID

    def test_mode_switch_shows_gen_frame(self):
        self.assertFalse(self.view.gen_frame.winfo_manager())
        self.assertEqual(str(self.view._conf_entry.cget('state')), 'normal')
        self.view._vars['conf_mode'].set('popt')
        self.view._update_mode()
        self.assertEqual(self.view.gen_frame.winfo_manager(), 'grid')
        self.assertEqual(str(self.view._conf_entry.cget('state')), 'disabled')
        texts = [c.cget('text') for c in self.view._hint_frame.winfo_children()]
        self.assertTrue(any('data/ext_process' in t for t in texts))
        form = {}
        self.view.sync(form)
        self.assertEqual(form['conf_mode'], 'popt')
        self.assertEqual(form['g_modem'], '1200')
        self.view._vars['conf_mode'].set('own')
        self.view._update_mode()
        self.assertFalse(self.view.gen_frame.winfo_manager())

    def test_kiss_values_shown_not_editable(self):
        self.fake_tab.port_setting.update(parm_kiss_TXD=25, parm_kiss_Pers=192, parm_kiss_Slot=5,
                                          parm_kiss_Tail=3, parm_kiss_F_Duplex=0)
        self.view._vars['conf_mode'].set('popt')
        self.view._update_mode()
        self.assertIn('TXDELAY 25, PERSIST 192, SLOTTIME 5, TXTAIL 3, FULLDUP OFF',
                      self.view._kiss_label.cget('text'))
        form = {}
        self.view.sync(form)
        self.assertNotIn('g_txdelay', form)
        self.assertNotIn('g_fulldup', form)
        self.assertIn('g_dwait', form)

    def test_show_audio(self):
        self.view.show_audio([('plughw:1,0', 'USB Audio')], '')
        self.assertEqual(list(self.view._adevice.cget('values')), ['plughw:1,0'])
        self.assertIn('plughw:1,0: USB Audio', self.view._audio_label.cget('text'))
        self.view.show_audio([], 'not_found')
        self.assertIn('arecord', self.view._audio_label.cget('text'))

    def test_scan_audio_over_core(self):
        """ CONFIG-97 F7: 'Find devices' asks the core (ext.dw_audio), the view runs no program itself """
        from core.ext_process import direwolf_conf
        from settings_fake import answer_jobs
        ext_ui_port._AUDIO.clear()
        with patch.object(direwolf_conf, 'list_audio_devices', return_value=([('plughw:2,0', 'X')], '')) as scan:
            self.view._scan_audio()
            self.assertEqual(str(self.view._scan_btn.cget('state')), 'disabled')
            answer_jobs(self.win)
        self.assertEqual([c.kwargs['tool'] for c in scan.call_args_list], ['arecord', 'aplay'])   # R77: TX list
        self.assertEqual(self.win.ui_client.queries[-1][0], 'ext.dw_audio')
        self.assertIsNone(self.view._audio_job)
        self.assertEqual(str(self.view._scan_btn.cget('state')), 'normal')
        self.assertEqual(list(self.view._adevice.cget('values')), ['plughw:2,0'])
        self.assertEqual(list(self.view._adevice_out.cget('values')), ['', 'plughw:2,0'])   # '' = same as RX
        # counter-check: without a core no program runs and the view says it failed
        self.fake_tab._main_cl = SimpleNamespace()
        with patch.object(direwolf_conf, 'list_audio_devices') as scan:
            self.view._scan_audio()
        scan.assert_not_called()
        self.assertIn(STR_TABLE_DIREWOLF['dw_audio_failed'][1], self.view._audio_label.cget('text'))

    def test_preview_window(self):
        self.fake_tab.port_setting.update(parm_StationCalls=['MD1ABC'], parm_PortParm=('127.0.0.1', 10095))
        self.view._vars['conf_mode'].set('popt')
        self.view._preview()
        win = self.view._preview_win
        text = [c for c in win.winfo_children() if c.winfo_class() == 'Text'][0].get('1.0', 'end')
        self.assertIn('KISSPORT 10095', text)
        self.view._preview()                            # DEV-GUI review: reuse, never a second window
        self.assertFalse(win.winfo_exists())
        win2 = self.view._preview_win
        self.assertEqual(sum(1 for c in self.view.prog_frame.winfo_children()
                             if c.winfo_class() == 'Toplevel' and c.winfo_exists()), 1)
        self.view.stop()                                # closing the settings closes the preview
        self.assertFalse(win2.winfo_exists())
        self.assertIsNone(self.view._preview_win)

    def test_double_click_one_job(self):
        from settings_fake import answer_jobs
        self.view._refresh()
        self.view._action('start')
        self.view._action('start')
        self.assertEqual(self.states(), dict(start='disabled', stop='disabled', restart='disabled'))
        self.view._refresh()                             # no answer of the core yet: stays disabled
        self.assertEqual(self.states(), dict(start='disabled', stop='disabled', restart='disabled'))
        answer_jobs(self.win)
        self.view._refresh()
        self.assertEqual(self.mgr.calls, [('start', 'dw-port1')])
        self.assertEqual(self.states()['start'], 'normal')

    def test_action_error_logged_and_released(self):
        """ the core answered with an error: logged, the buttons are free again """
        from settings_fake import answer_jobs
        self.view._action('stop')
        self.assertIsNotNone(self.view._busy)
        from cfg.logger_config import logger
        with self.assertLogs(logger, 'ERROR') as cm:
            answer_jobs(self.win, ok=False, error='x')
        self.assertTrue(any("stop 'dw-port1': x" in r.getMessage() for r in cm.records))
        self.view._refresh()
        self.assertIsNone(self.view._busy)

    def test_no_core_no_job(self):
        """ counter-check: without a client nothing is sent and the buttons stay free """
        self.fake_tab._main_cl = SimpleNamespace()
        self.view._action('start')
        self.assertIsNone(self.view._busy)
        self.assertEqual(self.mgr.calls, [])

    def test_conf_typed_by_hand_updates_hints(self):
        def texts():
            return ' '.join(w.cget('text') for w in self.view._hint_frame.winfo_children())
        self.assertNotIn('10095', texts())
        self.assertTrue(self.view._conf_entry.bind('<FocusOut>'))
        self.assertTrue(self.view._conf_entry.bind('<Return>'))
        self.view._vars['conf'].set(self.conf)
        self.view._show_hints()
        self.assertNotIn('10095', texts())                  # the core's answer is still coming
        from settings_fake import answer_jobs
        answer_jobs(self.win)
        self.assertIn('10095', texts())
        self.assertIn(('ext.dw_conf', {'path': self.conf}), self.win.ui_client.queries)

    def test_var_change_needs_reinit(self):
        self.assertEqual(self.reinit, [])
        self.view._vars['extra_args'].set('-q d')
        self.view._vars['restart'].set(False)
        self.assertEqual(len(self.reinit), 2)


if __name__ == '__main__':
    unittest.main()


class TestDocSecondChannel(unittest.TestCase):
    """ Lückenprüfung L1: the example of doc/anleitungen/direwolf_zweiter_kanal.md is a conf the port settings accept """
    def test_example_conf(self):
        import tempfile
        from core.ext_process import direwolf_conf as dwc
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, 'doc', 'anleitungen', 'direwolf_zweiter_kanal.md'), encoding='utf-8') as f:
            text = f.read()
        example = text.split('```\n', 2)[1].split('```', 1)[0]
        self.assertEqual(dwc.conf_channels(example), {0, 1})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'direwolf.conf')
            with open(path, 'w') as f:
                f.write(example)
            info, err = direwolf.read_conf(path)
            self.assertIsNotNone(info, err)
            self.assertEqual(info.warnings(), [])
            self.assertEqual(info.kiss_port, 10094)
            keys = [k for _t, k, _a in dm.conf_hints(dict(conf=path), None, _Files.conf_answer(path))]
            self.assertIn('dw_hint_channels', keys)
        for call in ('MD1ABC', 'MD1ABC-1'):
            self.assertIn(call, example)
