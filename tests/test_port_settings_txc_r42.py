import cli  # noqa: F401
"""R42 (B-0141, B-0475, AX-HT1): port settings for the TX confirmation (port key parm_tx_confirm, Dire Wolf
instance switch tx_confirm) and the T1 limits parm_T1_max / parm_T1_jitter next to parm_T1_min.
Spec doc/protokolle/TX_BESTAETIGUNG.md §6. Calls, paths and ports are invented; Dire Wolf is never run."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.string_tab import STR_TABLE
from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from core.ext_process.manager import ExtProcessManager
from core.ext_process import direwolf
from gui.settings.port_settings import direwolf_model as dm
from gui.settings.port_settings import model
from tests.test_direwolf_port_settings import FakePort, _Files, port_cfg
from tests.display_ok import display_ok


def _cfg(**kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='P1', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
    cfg.update(kw)
    return cfg


class TestT1Fields(unittest.TestCase):
    def test_defaults_and_ranges_from_config(self):
        for field, key in model.T1_FIELDS:
            self.assertEqual(model.t1_default(field), int(getNew_port_cfg()[key]))
            self.assertEqual(model.t1_range(field), tuple(PORT_LIMITS[key]))

    def test_texts_from_schema(self):
        self.assertEqual(model.t1_texts('t1_max', 0)['label'], 'T1 höchstens')
        self.assertEqual(model.t1_texts('t1_max', 1)['label'], 'T1 at most')
        self.assertEqual(model.t1_texts('t1_max', 4)['unit'], 'ms')
        self.assertEqual(model.t1_texts('t1_jitter', 0)['unit'], '%')
        self.assertTrue(model.t1_texts('t1_jitter', 8)['help'])
        self.assertEqual(model.t1_min_texts(0), model.t1_texts('t1_min', 0))

    def test_form_shows_stored_or_factory(self):
        form = model.form_from_cfg(_cfg(parm_T1_max=60000, parm_T1_jitter=10))
        self.assertEqual((form['t1_max'], form['t1_jitter']), ('60000', '10'))
        cfg = _cfg()
        cfg.pop('parm_T1_max')
        cfg.pop('parm_T1_jitter')
        form = model.form_from_cfg(cfg)
        self.assertEqual(form['t1_max'], str(model.t1_default('t1_max')))
        self.assertEqual(form['t1_jitter'], str(model.t1_default('t1_jitter')))

    def test_old_port_without_keys_writes_nothing(self):
        cfg = _cfg()
        for key in ('parm_T1_min', 'parm_T1_max', 'parm_T1_jitter'):
            cfg.pop(key)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        for key in ('parm_T1_min', 'parm_T1_max', 'parm_T1_jitter'):
            self.assertNotIn(key, new)
        self.assertFalse(model.needs_reinit(cfg, new))

    def test_changed_values_written(self):
        cfg = _cfg()
        cfg.pop('parm_T1_max')
        form = model.form_from_cfg(cfg)
        form.update(t1_max=' 45000 ', t1_jitter='0')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual((new['parm_T1_max'], new['parm_T1_jitter']), (45000, 0))
        self.assertTrue(model.needs_reinit(cfg, new))

    def test_errors_number_and_range(self):
        for field in ('t1_max', 't1_jitter'):
            low, high = model.t1_range(field)
            for text, error in (('x', 'tn_err_number'), ('', 'tn_err_number'), (str(low - 1), 'tn_err_range'),
                                (str(high + 1), 'tn_err_range')):
                with self.subTest(field=field, text=text):
                    form = model.form_from_cfg(_cfg())
                    form[field] = text
                    _new, errors = model.collect(_cfg(), form)
                    self.assertIn((field, error), [(e[0], e[1]) for e in errors])
            form = model.form_from_cfg(_cfg())
            form[field] = str(high)
            _new, errors = model.collect(_cfg(), form)
            self.assertEqual(errors, [])


class TestTxConfirmModel(_Files):
    def dw_port(self, **kw):
        return _cfg(parm_ext_instance='dw-port1', parm_PortParm=('127.0.0.1', 10095), **kw)

    def collect(self, cfg, value=None):
        form = model.form_from_cfg(cfg)
        form['direwolf'].update(exe=self.exe, conf=self.conf)
        if value is not None:
            form['direwolf']['port_tx_confirm'] = value
        with patch.object(dm, '_ext_cfgs', return_value=[self.inst()]):
            return model.collect(cfg, form)

    def test_missing_key_is_off_and_stays_missing(self):
        cfg = self.dw_port()
        cfg.pop(model.TX_CONFIRM_KEY, None)
        self.assertEqual(model.form_from_cfg(cfg)['direwolf']['port_tx_confirm'], 'off')
        new, errors = self.collect(cfg)
        self.assertEqual(errors, [])
        self.assertNotIn(model.TX_CONFIRM_KEY, new)

    def test_ptt_written_and_back_to_off(self):
        cfg = self.dw_port()
        cfg.pop(model.TX_CONFIRM_KEY, None)
        new, errors = self.collect(cfg, 'ptt')
        self.assertEqual(errors, [])
        self.assertEqual(new[model.TX_CONFIRM_KEY], 'ptt')
        new, _errors = self.collect(dict(cfg, parm_tx_confirm='ptt'), 'off')
        self.assertEqual(new[model.TX_CONFIRM_KEY], 'off')

    def test_stored_queue_calc_kept_and_offered(self):
        cfg = self.dw_port(parm_tx_confirm='queue_calc')
        self.assertEqual(model.tx_confirm_choices(cfg), ('off', 'ptt', 'queue_calc'))
        new, _errors = self.collect(cfg)
        self.assertEqual(new[model.TX_CONFIRM_KEY], 'queue_calc')
        self.assertEqual(model.tx_confirm_choices(self.dw_port()), ('off', 'ptt'))

    def test_unknown_value_from_form_ignored(self):
        cfg = self.dw_port(parm_tx_confirm='ptt')
        new, _errors = self.collect(cfg, 'bogus')
        self.assertEqual(new[model.TX_CONFIRM_KEY], 'ptt')

    def test_other_port_kinds_untouched(self):
        cfg = _cfg(parm_tx_confirm='ptt')
        form = model.form_from_cfg(cfg)
        form['direwolf']['port_tx_confirm'] = 'off'           # not shown for KISSTCP: not applied
        new, _errors = model.collect(cfg, form)
        self.assertEqual(new[model.TX_CONFIRM_KEY], 'ptt')

    def dw_form(self, port='ptt', switch=False, extra=''):
        form = dm.dw_form(self.inst(tx_confirm=switch, extra_args=[]))
        form.update(port_tx_confirm=port, extra_args=extra)
        return form

    def test_hints(self):
        hints = dm.txc_hints
        nolines = [('wait', 'dw_txc_hint_nolines', ())]
        self.assertEqual(hints(self.dw_form('off')), [])
        self.assertEqual(hints(self.dw_form('ptt', switch=True)), [])
        self.assertEqual(hints(self.dw_form('ptt')), nolines)
        for extra in ('-d o', '-dxo', "-a 10 -d 'o'"):
            self.assertEqual(hints(self.dw_form('ptt', extra=extra)), [], extra)
        self.assertEqual(hints(self.dw_form('ptt', extra='-d x')), nolines)
        self.assertEqual(hints(self.dw_form('ptt', extra="'-d")), nolines)          # broken quoting: no crash
        self.assertEqual(hints(self.dw_form('ptt', switch=True), dict(parm_kiss_F_Duplex=1)),
                         [('wait', 'dw_txc_hint_duplex', ())])
        self.assertEqual(hints(self.dw_form('off'), dict(parm_kiss_F_Duplex=1)), [])

    def test_save_instance_round_trip(self):
        for stored in (False, True):
            for ticked in (False, True):
                with self.subTest(stored=stored, ticked=ticked):
                    store = MagicMock()
                    store.get_ext_process_cfg.return_value = [self.inst(tx_confirm=stored)]
                    saved = []
                    store.set_ext_process_cfg.side_effect = lambda lst: (
                        saved.append(lst), setattr(store.get_ext_process_cfg, 'return_value', lst))
                    form = dict(direwolf=self.dw_form('ptt', switch=ticked))
                    changed = dm.save_instance(form, store, self.dw_port())
                    self.assertIs(saved[-1][0]['tx_confirm'], ticked)
                    self.assertEqual(changed, stored != ticked)

    def test_new_port_type_defaults(self):
        """ DEV-AX25 294445e7: a new KISS / Dire Wolf port gets 'ptt' when the type is chosen, AXIP 'off' """
        cfg = model.apply_type_defaults(getNew_port_cfg(), 'DIREWOLF')
        self.assertEqual(model.tx_confirm_of(cfg), 'ptt')
        model.apply_type_defaults(cfg, 'AXIP')
        self.assertEqual(model.tx_confirm_of(cfg), 'off')

    def test_texts_in_all_languages(self):
        keys = [k for k in STR_TABLE_DIREWOLF if k.startswith('dw_txc')]
        self.assertEqual(len(keys), 9)      # R79 S2: dw_txc_gpio
        for key in keys:
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)
            self.assertNotEqual(STR_TABLE[key][0], STR_TABLE[key][1], key)
            if key != 'dw_txc_queue_calc':
                self.assertNotIn(STR_TABLE[key][1], STR_TABLE[key][2:], key)   # translated, no EN fallback


class TestTxConfirmTab(_Files):
    """ the port tab of a Dire Wolf port: selection + switch on the program tab, saved to port and instance """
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

    def make(self, inst_kw=None, **port_kw):
        from cfg.popt_config import POPT_CFG
        inst = self.inst(**(inst_kw or {}))
        self.cfg_patch = patch.dict(POPT_CFG._config, {
            'stat_cfgs': {},
            'port_cfgs': {1: port_cfg(1, 'KISSTCP', ('127.0.0.1', 10095), parm_ext_instance='dw-port1', **port_kw)},
            'ext_process': [inst],
        })
        self.cfg_patch.start()
        self.mgr = ExtProcessManager(probe=lambda h, p: False, popen=MagicMock())
        self.mgr.add_instance(direwolf.build_spec(inst))
        pm = MagicMock()
        pm.get_all_ports_f_cfg.return_value = {1: FakePort(1)}
        pm.get_multi_ch_master_ports.return_value = {}
        pm.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = pm
        popt.get_ext_process.return_value = self.mgr
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        self.main = main
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        self.nb = ttk.Notebook(self.root)
        self.setting = POPT_CFG._config['port_cfgs'][1]
        self.tab = PortSetTab(main, self.setting, self.nb, 1)
        self.nb.add(self.tab.tab, text='Port 1')
        self.view = self.tab._dw_view
        return POPT_CFG

    def tearDown(self):
        self.nb.destroy()
        self.cfg_patch.stop()
        self.mgr.shutdown(timeout=1)
        super().tearDown()

    def names(self):
        return [self.tab._get(f'dw_txc_{v}') for v in self.view._txc_values]

    def hint_texts(self):
        return ' '.join(str(w.cget('text')) for w in self.view._hint_frame.winfo_children())

    def test_shows_stored_values_and_save_unchanged(self):
        self.make(inst_kw=dict(tx_confirm=True), parm_tx_confirm='ptt')
        self.assertEqual(self.view._txc_var.get(), self.tab._get('dw_txc_ptt'))
        self.assertTrue(self.view._vars['tx_confirm'].get())
        before = dict(self.setting)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting, before)
        self.assertFalse(self.tab.need_reinit())

    def test_switch_on_both(self):
        popt_cfg = self.make(inst_kw=dict(tx_confirm=False))
        self.setting.pop('parm_tx_confirm', None)
        self.assertEqual(self.view._txc_var.get(), self.tab._get('dw_txc_off'))
        self.view._txc_var.set(self.tab._get('dw_txc_ptt'))
        self.assertIn(self.tab._get('dw_txc_hint_nolines'), self.hint_texts())
        self.view._vars['tx_confirm'].set(True)
        self.assertNotIn(self.tab._get('dw_txc_hint_nolines'), self.hint_texts())
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual(self.setting['parm_tx_confirm'], 'ptt')
        self.assertTrue(popt_cfg.get_ext_process_cfg()[0]['tx_confirm'])
        self.assertTrue(self.tab.need_reinit())

    def test_switch_off_instance_keeps_port(self):
        popt_cfg = self.make(inst_kw=dict(tx_confirm=True), parm_tx_confirm='ptt')
        self.view._vars['tx_confirm'].set(False)
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertFalse(popt_cfg.get_ext_process_cfg()[0]['tx_confirm'])
        self.assertEqual(self.setting['parm_tx_confirm'], 'ptt')

    def test_queue_calc_listed(self):
        self.make(parm_tx_confirm='queue_calc')
        self.assertIn(self.tab._get('dw_txc_queue_calc'), self.names())
        self.assertEqual(self.view._txc_var.get(), self.tab._get('dw_txc_queue_calc'))

    def test_new_port_shows_ptt(self):
        """ a new port (id < 0) chosen as Dire Wolf port: the selection shows the type default 'ptt' """
        self.make()
        from gui.settings.guiPortSettings import PortSetTab
        new_cfg = getNew_port_cfg()
        new_cfg.update(parm_PortNr=-1, parm_PortName='NEU')
        tab = PortSetTab(self.main, new_cfg, self.nb, -1)
        self.nb.add(tab.tab, text='new')
        tab._type_var.set('DIREWOLF')
        tab._on_type_change()
        self.assertEqual(tab._dw_view._txc_var.get(), tab._get('dw_txc_ptt'))
        self.assertEqual(new_cfg['parm_tx_confirm'], 'ptt')
        tab.destroy_win()

    def test_t1_fields_saved(self):
        self.make()
        self.tab._vars['t1_max'].set('60000')
        self.tab._vars['t1_jitter'].set('12')
        self.assertTrue(self.tab.set_vars_to_cfg(), self.tab.error_lines())
        self.assertEqual((self.setting['parm_T1_max'], self.setting['parm_T1_jitter']), (60000, 12))

    def test_t1_error_line_names_field(self):
        self.make()
        self.tab._vars['t1_jitter'].set('999')
        self.assertFalse(self.tab.set_vars_to_cfg())
        label = model.t1_texts('t1_jitter', self.tab._src.language())['label']
        self.assertTrue(any(line.startswith(label) for line in self.tab.error_lines()), self.tab.error_lines())


if __name__ == '__main__':
    unittest.main()
