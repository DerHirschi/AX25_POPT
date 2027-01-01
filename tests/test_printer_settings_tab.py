import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R40 printer stage 1 (DEV-TNC): settings page "Printer" - Tk-free model (gui/settings/printer_model.py), the
page itself (fields per target, save, errors, test page in a worker thread) and the rule B-0400 (the main frame
does not scroll at 1280x720 and 1536x810).
"""
import os
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from cfg.printer_cfg import getNew_printer_cfg
from cfg.string_tab_printer import STR_TABLE_PRINTER
from gui.settings import printer_model as pm

# room of a page in the settings window: minus the tab column on the left (~190 px) and title, buttons (~140 px)
PAGE_SIZES = ((1280 - 190, 720 - 140), (1536 - 190, 810 - 140))


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_printer_cfg()
        self.form = pm.form_from_cfg(self.cfg)

    def test_every_key_has_a_field(self):
        keys = [key for fields in pm.TABS.values() for key, _typ in fields]
        self.assertEqual(sorted(keys), sorted(self.cfg))
        for tab in pm.TABS:
            self.assertIn(tab, STR_TABLE_PRINTER)
        for key in keys:
            self.assertTrue(pm.label(key, 0) and pm.label(key, 1), key)

    def test_unchanged(self):
        self.assertEqual(pm.collect(self.form, self.cfg), (self.cfg, []))
        self.assertFalse(pm.has_changes(self.form, self.cfg))

    def test_values(self):
        self.form.update(on=True, target='lpr', lpr_queue='EPSON', columns='136', page_lines='72',
                         channels='3, 1 3', buffer_lines='200')
        new, errors = pm.collect(self.form, self.cfg)
        self.assertEqual(errors, [])
        self.assertEqual((new['on'], new['target'], new['lpr_queue'], new['columns'], new['page_lines'],
                          new['channels'], new['buffer_lines']), (True, 'lpr', 'EPSON', 136, 72, [1, 3], 200))
        self.assertTrue(pm.has_changes(self.form, self.cfg))

    def test_errors_keep_old(self):
        self.form.update(columns='300', buffer_lines='5', channels='1 x 999', lpr_queue='a;b', file='a\x07')
        new, errors = pm.collect(self.form, self.cfg)
        self.assertEqual(new, self.cfg)
        self.assertEqual(sorted(f for f, _k, _a in errors), ['buffer_lines', 'channels', 'columns', 'file',
                                                              'lpr_queue'])
        for _f, key, _a in errors:
            self.assertIn(key, STR_TABLE_PRINTER)

    def test_free_sizes_margins_sequences(self):
        self.form.update(columns='100', page_lines='51', margin_left='5', eol='lf', control='custom',
                         custom_init='<ESC>@', custom_exit='1B 40')
        new, errors = pm.collect(self.form, self.cfg)
        self.assertEqual(errors, [])
        self.assertEqual((new['columns'], new['page_lines'], new['margin_left'], new['eol'], new['custom_init']),
                         (100, 51, 5, 'lf', '<ESC>@'))
        self.form.update(columns='30', margin_left='25', custom_exit='<FOO>')
        self.assertEqual(sorted(k for _f, k, _a in pm.collect(self.form, self.cfg)[1]),
                         ['prn_err_margin_left', 'prn_err_sequence'])
        self.form.update(columns='80', custom_exit='', page_lines='20', margin_top='10', margin_bottom='10')
        self.assertEqual([k for _f, k, _a in pm.collect(self.form, self.cfg)[1]], ['prn_err_margin_page'])
        self.assertEqual(pm.visible_form_fields('escp') & set(pm.SEQUENCE_FIELDS), set())
        self.assertTrue(set(pm.SEQUENCE_FIELDS) <= pm.visible_form_fields('custom'))

    def test_needed_when_on(self):
        for target, field in pm.NEEDED.items():
            self.form.update(on=True, target=target)
            self.assertEqual([f for f, _k, _a in pm.collect(self.form, self.cfg)[1]], [field], target)
        self.form.update(on=True, target='lpr')
        self.assertEqual(pm.collect(self.form, self.cfg)[1], [])              # the default queue
        self.form.update(on=False, target='device')
        self.assertEqual(pm.collect(self.form, self.cfg)[1], [])              # off: may stay empty

    def test_test_cfg_ignores_on(self):
        self.form.update(on=True, target='device', device='')
        _cfg, errors = pm.test_cfg(self.form, self.cfg)
        self.assertEqual(errors, [])
        self.assertFalse(_cfg['on'])

    def test_visible_fields(self):
        self.assertEqual(pm.visible_fields('file'), {'on', 'target', 'file'})
        self.assertTrue(set(pm.SERIAL_FIELDS) <= pm.visible_fields('serial'))


class TestPage(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.tmp = tempfile.TemporaryDirectory()
        self.stored = {'cfg': getNew_printer_cfg()}
        from cfg.popt_config import POPT_CFG
        self.patches = [mock.patch.object(POPT_CFG, 'get_printer_cfg', lambda: dict(self.stored['cfg'])),
                        mock.patch.object(POPT_CFG, 'set_printer_cfg', lambda c: self.stored.update(cfg=c))]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tk.destroy()
        self.tmp.cleanup()

    def page(self, parent=None, owner=None):
        """ R58: the test page goes to the core (printer.test_page); owner: the settings window double """
        import core.printer.printer_ui_port  # noqa: F401  (registers printer.*)
        from gui.settings.guiPrinterSettings import PrinterSettings
        from settings_fake import settings_owner
        self.owner = owner or settings_owner()
        tab = PrinterSettings(parent or self.tk, self.owner)
        tab.pack(fill='both', expand=True)
        return tab

    def set_choice(self, tab, key, value):
        text = next(t for t, v in tab._choice[key].items() if v == value)
        tab._vars[key].set(text)

    def test_target_fields(self):
        tab = self.page()
        self.tk.update_idletasks()
        self.assertTrue(tab._rows['file'][0].winfo_manager())
        self.assertFalse(tab._rows['device'][0].winfo_manager())
        self.set_choice(tab, 'target', 'serial')
        self.assertFalse(tab._rows['file'][0].winfo_manager())
        self.assertTrue(tab._rows['serial_baud'][0].winfo_manager())
        self.assertFalse(tab._rows['custom_init'][0].winfo_manager())
        self.set_choice(tab, 'control', 'custom')
        self.assertTrue(tab._rows['custom_init'][0].winfo_manager())
        tab.destroy_win()

    def test_change_save_error(self):
        tab = self.page()
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        tab._vars['columns'].set('136')
        tab._vars['header'].set(True)
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual((self.stored['cfg']['columns'], self.stored['cfg']['header']), (136, True))
        self.assertFalse(tab.has_changes())
        tab._vars['on'].set(True)                         # target file without a name
        self.assertFalse(tab.save_config())
        self.assertTrue(tab._error_label.cget('text'))
        self.assertFalse(self.stored['cfg']['on'])
        tab.destroy_win()

    def test_test_page_over_the_core(self):
        from settings_fake import answer_jobs
        path = os.path.join(self.tmp.name, 'out.prn')
        tab = self.page()
        tab._vars['file'].set(path)
        tab._test_page()
        self.assertIn(('printer.test_page', {'cfg': mock.ANY}), self.owner.ui_client.calls)
        self.assertIn('disabled', tab._test_btn.state())
        tab._test_page()                                   # a second click while printing: nothing sent
        self.assertEqual(len(self.owner.ui_client.calls), 1)
        answer_jobs(self.owner)
        self.assertNotIn('disabled', tab._test_btn.state())
        self.assertIn('●', tab._state.cget('text'))
        with open(path, 'rb') as handle:
            self.assertIn(b'PoPT printer test page', handle.read())
        self.assertFalse(self.stored['cfg']['file'])      # the test page saves nothing
        tab.destroy_win()

    def test_test_page_error_shown(self):
        from settings_fake import answer_jobs
        tab = self.page()
        tab._vars['file'].set(self.tmp.name)               # a directory: prn_err_error from the core
        with self.assertLogs('PoPT', 'WARNING'):
            tab._test_page()
        answer_jobs(self.owner)
        self.assertIn('✕', tab._state.cget('text'))
        tab._state.configure(text='')
        with self.assertLogs('PoPT', 'WARNING'):
            tab._test_page()
        answer_jobs(self.owner, ok=False, error='failed')  # a failed job: the general error
        self.assertIn('✕', tab._state.cget('text'))
        self.assertNotIn('disabled', tab._test_btn.state())
        tab.destroy_win()

    def test_without_core_says_so(self):
        """ counter-check: no client - nothing printed, the button comes back, an error is shown """
        from unittest.mock import MagicMock
        path = os.path.join(self.tmp.name, 'out.prn')
        tab = self.page(owner=MagicMock(ui_client=None, ui_collector=None))
        tab._vars['file'].set(path)
        tab._test_page()                                   # (warns once per process: no connection to the core)
        self.assertNotIn('disabled', tab._test_btn.state())
        self.assertIn('✕', tab._state.cget('text'))
        self.assertFalse(os.path.exists(path))
        tab.destroy_win()

    def test_close_while_printing(self):
        """ the window closes before the core answers: the late answer does no harm """
        from settings_fake import answer_jobs
        tab = self.page()
        tab._vars['file'].set(os.path.join(self.tmp.name, 'out.prn'))
        tab._test_page()
        tab.destroy_win()
        answer_jobs(self.owner)
        self.tk.update()

    def test_n22_echo_tab_grey_with_the_hint(self):
        """ N22 (KOORDINATION R83): echo printing has no effect yet - every field of its tab grey, the hint says
        it follows in a later version (11 languages), the stored values stay """
        from fnc.str_fnc import get_strTab
        from gui.settings import printer_model as pm
        self.stored['cfg'].update(monitor=True, timestamp=True, buffer_lines=700)
        tab = self.page()
        for key, _typ in pm.TABS['prn_tab_echo']:
            for widget in tab._rows[key]:
                for w in [widget] + list(widget.winfo_children()):
                    self.assertTrue(w.instate(['disabled']), (key, str(w)))
        echo = tab._rows['monitor'][0].master
        texts = [w.cget('text') for w in echo.winfo_children() if w.winfo_class() == 'TLabel']
        self.assertTrue(any(t in texts for t in (get_strTab('prn_hint_echo', i) for i in range(11))), texts)
        for lang in range(11):
            self.assertTrue(get_strTab('prn_hint_echo', lang).strip(), lang)
        self.assertNotIn('gespeichert', get_strTab('prn_hint_echo', 0))      # the values can no longer be changed
        self.assertFalse(tab.has_changes())
        tab.save_config()                                   # the greyed echo values stay as stored
        self.assertEqual((self.stored['cfg']["monitor"], self.stored['cfg']["buffer_lines"]), (True, 700))
        tab.destroy_win()

    def test_fit_b0400(self):
        from gui.gui_classes import guiCL_fit as fit
        self.stored['cfg'].update(control='custom', target='serial')      # the most rows
        for lang in range(11):
            top = tk.Toplevel(self.tk)
            with mock.patch('gui.settings.settings_base.POPT_CFG.get_guiCFG_language', return_value=lang):
                tab = self.page(top)
            # GUI>TNC-5 NIT: long error lines must not widen the page either
            tab._vars['on'].set(True)
            tab._vars['serial_port'].set('')
            for key in ('columns', 'margin_left', 'buffer_lines', 'flush_s', 'custom_init', 'channels'):
                tab._vars[key].set('x' * 30)
            self.assertFalse(tab.save_config())
            self.assertGreaterEqual(len(tab.errors), 6)
            self.assertIn('(+', tab._error_label.cget('text'))
            rows = fit.fit_report(top, sizes=PAGE_SIZES)
            self.assertEqual(rows, [], f'language {lang}: {rows}')
            top.destroy()


if __name__ == '__main__':
    unittest.main()
