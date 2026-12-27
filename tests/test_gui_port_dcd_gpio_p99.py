"""P99 B (KOORDINATION, schema DEV-AX25 9fcf3e082, check DEV-Direwolf 158a92a6e): the port settings set the source of
"channel busy" of a KISS port - Dire Wolf's DCD lines (factory), a GPIO input, off - and the GPIO values (pin,
active low, debounce, hold) on the AX.25 page under "Hold T1 on a foreign carrier"; the GPIO values only with
'gpio'. Saving checks the pin with edge_service.dcd_pin_problems (bus pin, automation GPIO and its rules, Dire Wolf's
PTT/DCD pins, another port) when source or pin changed; the answers of the real client come frozen
(core/ui_port/plain.freeze) and are thawed for it.
Counter checks: a non-KISS port has no such row, an unchanged stored conflict never blocks saving, not Dire Wolf's
own DCD output (direwolf_model dcd_gpio). Calls MD<n>xxx; no hardware."""
import cli  # noqa: F401  (import order: avoids circular imports)
import pickle
import unittest
from unittest.mock import patch

from core.ui_port.plain import freeze
from gui.settings.port_settings import protocol_model as pm

import test_port_settings_link_u4 as _u4

PIN, OTHER = 17, 22


def gpio_cfg(pin=OTHER):
    return {'pin_1': {'pin': pin, 'name': 'relay'}}


class TestModel(unittest.TestCase):
    def test_fields_defaults_and_save(self):
        cfg = _u4.port_cfg('KISSTCP')
        form = pm.form_of(cfg)
        self.assertEqual((form['dcd_source'], form['dcd_pin'], form['dcd_active_low'], form['dcd_debounce'],
                          form['dcd_hold']), ('dw_lines', '-1', True, '20', '100'))
        new, errors = {}, []
        pm.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), ({}, []))                       # unchanged: nothing written
        form.update(dcd_source='gpio', dcd_pin=str(PIN), dcd_active_low=False, dcd_debounce='30', dcd_hold='200')
        pm.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=PIN,
                                              parm_dcd_gpio_active_low=False, parm_dcd_gpio_debounce_ms=30,
                                              parm_dcd_gpio_hold_ms=200), []))

    def test_counter_check_limits_and_unknown_source(self):
        cfg = _u4.port_cfg('KISSTCP')
        form = dict(pm.form_of(cfg), dcd_debounce='1001', dcd_hold='x')
        new, errors = {}, []
        pm.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual(new, {})
        self.assertEqual(sorted(f for f, _k, _a in errors), ['dcd_debounce', 'dcd_hold'])
        cfg['parm_dcd_source'] = 'squelch?'
        self.assertEqual(pm.form_of(cfg)['dcd_source'], 'dw_lines')     # unknown: as the core reads it
        self.assertTrue(pm.dcd_shows({'kiss', 'ax25'}))
        self.assertFalse(pm.dcd_shows({'axip', 'ax25'}))
        self.assertNotIn('dcd_gpio', dict(pm.FIELDS))                     # Dire Wolf's own DCD output: not here


class TestPinCheck(unittest.TestCase):
    """ dcd_pin_errors with frozen answers (as from the real client) """

    def errors(self, pin=PIN, stored=None, ports=None, gpio=None, rules=None, ext=()):
        cfg = dict(_u4.port_cfg('KISSTCP'), **(stored or {}))
        form = dict(pm.form_of(cfg), dcd_source='gpio', dcd_pin=str(pin))
        return pm.dcd_pin_errors(1, form, cfg, freeze(ports or {1: cfg}), freeze(gpio or {}), freeze(rules or {}),
                                 freeze(list(ext)), get=lambda k: k)

    def test_free_pin(self):
        self.assertEqual(self.errors(), [])

    def test_conflicts_named(self):
        other = dict(_u4.port_cfg('KISSTCP'), parm_dcd_source='gpio', parm_dcd_gpio_pin=PIN)
        self.assertEqual(self.errors(ports={1: _u4.port_cfg('KISSTCP'), 2: other}),
                         [('dcd_pin', 't2e_err_dcd_pin', (str(PIN), 't2e_dcd_why_port'))])
        got = self.errors(gpio=gpio_cfg(PIN))                           # since 0e30d1dfb with its functions
        self.assertEqual(got[0][:2], ('dcd_pin', 't2e_err_dcd_pin'))
        self.assertEqual(got[0][2][0], str(PIN))
        self.assertTrue(got[0][2][1].startswith('t2e_dcd_why_gpio'), got)
        self.assertEqual(pm._dcd_why("popt_gpio: rule 'Door'", lambda k: k), "t2e_dcd_why_gpio (rule 'Door')")
        self.assertEqual(pm._dcd_why('chip', lambda k: k), 't2e_dcd_why_chip')
        self.assertEqual(pm._dcd_why('new_reason', lambda k: k), 'new_reason')    # unknown: as it comes
        ext = [{'name': 'dw1', 'profile': 'direwolf', 'gen': {'ptt_type': 'gpio', 'ptt_gpio': PIN}}]
        self.assertEqual(self.errors(ext=ext), [('dcd_pin', 't2e_err_dcd_pin', (str(PIN), 't2e_dcd_why_dw'))])
        self.assertEqual(self.errors(pin=2)[0][1:], ('t2e_err_dcd_pin', ('2', 't2e_dcd_why_bus')))   # I2C SDA
        self.assertEqual(self.errors(pin=-1), [('dcd_pin', 't2e_err_dcd_pin_none', ())])

    def test_counter_check_stored_conflict_and_other_sources(self):
        stored = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=PIN)
        self.assertEqual(self.errors(stored=stored, gpio=gpio_cfg(PIN)), [])     # unchanged: never blocks
        cfg = _u4.port_cfg('KISSTCP')
        for source in ('dw_lines', 'off'):
            form = dict(pm.form_of(cfg), dcd_source=source, dcd_pin=str(PIN))
            self.assertEqual(pm.dcd_pin_errors(1, form, cfg, freeze({1: cfg}), freeze(gpio_cfg(PIN))), [])


class TestTab(_u4.TestTab):
    for _n in [n for n in dir(_u4.TestTab) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def kiss_tab(self, gpio=None, **extra):
        from cfg.popt_config import POPT_CFG
        p = patch.dict(POPT_CFG._config, {'gpio_cfg': gpio or {}, 'automation_rules_cfg': {}})
        p.start()
        self.addCleanup(p.stop)
        return self.make_tab(_u4.port_cfg('KISSTCP', **extra))

    def test_row_under_the_t1_hold_gpio_values_only_with_gpio(self):
        tab = self.kiss_tab()
        names = [tab._get(f't2e_dcd_source_{v}') for v in pm.DCD_SOURCES]
        self.assertEqual(tab._vars['p_dcd_source'].get(), names[0])
        self.assertEqual(tab._dcd_box.winfo_manager(), '')                 # dw_lines: no GPIO values
        tab._vars['p_dcd_source'].set(names[1])
        tab._on_protocol()
        self.assertEqual(tab._dcd_box.winfo_manager(), 'grid')
        tab._vars['p_dcd_source'].set(names[2])
        tab._on_protocol()
        self.assertEqual(tab._dcd_box.winfo_manager(), '')

    def test_saved_and_pin_checked(self):
        tab = self.kiss_tab(gpio=gpio_cfg(PIN))
        before = pickle.dumps(dict(self.setting), 2)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(pickle.dumps(dict(self.setting), 2), before)     # untouched: byte-identical
        tab._vars['p_dcd_source'].set(tab._get('t2e_dcd_source_gpio'))
        tab._vars['p_dcd_pin'].set(str(PIN))
        self.assertFalse(tab.set_vars_to_cfg())                           # the automation's pin
        self.assertIn(tab._get('t2e_dcd_why_gpio'), ' '.join(tab.error_lines()))
        self.assertEqual(self.setting.get('parm_dcd_source', 'dw_lines'), 'dw_lines')    # nothing switched
        tab._vars['p_dcd_pin'].set(str(OTHER))
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual((self.setting['parm_dcd_source'], self.setting['parm_dcd_gpio_pin']), ('gpio', OTHER))

    def test_counter_check_no_row_on_axip(self):
        tab = self.make_tab(_u4.port_cfg('AXIP'))
        self.assertNotIn('p_dcd_source', tab._vars)
        self.assertIsNone(getattr(tab, '_dcd_box', None))


class TestFit(__import__('tests.test_gui_port_settings_scroll', fromlist=['_Tk'])._Tk):
    """ kein Scroll: the AX.25 page with the GPIO values shown (the widest case) fits both rooms, every language,
        10 % wider fonts, themes default and classic """

    def test_ax25_page_with_gpio_values_fits(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from unittest import mock
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        from tests.test_gui_port_settings_scroll import ROOMS
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in ('default', 'classic') if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for width, height in ROOMS:
                            top = self.window(width, height)
                            tab = self.tab_in(top, 'KISSTCP')
                            tab._vars['p_dcd_source'].set(tab._get('t2e_dcd_source_gpio'))
                            tab._on_protocol()
                            self.assertEqual(tab._dcd_box.winfo_manager(), 'grid')
                            tab._inner_nb.select(tab._inner_pages['pset_grp_ax25'])
                            self.settle(top)
                            rows += [(theme, lang, width, r) for r in guiCL_fit.overflow(top)]
                            top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        keys = [f't2e_{f}' for f, _k in pm.AX25_DCD] + [f't2e_{f}_tip' for f, _k in pm.AX25_DCD]
        keys += [f't2e_dcd_source_{v}' for v in pm.DCD_SOURCES] + list(pm.DCD_WHY.values())
        keys += ['t2e_dcd_why_port', 't2e_err_dcd_pin', 't2e_err_dcd_pin_none']
        for key in keys:
            self.assertEqual(len(STR_TABLE_TNC2EMU[key]), 11, key)
            self.assertTrue(all(STR_TABLE_TNC2EMU[key]), key)


if __name__ == '__main__':
    unittest.main()
