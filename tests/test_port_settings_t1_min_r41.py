import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R41 (DEV-AX25, B-0465): port settings, AX.25 tab, field 'T1 at least' (parm_T1_min, ms, 500-30000).
Model: start value, collect with range check, an old port without the key saves unchanged (no restart).
Window: the field sits in the AX.25 group (row 2, beside the TXD row), label and help from the schema."""
import unittest

from gui.settings.port_settings import model
from test_direwolf_port_settings import port_cfg
from test_gui_port_settings_scroll import _Tk


def _cfg(**kw):
    return port_cfg(1, 'KISSTCP', ('192.0.2.1', 10093), **kw)


class TestT1MinModel(unittest.TestCase):

    def test_limits_and_default_from_one_source(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        self.assertEqual(model.t1_min_range(), tuple(PORT_LIMITS['parm_T1_min']))
        self.assertEqual(model.t1_min_range(), (500, 30000))
        self.assertEqual(model.t1_min_default(), 3000)

    def test_form_start_value(self):
        self.assertEqual(model.form_from_cfg(_cfg(parm_T1_min=1500))['t1_min'], '1500')
        cfg = _cfg()
        cfg.pop('parm_T1_min', None)
        self.assertEqual(model.form_from_cfg(cfg)['t1_min'], '3000')

    def test_collect_value(self):
        cfg = _cfg(parm_T1_min=3000)
        form = model.form_from_cfg(cfg)
        form['t1_min'] = ' 4500 '
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_T1_min'], 4500)
        self.assertTrue(model.needs_reinit(cfg, new))

    def test_collect_limits(self):
        cfg = _cfg(parm_T1_min=3000)
        for text, error in (('499', 'tn_err_range'), ('30001', 'tn_err_range'), ('', 'tn_err_number'),
                            ('3s', 'tn_err_number')):
            with self.subTest(text=text):
                form = model.form_from_cfg(cfg)
                form['t1_min'] = text
                _new, errors = model.collect(cfg, form)
                self.assertIn(error, [e[1] for e in errors if e[0] == 't1_min'])
        for text in ('500', '30000'):
            form = model.form_from_cfg(cfg)
            form['t1_min'] = text
            new, errors = model.collect(cfg, form)
            self.assertEqual((errors, new['parm_T1_min']), ([], int(text)))

    def test_old_port_without_key_saves_unchanged(self):
        cfg = _cfg()
        cfg.pop('parm_T1_min', None)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertNotIn('parm_T1_min', new)
        self.assertFalse(model.needs_reinit(cfg, new))
        form = model.form_from_cfg(cfg)
        form['t1_min'] = '2000'                          # changed: written
        new, _errors = model.collect(cfg, form)
        self.assertEqual(new['parm_T1_min'], 2000)

    def test_unchanged_port_with_key_no_restart(self):
        cfg = _cfg(parm_T1_min=1200)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertFalse(model.needs_reinit(cfg, new))

    def test_texts_from_schema(self):
        self.assertEqual(model.t1_min_texts(0)['label'], 'T1 mindestens')
        self.assertEqual(model.t1_min_texts(1)['label'], 'T1 at least')
        self.assertIn('30000', model.t1_min_texts(4)['help'])


class TestT1MinWindow(_Tk):

    def test_field_in_ax25_group_and_error_line(self):
        top = self.window(1280 - 216, 720 - 150)
        tab = self.tab_in(top, 'KISSTCP')
        self.assertIn('t1_min', tab._vars)
        entry = [w for w in self._walk(top) if w.winfo_class() == 'TEntry'
                 and str(w.cget('textvariable')) == str(tab._vars['t1_min'])]
        self.assertEqual(len(entry), 1)
        # R42: field, unit and ⓘ in one cell of the AX.25 grid, T1 at most next to it (row 2), random addition below
        cell = entry[0].master
        self.assertEqual(int(cell.grid_info()['row']), 2)
        rows = {}
        for name in ('t1_max', 't1_jitter'):
            found = [w for w in self._walk(top) if w.winfo_class() == 'TEntry'
                     and str(w.cget('textvariable')) == str(tab._vars[name])]
            self.assertEqual(len(found), 1, name)
            rows[name] = int(found[0].master.grid_info()['row'])
        self.assertEqual(rows, dict(t1_max=2, t1_jitter=3))
        tab._vars['t1_min'].set('100')
        tab._sync_form()
        tab.errors = [('t1_min', 'tn_err_range', (500, 30000))]
        line = tab.error_lines()[0]
        self.assertTrue(line.startswith(model.t1_min_texts(tab._src.language())['label'] + ':'), line)
        self.assertIn('30000', line)

    def _walk(self, widget):
        yield widget
        for child in widget.winfo_children():
            yield from self._walk(child)


if __name__ == '__main__':
    unittest.main()
