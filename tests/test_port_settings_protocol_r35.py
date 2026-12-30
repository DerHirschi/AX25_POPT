"""
R35: EAX.25 and DAMA parameters of a port in schema and port window.
* schema (cfg/schema/ax25.py): every parm_eax_* / parm_dama_* key of the port defaults described, limits from the
  drivers (eax_config.EAX_LIMITS, dama_slave/dama_master.RANGES), defaults inside the limits;
* parm_dev_backoff_max: limit 1-30 in PORT_LIMITS, the driver reads it from there;
* model (gui/settings/port_settings/protocol_model.py via model.py): round trip form <-> cfg, unchanged port saves
  byte-identical (also odd stored values), errors per field, hidden for ports without AX.25 parameters;
* texts in every language; the tab (Tk, skipped without a display): main values visible, expert part hidden
  until switched on, save, DAMA master hint.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import pickle
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_l3.eax_config import EAX_LIMITS, EAX_MODES, normalize_eax_cfg
from ax25.ax25_ports import dama_master, dama_slave
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as schema
from fnc.str_fnc import get_strTab
from gui.settings.port_settings import model, protocol_model as pm
from tests.display_ok import display_ok

KEYS = tuple(key for key in getNew_port_cfg() if key.startswith(('parm_eax_', 'parm_dama_')))
LANGS = range(11)


def port_cfg(typ='KISSTCP', **extra):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='VHF', parm_PortTyp=typ, parm_PortParm=('192.0.2.1', 10093))
    cfg.update(extra)
    return cfg


def saved(cfg):
    """ as the port window saved it once (other parts may normalize their own keys) """
    cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])
    return cfg


class TestSchema(unittest.TestCase):
    def setUp(self):
        self.entries = {e['path'].rsplit('.', 1)[1]: e for e in schema.ENTRIES}

    def test_every_key_described(self):
        self.assertEqual(len(KEYS), 24)             # P181: + dama_max_km, dama_unknown_ok
        # DEV-AX25 groups (PRIO 50 'Acknowledge', PRIO 9 L3 (2) 'UI gateway'): tests/test_ax25_ack_p50.py,
        # tests/test_ax25_ui_gateway_p9.py
        self.assertEqual(set(KEYS), {key for field, key in pm.FIELDS
                                     if (field, key) not in pm.EXPERT_AX25 + pm.EXPERT_RNR + pm.AX25_TIMER
                                     + pm.AX25_DCD + pm.AX25_PTT + pm.AX25_CARRIER})  # r53, R71 (DCD:
        # test_gui_port_dcd_gpio_p99, PTT GPIO R79: test_ptt_gpio_r79, carrier R83 N3: test_carrier_n3_r83)
        for key in KEYS:
            entry = self.entries[key]
            self.assertFalse(entry['remote'], key)
            self.assertTrue(entry['restart'], key)
            self.assertEqual(entry['protect'], 'access_port', key)
            self.assertTrue(entry['help'][0] and entry['help'][1], key)
            self.assertTrue(entry['group'] in ('ax25.eax', 'ax25.dama_slave', 'ax25.dama_master'), key)

    def test_limits_from_the_drivers(self):
        for key, (_default, low, high) in EAX_LIMITS.items():
            self.assertEqual(self.entries[key]['range'], (low, high), key)
        for module in (dama_slave, dama_master):
            for key, limits in module.RANGES.items():
                self.assertEqual(self.entries['parm_' + key]['range'], limits, key)
        self.assertEqual(EAX_LIMITS['parm_eax_burst_max_s'][2], 120.0)
        # P181: the distance limit of the driver (dama_const, not in DAMA_SLAVE_RANGES yet)
        from ax25.ax25_ports.dama_const import DAMA_SLAVE_MAX_KM_RANGE
        self.assertEqual(self.entries['parm_dama_max_km']['range'], DAMA_SLAVE_MAX_KM_RANGE)

    def test_defaults_inside_the_limits(self):
        defaults = getNew_port_cfg()
        for key in KEYS:
            entry = self.entries[key]
            if entry['range']:
                low, high = entry['range']
                self.assertTrue(low <= defaults[key] <= high, key)
                self.assertEqual(entry['type'], 'float' if isinstance(defaults[key], float) else 'int', key)

    def test_choices(self):
        self.assertEqual(tuple(v for v, _n in self.entries['parm_eax_mode']['choices']), EAX_MODES)
        self.assertEqual(tuple(v for v, _n in self.entries['parm_dama_slave_mode']['choices']),
                         dama_slave.DAMA_SLAVE_MODES)
        names = dict(self.entries['parm_eax_mode']['choices'])
        self.assertEqual([names[m][0] for m in EAX_MODES], ['nie', 'nur wenn Gegenstelle', 'bevorzugt', 'nur EAX'])
        self.assertEqual(self.entries['parm_dama_masters']['item_type'], 'call')

    def test_driver_clamps_burst(self):
        self.assertEqual(normalize_eax_cfg(dict(parm_eax_burst_max_s=500.0))['parm_eax_burst_max_s'], 120.0)


class TestBackoffLimit(unittest.TestCase):
    def test_limit_matches_the_backoff_steps(self):
        from ax25.ax25_ports.ax25Port import AX25Port, RECONNECT_BACKOFF_S
        self.assertEqual(PORT_LIMITS['parm_dev_backoff_max'], (1, RECONNECT_BACKOFF_S[-1]))
        port = object.__new__(AX25Port)
        for value, expected in ((3600, 30.0), (0, 1.0), (5, 5.0), ('x', 30.0)):
            port._port_cfg = {'parm_dev_backoff_max': value}
            self.assertEqual(port._backoff_max(), expected, value)

    def test_window_refuses_above_30_but_keeps_old_value(self):
        cfg = port_cfg(parm_dev_backoff_max=600)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_dev_backoff_max'], 600)            # unchanged: not rewritten
        form = model.form_from_cfg(cfg)
        form['device']['dev_backoff'] = '31'
        _new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [('dev_backoff', 'tn_err_range', (1, 30))])


class TestModel(unittest.TestCase):
    def test_shown_for_radio_ports_only(self):
        for choice in ('KISSTCP', 'KISSSER', 'AXIP', 'AGWPE-TCP', 'AX25KERNEL', 'DIREWOLF', 'INTERN'):
            self.assertTrue(pm.shows(model.groups_of(choice)), choice)
        for choice in (model.TELNET_TYPE, model.TNC2EMU_TYPE):
            self.assertFalse(pm.shows(model.groups_of(choice)), choice)

    def test_form_of_defaults(self):
        form = model.form_from_cfg(port_cfg())['protocol']
        self.assertEqual(form['eax_mode'], 'accept')
        self.assertEqual(form['dama_slave_mode'], 'off')
        self.assertEqual(form['dama_masters'], '')
        self.assertEqual(form['dama_window_s'], '60')         # float shown without '.0'
        self.assertEqual(form['eax_burst_max_s'], '10')
        self.assertIs(form['dama_master'], False)

    def test_unchanged_port_byte_identical(self):
        for typ in ('KISSTCP', 'KISSSER', 'AXIP', 'AGWPE-TCP', 'AX25KERNEL'):
            with self.subTest(typ=typ):
                cfg = saved(port_cfg(typ))
                new, errors = model.collect(cfg, model.form_from_cfg(cfg))
                self.assertEqual(errors, [])
                self.assertEqual(pickle.dumps(new, 2), pickle.dumps(cfg, 2))

    def test_odd_stored_values_stay(self):
        cfg = port_cfg(parm_eax_mode=1, parm_eax_maxframe=200, parm_eax_burst_max_s=500, parm_dama_window_s=60,
                       parm_dama_master=0, parm_dama_masters=('db0abc',), parm_dama_n2=10.0)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        for key in ('parm_eax_mode', 'parm_eax_maxframe', 'parm_eax_burst_max_s', 'parm_dama_window_s',
                    'parm_dama_master', 'parm_dama_masters', 'parm_dama_n2'):
            self.assertIs(new[key], cfg[key], key)

    def test_round_trip(self):
        cfg = saved(port_cfg())
        form = model.form_from_cfg(cfg)
        form['protocol'].update(eax_mode='try', eax_maxframe='63', eax_fallback_tries='3', eax_burst_max_s='2,5',
                                eax_dm_fallback=False, eax_xid=False, eax_xid_answer_s='120', dama_slave_mode='fixed',
                                dama_masters='md1abc-3, md2xyz md1abc-3', dama_min_frames='5', dama_window_s='30',
                                dama_lost_s='90.5', dama_back_s='0', dama_master=True, dama_tout_s='0.5',
                                dama_max_prio='20', dama_idle_after_s='1200', dama_idle_poll_s='30',
                                dama_pause_every_s='0', dama_n2='5', dama_max_poll_violations='3',
                                dama_mc_rotation=False, dama_max_km='150', dama_unknown_ok=False)
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        expected = dict(parm_eax_mode='try', parm_eax_maxframe=63, parm_eax_fallback_tries=3, parm_eax_burst_max_s=2.5,
                        parm_eax_xid_answer_s=120,
                        parm_eax_dm_fallback=False, parm_eax_xid=False, parm_dama_slave_mode='fixed',
                        parm_dama_masters=['MD1ABC-3', 'MD2XYZ'], parm_dama_min_frames=5, parm_dama_window_s=30.0,
                        parm_dama_lost_s=90.5, parm_dama_back_s=0.0, parm_dama_master=True, parm_dama_tout_s=0.5,
                        parm_dama_max_prio=20, parm_dama_idle_after_s=1200.0, parm_dama_idle_poll_s=30.0,
                        parm_dama_pause_every_s=0.0, parm_dama_n2=5, parm_dama_max_poll_violations=3,
                        parm_dama_mc_rotation=False, parm_dama_max_km=150, parm_dama_unknown_ok=False)
        self.assertEqual({key: new[key] for key in KEYS}, expected)
        for key, value in expected.items():
            self.assertIs(type(new[key]), type(value), key)
        # and back: the form of the saved config gives the same config again
        again, errors = model.collect(new, model.form_from_cfg(new))
        self.assertEqual(errors, [])
        self.assertEqual(pickle.dumps(again, 2), pickle.dumps(new, 2))
        # the drivers take the values as they are
        self.assertEqual(dama_slave.dama_cfg_from_port(new)['dama_masters'], ['MD1ABC-3', 'MD2XYZ'])
        self.assertEqual(dama_master.dama_master_cfg_from_port(new)['dama_tout_s'], 0.5)
        slave = dama_slave.dama_cfg_from_port(new)          # P181: the driver reads the two new keys as saved
        self.assertEqual((slave['dama_max_km'], slave['dama_unknown_ok']), (150, False))

    def test_errors(self):
        cfg = port_cfg()
        for field, value, error in (('eax_maxframe', '64', 'tn_err_range'), ('eax_maxframe', '1.5', 'tn_err_number'),
                                    ('eax_burst_max_s', '0.4', 'tn_err_range'), ('eax_burst_max_s', 'x', 't2e_err_float'),
                                    ('dama_tout_s', '10.5', 'tn_err_range'), ('dama_n2', '', 'tn_err_number'),
                                    ('dama_masters', 'MD1ABC TOOLONGCALL', 't2e_err_call'),
                                    ('dama_max_km', '20001', 'tn_err_range'), ('dama_max_km', '-1', 'tn_err_range'),
                                    ('dama_max_km', '12.5', 'tn_err_number')):     # P181 counter-checks
            with self.subTest(field=field, value=value):
                form = model.form_from_cfg(cfg)
                form['protocol'][field] = value
                new, errors = model.collect(cfg, form)
                self.assertEqual([(f, e) for f, e, _a in errors], [(field, error)])
                key = pm.KEY_OF[field]
                self.assertEqual(new[key], cfg[key])
        form = model.form_from_cfg(cfg)
        form['protocol']['dama_tout_s'] = '11'
        self.assertEqual(model.collect(cfg, form)[1], [('dama_tout_s', 'tn_err_range', ('0', '10'))])
        form['protocol'].update(dama_tout_s='1', dama_masters='MD1ABC BAD!')
        self.assertEqual(model.collect(cfg, form)[1], [('dama_masters', 't2e_err_call', ('BAD!',))])

    def test_hidden_for_telnet(self):
        cfg = port_cfg(model.TELNET_TYPE)
        form = model.form_from_cfg(cfg)
        form['protocol'].update(eax_mode='only', dama_n2='x')
        new, errors = model.collect(cfg, form)
        self.assertEqual([e for e in errors if e[0] in pm.KEY_OF], [])
        self.assertEqual(new['parm_eax_mode'], 'accept')

    def test_dama_master_effective(self):
        self.assertTrue(pm.dama_master_effective(dict(dama_master=True, dama_slave_mode='off')))
        self.assertFalse(pm.dama_master_effective(dict(dama_master=True, dama_slave_mode='auto')))
        self.assertFalse(pm.dama_master_effective(dict(dama_master=False, dama_slave_mode='off')))

    def test_expert_opens_with_changed_fine_value(self):
        self.assertFalse(pm.expert_changed(port_cfg()))
        self.assertFalse(pm.expert_changed(port_cfg(parm_eax_mode='try', parm_dama_master=True)))
        self.assertTrue(pm.expert_changed(port_cfg(parm_dama_n2=5)))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        keys = ['t2e_grp_protocol', 't2e_proto_expert', 't2e_grp_eax', 't2e_grp_dama_slave', 't2e_grp_dama_master',
                't2e_dama_master_on', 't2e_dama_master_slave_wins', 't2e_err_float', 't2e_err_call']
        for field, _key in pm.FIELDS:
            keys += [f't2e_{field}', f't2e_{field}_tip']
        for field, values in pm.CHOICES.items():
            keys += [f't2e_{field}_{value}' for value in values]
        for key in keys:
            texts = [get_strTab(key, lang) for lang in LANGS]
            self.assertTrue(all(texts), key)
            if key.endswith('_tip') or key in ('t2e_proto_expert', 't2e_err_float', 't2e_dama_master_on'):
                self.assertNotIn(texts[1], texts[2:], f'{key}: not translated')
        for lang in LANGS:
            self.assertIn('{}', get_strTab('t2e_err_call', lang))


class TestTab(unittest.TestCase):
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

    def make_tab(self, cfg):
        from cfg.popt_config import POPT_CFG
        saved(cfg)
        cfg_patch = patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': {1: cfg}})
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        mgr = MagicMock()
        mgr.get_all_ports_f_cfg.return_value = {}
        mgr.get_multi_ch_master_ports.return_value = {}
        mgr.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = mgr
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default',
                               switch_mcast_chb=lambda *a: None)
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        nb = ttk.Notebook(self.root)
        self.addCleanup(nb.destroy)
        self.setting = POPT_CFG._config['port_cfgs'][1]
        tab = PortSetTab(main, self.setting, nb, 1)
        nb.add(tab.tab, text='Port 1')
        return tab

    def test_main_visible_expert_hidden_and_save_unchanged(self):
        tab = self.make_tab(port_cfg())
        for field, _key in pm.FIELDS:
            self.assertIn(f'p_{field}', tab._vars)
        self.assertTrue(str(tab._proto_expert).startswith(str(tab._host) + '.'))
        self.assertFalse(tab._proto_expert.winfo_manager())          # expert part hidden
        tab._vars['p_expert'].set(True)
        tab._show_proto_expert()
        self.assertEqual(tab._proto_expert.winfo_manager(), 'grid')
        before = pickle.dumps(dict(self.setting), 2)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(pickle.dumps(dict(self.setting), 2), before)
        self.assertFalse(tab.need_reinit())

    def test_expert_open_when_fine_value_set(self):
        tab = self.make_tab(port_cfg(parm_dama_n2=5))
        self.assertEqual(tab._proto_expert.winfo_manager(), 'grid')

    def test_values_saved_and_master_hint(self):
        tab = self.make_tab(port_cfg())
        names = [get_strTab(f't2e_eax_mode_{m}', 0) for m in EAX_MODES] + \
                [get_strTab(f't2e_eax_mode_{m}', 1) for m in EAX_MODES]
        self.assertIn(tab._vars['p_eax_mode'].get(), names)
        tab._vars['p_eax_mode'].set(tab._get('t2e_eax_mode_try'))
        tab._vars['p_dama_masters'].set('md1abc-1')
        tab._vars['p_dama_n2'].set('7')
        tab._vars['p_dama_master'].set(True)
        tab._on_protocol()
        self.assertTrue(tab._dama_master_hint.cget('text').endswith(tab._get('t2e_dama_master_on')))
        tab._vars['p_dama_slave_mode'].set(tab._get('t2e_dama_slave_mode_auto'))
        tab._on_protocol()
        self.assertTrue(tab._dama_master_hint.cget('text').endswith(tab._get('t2e_dama_master_slave_wins')))
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual((self.setting['parm_eax_mode'], self.setting['parm_dama_masters'],
                          self.setting['parm_dama_n2'], self.setting['parm_dama_master'],
                          self.setting['parm_dama_slave_mode']), ('try', ['MD1ABC-1'], 7, True, 'auto'))
        self.assertTrue(tab.need_reinit())

    def test_bad_value_names_the_field(self):
        tab = self.make_tab(port_cfg())
        before = dict(self.setting)
        tab._vars['p_dama_tout_s'].set('99')
        self.assertFalse(tab.set_vars_to_cfg())
        self.assertEqual(self.setting, before)
        labels = tuple(get_strTab('t2e_dama_tout_s', lang) for lang in (0, 1))
        self.assertTrue(any(line.startswith(labels) for line in tab.error_lines()), tab.error_lines())

    def test_telnet_has_no_protocol_part(self):
        tab = self.make_tab(port_cfg())
        tab._type_var.set(model.TELNET_TYPE)
        tab._on_type_change()
        self.assertNotIn('p_eax_mode', tab._vars)


if __name__ == '__main__':
    unittest.main()
