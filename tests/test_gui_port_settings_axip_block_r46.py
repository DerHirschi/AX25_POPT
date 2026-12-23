import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R46 (KOORDINATION>GUI-2-34): the AXIP block of DEV-AX25 26b3b2e1b (parm_axip_watch_block and its three times)
has fields in the port settings, second line of the AXIP connection row (axip_block_model, tab._build_axip_block).
Off by default; the times are greyed out while it is off; unchanged values are not written back; the times are
checked against port_limits. The AXIP tab fits in both rooms, every language and theme, also with +10 % fonts.
Invented values, test port 10093."""
import os
import pickle
import unittest

from cfg.default_config import getNew_port_cfg
from ax25.ax25_ports.port_limits import PORT_LIMITS
from gui.settings.port_settings import axip_block_model as bm, model

KEYS = ('parm_axip_watch_block', 'parm_axip_block_after', 'parm_axip_block_for', 'parm_axip_block_answer_s')


def port_cfg(typ='AXIP', **extra):
    cfg = getNew_port_cfg()
    parm = ('0.0.0.0', 10093) if typ == 'AXIP' else ('127.0.0.1', 10093)
    cfg.update(parm_PortNr=1, parm_PortName='Port', parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(extra)
    return cfg


def save(cfg, **block):
    form = model.form_from_cfg(cfg)
    form['axip_block'].update(block)
    return model.collect(cfg, form)


class TestAxipBlockModel(unittest.TestCase):
    def test_defaults_are_the_factory_values(self):
        self.assertEqual(bm.DEFAULTS, {k: getNew_port_cfg()[k] for k in KEYS})
        self.assertEqual(model.form_from_cfg(port_cfg())['axip_block'],
                         dict(axip_block=False, axip_block_after='30', axip_block_for='60', axip_block_answer='30'))

    def test_every_time_has_limits(self):
        for _field, key, _unit in bm.INT_FIELDS:
            self.assertIn(key, PORT_LIMITS)

    def test_unchanged_port_saves_identical(self):
        for odd in ({}, dict(parm_axip_watch_block=1, parm_axip_block_after=2000)):
            with self.subTest(odd=odd):
                cfg = port_cfg(**odd)
                cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])
                new, errors = save(cfg)
                self.assertEqual(errors, [])
                self.assertEqual(pickle.dumps(new, 2), pickle.dumps(cfg, 2))

    def test_old_config_without_keys(self):
        cfg = port_cfg()
        for key in KEYS:
            del cfg[key]
        new, errors = save(cfg)
        self.assertEqual(errors, [])
        for key in KEYS:
            self.assertNotIn(key, new)

    def test_values_saved(self):
        new, errors = save(port_cfg(), axip_block=True, axip_block_after=' 45 ', axip_block_for='120',
                           axip_block_answer='20')
        self.assertEqual(errors, [])
        self.assertEqual([new[k] for k in KEYS], [True, 45, 120, 20])

    def test_out_of_range_and_no_number(self):
        for field, key, _unit in bm.INT_FIELDS:
            low, high = PORT_LIMITS[key]
            for text, err in ((str(high + 1), (field, 'tn_err_range', (low, high))),
                              (str(low - 1), (field, 'tn_err_range', (low, high))),
                              ('x', (field, 'tn_err_number', ()))):
                with self.subTest(field=field, text=text):
                    new, errors = save(port_cfg(), **{field: text})
                    self.assertIn(err, errors)
                    self.assertEqual(new.get(key), port_cfg()[key])

    def test_only_for_axip(self):
        cfg = port_cfg('KISSTCP')
        new, _errors = save(cfg, axip_block=True, axip_block_after='45')
        self.assertEqual((new.get('parm_axip_watch_block'), new.get('parm_axip_block_after')), (False, 30))

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for field, key in bm.FIELD_LABELS.items():
            for name in (key, key + '_tip'):
                with self.subTest(name=name):
                    self.assertEqual(len(STR_TABLE[name]), 11)
                    self.assertTrue(all(str(text).strip() for text in STR_TABLE[name]))
        tip = STR_TABLE['psb_axip_block_tip']
        self.assertIn('Antworten gehen durch', tip[0])
        self.assertIn('Answers go through', tip[1])


try:
    from test_gui_port_settings_scroll import ROOMS, _Tk
except unittest.SkipTest:          # pragma: no cover
    _Tk, ROOMS = unittest.TestCase, ()


class TestAxipBlockFields(_Tk):

    def test_fields_greyed_while_off(self):
        top = self.window(*ROOMS[0])
        tab = self.tab_in(top, 'AXIP')
        for field in bm.FIELD_LABELS:
            self.assertIn(field, tab._vars)
        entries = [w for w in _walk(tab.tab) if w.winfo_class() == 'TEntry'
                   and str(w.cget('textvariable')) in {str(tab._vars[f]) for f, _k, _u in bm.INT_FIELDS}]
        self.assertEqual(len(entries), 3)
        self.assertTrue(all(e.instate(['disabled']) for e in entries))
        box = [w for w in _walk(tab.tab) if w.winfo_class() == 'TCheckbutton'
               and str(w.cget('variable')) == str(tab._vars['axip_block'])][0]
        box.invoke()
        self.assertTrue(tab._vars['axip_block'].get())
        self.assertFalse(any(e.instate(['disabled']) for e in entries))
        tab._vars['axip_block_for'].set('90')
        tab._sync_form()
        new, errors = model.collect(tab.port_setting, tab._form)
        self.assertEqual([e for e in errors if e[0].startswith('axip_block')], [])
        self.assertEqual((new['parm_axip_watch_block'], new['parm_axip_block_for']), (True, 90))

    def test_not_shown_for_other_types(self):
        top = self.window(*ROOMS[0])
        tab = self.tab_in(top, 'KISSTCP')
        self.assertNotIn('axip_block', tab._vars)

    def test_axip_tab_fits_everywhere_with_wider_fonts(self):
        """ 2 rooms x 11 languages x 4 themes, +10 % fonts: no cut, no table too wide """
        import tkinter.font as tkfont
        from tkinter import ttk
        from unittest.mock import patch
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(11):
                    with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for room in ROOMS:
                            top = self.window(*room)
                            self.tab_in(top, 'AXIP')
                            for path in guiCL_fit.each_tab(top):
                                rows += [(theme, lang, room, path, row) for row in guiCL_fit.overflow(top)]
                            top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == '__main__':
    unittest.main()
