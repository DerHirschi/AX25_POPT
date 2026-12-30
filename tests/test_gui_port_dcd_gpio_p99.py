"""P99 B (KOORDINATION, schema DEV-AX25 9fcf3e082, check DEV-Direwolf 158a92a6e): the port settings set the source of
"channel busy" of a KISS port - Dire Wolf's DCD lines (factory), a GPIO input, off - and the GPIO values (pin,
active low, debounce, hold) on the AX.25 page under "Hold T1 on a foreign carrier"; the GPIO values only with
'gpio'. Saving checks the pin with edge_service.dcd_pin_problems (bus pin, automation GPIO and its rules, Dire Wolf's
PTT/DCD pins, another port) when source or pin changed; the answers of the real client come frozen
(core/ui_port/plain.freeze) and go in as they are (ef18a11bb).
Conf pins (KOORDINATION after DIREWOLF>GUI-2-11): the tab asks the core's slow query ext.dw_gpio_pins when it opens;
its pins (also of an own direwolf.conf) take part in the check, the error names the instance. Not answered yet, not
reachable (remote: local_only) or an unread conf: a hint under the GPIO values, never a silent 'free'; saving is not
blocked then.
Counter checks: a non-KISS port has no such row, an unchanged stored conflict never blocks saving, not Dire Wolf's
own DCD output (direwolf_model dcd_gpio). Calls MD<n>xxx; no hardware."""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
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

    def errors(self, pin=PIN, stored=None, ports=None, gpio=None, rules=None, ext=(), report=None):
        cfg = dict(_u4.port_cfg('KISSTCP'), **(stored or {}))
        form = dict(pm.form_of(cfg), dcd_source='gpio', dcd_pin=str(pin))
        return pm.dcd_pin_errors(1, form, cfg, freeze(ports or {1: cfg}), freeze(gpio or {}), freeze(rules or {}),
                                 freeze(list(ext)), get=lambda k: k,
                                 dw_report=freeze(report) if isinstance(report, dict) else report)

    def test_conf_pins_of_the_core(self):
        report = {'pins': [PIN, 23], 'by': {str(PIN): ['dw-vhf']}, 'unread': []}   # chip/offset: Pi only
        self.assertEqual(self.errors(report=report),
                         [('dcd_pin', 't2e_err_dcd_pin', (str(PIN), 't2e_dcd_why_dw (dw-vhf)'))])
        self.assertEqual(self.errors(pin=23, report=report)[0][2], ('23', 't2e_dcd_why_dw'))   # no 'by': no name
        self.assertEqual(self.errors(report=dict(report, pins=[OTHER])), [])
        for unknown in (None, 'no connection to the core'):                  # unknown: the rest still checked
            self.assertEqual(self.errors(report=unknown), [])
            self.assertEqual(self.errors(gpio=gpio_cfg(PIN), report=unknown)[0][2][1][:16], 't2e_dcd_why_gpio')

    def test_hint_never_free_when_unknown(self):
        self.assertEqual(pm.dw_report_hint(None), ('wait', 't2e_dcd_dw_wait', ()))
        self.assertEqual(pm.dw_report_hint('ext.dw_gpio_pins: local only'),
                         ('down', 't2e_dcd_dw_unchecked', ('ext.dw_gpio_pins: local only',)))
        self.assertEqual(pm.dw_report_hint(freeze({'pins': [], 'by': {}, 'unread': ['dw-uhf']})),
                         ('wait', 't2e_dcd_dw_unread', ('dw-uhf',)))
        self.assertEqual(pm.dw_report_hint(freeze({'pins': [PIN], 'by': {}, 'unread': []})), ('off', '', ()))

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

    def kiss_tab(self, gpio=None, asked=None, **extra):
        """ asked: a list that gets the done of ext.dw_gpio_pins (the core answers later); None: no core """
        from cfg.popt_config import POPT_CFG
        p = patch.dict(POPT_CFG._config, {'gpio_cfg': gpio or {}, 'automation_rules_cfg': {}})
        p.start()
        self.addCleanup(p.stop)
        if asked is not None:
            def query_then(_win, name, done, **_a):     # asynchronous: the answer comes later (job_done.result)
                self.assertEqual(name, 'ext.dw_gpio_pins')
                asked.append(done)
                return 5
            q = patch('gui.settings.core_link.query_then', query_then)
            q.start()
            self.addCleanup(q.stop)
        return self.make_tab(_u4.port_cfg('KISSTCP', **extra))

    def gpio(self, tab, pin):
        tab._vars['p_dcd_source'].set(tab._get('t2e_dcd_source_gpio'))
        tab._vars['p_dcd_pin'].set(str(pin))
        tab._on_protocol()

    def test_conf_pins_asked_at_open_and_checked_on_save(self):
        asked = []
        tab = self.kiss_tab(asked=asked)
        self.assertEqual(len(asked), 1)
        self.assertEqual(tab._dw_hint_full.split(' ', 1)[1], tab._get('t2e_dcd_dw_wait'))
        asked[0](True, '', freeze({'pins': [PIN], 'by': {str(PIN): ['dw-vhf']}, 'unread': []}))
        self.assertEqual(tab._dw_hint_full, '')                     # known: no line
        self.gpio(tab, PIN)
        self.assertFalse(tab.set_vars_to_cfg())                             # an own conf of dw-vhf has the pin
        self.assertIn('dw-vhf', ' '.join(tab.error_lines()))
        self.gpio(tab, OTHER)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())
        self.assertEqual(len(asked), 1)                                     # asked once

    def test_counter_check_unknown_is_a_hint_not_a_block(self):
        asked = []
        tab = self.kiss_tab(asked=asked)
        asked[0](False, 'ext.dw_gpio_pins: local only', None)               # remote GUI: not reachable
        want = tab._get('t2e_dcd_dw_unchecked').format('ext.dw_gpio_pins: local only')
        self.assertTrue(tab._dw_hint_full.endswith(want), tab._dw_hint_full)
        # GUI-2-152 A1: the label one line (cut with … to the group's width), the whole text as its tooltip
        self.assertNotIn('\n', tab._dw_hint.cget('text'))
        self.assertEqual(tab._dw_hint_tip.text, tab._dw_hint_full)
        self.assertTrue(tab._dw_hint_full.startswith(tab._dw_hint.cget('text').rstrip('…').rstrip()))
        self.gpio(tab, PIN)
        self.assertEqual(len(asked), 2)                                     # GPIO chosen anew: asked again
        asked[1](True, '', freeze({'pins': [], 'by': {}, 'unread': ['dw-uhf']}))
        self.assertIn('dw-uhf', tab._dw_hint_full)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())           # unknown: saved, the hint stays
        self.assertEqual(self.setting['parm_dcd_gpio_pin'], PIN)

    def test_counter_check_no_core_at_all(self):
        tab = self.kiss_tab()                                               # the stand-in has no client
        self.assertIn(tab._get('t2e_dcd_dw_unchecked').split('(')[0].strip(), tab._dw_hint_full)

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


class TestRealFacadeWay(TestTab):
    """ R71 full run (test_gui_slow_query_async): ext.dw_gpio_pins is slow - a synchronous query answers only its
        job id. The tab asks it over ui_access.core_query_then: a stand-in client answers with a job id like the
        core, the REAL query handler reads an own direwolf.conf, job_done.result comes frozen as from the real
        client; until then the hint says 'not checked yet' and the pin of that conf is not known """

    def real_tab(self, conf_text=None):
        import shutil
        import tempfile
        from cfg.popt_config import POPT_CFG
        from core.ui_port.plain import plain
        from aprs_ui_client import AprsUiClient, aprs_gui
        from test_ui_port_s2_facade import fake_core
        import core.ext_process.ext_ui_port  # noqa: F401  (registers ext.dw_gpio_pins)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        conf = os.path.join(tmp, 'direwolf.conf')
        if conf_text is not None:
            with open(conf, 'w') as fh:
                fh.write(conf_text)
        ext = [{'name': 'dw-vhf', 'profile': 'direwolf', 'conf': conf}]
        p = patch.dict(POPT_CFG._config, {'gpio_cfg': {}, 'automation_rules_cfg': {}, 'ext_process': ext})
        p.start()
        self.addCleanup(p.stop)

        class Frozen(AprsUiClient):
            def deliver(self, gui):                     # job_done.result as the real client hands it over
                self.slow_results = {j: (ok, e, freeze(plain(r)) if isinstance(r, dict) else r)
                                     for j, (ok, e, r) in self.slow_results.items()}
                super().deliver(gui)
        client = Frozen(fake_core(), slow_jobs=True)
        self.gui = aprs_gui(client)
        for name, value in (('owner_of', lambda _w: self.gui), ('connected', lambda _w: True)):
            q = patch(f'gui.settings.core_link.{name}', value)
            q.start()
            self.addCleanup(q.stop)
        tab = self.make_tab(_u4.port_cfg('KISSTCP'))
        return tab, client

    def test_asked_asynchronously_answer_later(self):
        tab, client = self.real_tab('ADEVICE plughw:1,0\nCHANNEL 0\nMYCALL MD3PI\nPTT GPIO 17\n')
        self.assertEqual([n for n, _a in client.queries if n == 'ext.dw_gpio_pins'], ['ext.dw_gpio_pins'])
        self.assertIsNone(tab._dw_report)                                   # only the job id so far
        self.assertIn(tab._get('t2e_dcd_dw_wait'), tab._dw_hint_full)
        self.gpio(tab, PIN)
        self.assertTrue(tab.set_vars_to_cfg(), tab.error_lines())         # not known yet: saved, hint stays
        client.deliver(self.gui)                                            # job_done.result, frozen
        self.assertEqual(dict(tab._dw_report['by']), {str(PIN): ('dw-vhf',)})
        self.assertEqual(tab._dw_hint_full, '')
        self.setting.update(parm_dcd_source='dw_lines')                     # stored again as before: checked
        self.gpio(tab, PIN)
        self.assertFalse(tab.set_vars_to_cfg())                             # the own conf has the pin
        self.assertIn('dw-vhf', ' '.join(tab.error_lines()))

    def test_counter_check_conf_not_readable(self):
        tab, client = self.real_tab(None)                                   # the conf does not exist
        client.deliver(self.gui)
        self.assertIn('dw-vhf', tab._dw_hint_full, (tab._dw_report, client.queries))
        self.assertIn(tab._get('t2e_dcd_dw_unread').split('{}')[0].strip(), tab._dw_hint_full)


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
            for theme in __import__('fit_themes').ready(style):      # TESTWACHE-174: all 6
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for width, height in ROOMS:
                            top = self.window(width, height)
                            tab = self.tab_in(top, 'KISSTCP')
                            tab._vars['p_dcd_source'].set(tab._get('t2e_dcd_source_gpio'))
                            tab._vars['p_ptt_pin'].set('22')        # R79 S2: the PTT values shown too
                            tab._on_protocol()
                            self.assertEqual(tab._dcd_box.winfo_manager(), 'grid')
                            self.assertEqual({w.winfo_manager() for w in tab._ptt_more}, {'grid'})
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
        keys += ['t2e_dcd_why_port', 't2e_err_dcd_pin', 't2e_err_dcd_pin_none', 't2e_dcd_dw_wait',
                 't2e_dcd_dw_unchecked', 't2e_dcd_dw_unread']
        for key in keys:
            self.assertEqual(len(STR_TABLE_TNC2EMU[key]), 11, key)
            self.assertTrue(all(STR_TABLE_TNC2EMU[key]), key)


if __name__ == '__main__':
    unittest.main()
