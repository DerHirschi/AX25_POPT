import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K6: settings tab Export/Import – Tk-free model and the tab itself
(plus the check of all cfg_ string keys of the DEV-Config tabs).

The tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY).
Each test works in its own temporary data/ dir with a fresh Main_CFG patched in.
Addresses are documentation examples (RFC 5737), the port is the usual example 10093.
"""
import ast
import os
import re
import unittest
from unittest.mock import patch

from cfg import cfg_transfer as T
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg.string_tab import STR_TABLE
from cfg.string_tab_config import STR_TABLE_CONFIG
from cfg_tmpdir import TmpDataDirMixin
from gui.settings.cfg_transfer import model
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def filled_cfg():
    cfg = Main_CFG()
    st = getNew_station_cfg()
    st.update(stat_parm_Call='MD1ABC', stat_parm_Name='Alpha')
    cfg.set_stat_CFG_fm_conf(st)
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('203.0.113.7', 10093))
    cfg.set_port_CFG_fm_id(0, pc)
    cfg.save_PORT_CFG_to_file()
    cfg.save_MAIN_CFG_to_file()
    return cfg


class StringTableTest(unittest.TestCase):
    def test_complete_and_merged(self):
        for key, row in STR_TABLE_CONFIG.items():
            with self.subTest(key=key):
                self.assertTrue(key.startswith('cfg_'))
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
                self.assertEqual(len({text.count('{}') for text in row}), 1, 'placeholders differ')
                self.assertEqual(STR_TABLE[key], row)

    def test_every_section_has_a_label(self):
        for name in T.SECTIONS:
            self.assertIn(model.section_label_key(name), STR_TABLE_CONFIG)

    def test_all_used_keys_exist_and_none_unused(self):
        used = set()
        for rel in ('gui/settings/cfg_transfer/tab.py', 'gui/settings/cfg_transfer/model.py',
                    'gui/settings/guiGeneralSettings.py', 'gui/settings/general_model.py',
                    'gui/settings/guiSettingsMain.py', 'gui/settings/guiFTextSettings.py',
                    'gui/settings/cfg_write.py',     # R67: not saved, no way to the core
                    'gui/settings/remote_fields.py',  # PRIO 98 (2): pickers and serial ports over the network
                    'gui/settings/ftext_model.py', 'gui/settings/guiRxEchoSettings.py',
                    'gui/settings/rx_echo_model.py', 'gui/settings/guiDigiSettings.py',
                    'gui/settings/digi_model.py', 'gui/settings/gui1WireSettings.py',
                    'gui/settings/onewire_model.py', 'gui/settings/guiGPIO_Settings.py',
                    'gui/settings/gpio_model.py', 'gui/settings/guiMonColorSettings.py',
                    'gui/settings/open_from_page.py',   # R74: a window that could not be opened
                    'gui/settings/station_info_dialog.py',   # P159: accesses of the station map (MAP)
                    'cfg/cfg_schema.py',      # validation errors of the central schema (SC1)
                    'cfg/schema/lookup.py',   # the check rules of the schema (R60 plan 2)
                    'cfg/cfg_fnc.py', 'cfg/cfg_writer.py', 'cfg/popt_config.py',   # notices L3/L4
                    'cfg/logger_config.py',    # monitor note of the log archive at an update (U-4)
                    'cfg/cfg_migrate.py',      # notice auto_conn off (U-5)
                    'gui/guiMain/core_cfg_area.py'):   # StaleVersion note of the area dialogs (R67)
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                used |= set(re.findall(r"'(cfg_[a-z0-9_]+)'", f.read()))
        used -= {'cfg_schema', 'cfg_steps_done'}     # config keys in cfg_migrate, no texts
        # cfg_write: a module name and log keys, no texts
        used -= {'cfg_mirror', 'cfg_write_no_bus', 'cfg_write_no_core_way', 'cfg_write_timeout'}
        used -= {'cfg_sec_', 'cfg_gen_log_', 'cfg_gen_log_retention_days', 'cfg_gen_log_max_mb', 'cfg_gen_log_files'}
        used |= {model.section_label_key(name) for name in T.SECTIONS}
        from cfg.logger_config import LOG_LIMITS
        used |= {'cfg_gen_log_' + key for key in LOG_LIMITS}     # built in the general tab
        used.add('cfg_transfer_tab')
        # GCV-12/13/20/28 (R83): texts of the settings window in the GUI table of R83 (cfg/string_tab_gui_r83.py)
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        used -= set(STR_TABLE_GUI_R83)
        self.assertEqual(sorted(used - set(STR_TABLE_CONFIG)), [])
        self.assertEqual(sorted(set(STR_TABLE_CONFIG) - used), [])

    def test_model_is_tk_free(self):
        with open(os.path.join(ROOT, 'gui/settings/cfg_transfer/model.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        names = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                 for alias in node.names}
        modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertFalse({n for n in names | modules if n and n.startswith('tk')})


def preview_row(name, changes=(), **extra):
    """ one row of the core's cfg.import preview (core/ui_port/cfg_transfer_port._rows) """
    return dict(dict(name=name, mode=T.MODE_MERGE, changes=len(changes), restart=False,
                     details=[[kind, list(path)] for kind, path in changes], more=0, kept_local=[], weaker=[],
                     refused=[]), **extra)


class ModelTest(unittest.TestCase):
    """ the Tk-free model builds the commands' arguments and reads their answers; it never calls cfg_transfer """

    def test_export_form_args_and_errors(self):
        form = model.export_form()
        self.assertEqual(model.chosen_sections(form), [n for n in T.SECTIONS if n != 'gui'])
        self.assertFalse(form['with_secrets'] or form['strip_addresses'])
        self.assertEqual(model.export_errors(form), [])
        form['sections']['gui'] = True                          # never offered, never sent
        form['with_secrets'] = True
        args = model.export_args(form, '/x/e.json')
        self.assertNotIn('gui', args['sections'])
        self.assertEqual((args['path'], args['with_secrets'], args['strip_addresses'], args['overwrite']),
                         ('/x/e.json', True, False, False))
        self.assertTrue(model.export_args(form, '/x/e.json', overwrite=True)['overwrite'])
        form['sections'] = {name: False for name in T.SECTIONS}
        self.assertEqual(model.export_errors(form), [('sections', 'cfg_err_no_section', ())])

    def test_ui_sections_are_the_cores(self):
        from core.ui_port.cfg_transfer_port import _ui_sections
        self.assertEqual(set(model.UI_SECTIONS), _ui_sections())

    def test_model_and_tab_never_call_cfg_transfer(self):
        """ the work is the core's (cfg.export / cfg.import): only the names of cfg_transfer are used here """
        for rel in ('gui/settings/cfg_transfer/model.py', 'gui/settings/cfg_transfer/tab.py',
                    'gui/settings/cfg_transfer/facade.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            used = {node.attr for node in ast.walk(tree)
                    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'T'}
            imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                        and node.module == 'cfg.cfg_transfer' for alias in node.names}
            with self.subTest(rel=rel):
                self.assertEqual(used - {'SECTIONS', 'MODE_MERGE', 'MODE_REPLACE'}, set())
                self.assertEqual(imported, set())
        self.assertIn('apply_import', dir(T))                   # counter-check: the AST sees attribute names

    def test_default_filename(self):
        import datetime
        self.assertEqual(model.default_filename(datetime.datetime(2026, 12, 19, 6, 5)),
                         'popt_config_20261219-0605.json')

    def test_preview_and_import_args(self):
        self.assertEqual(model.preview_args('/x/e.json'), dict(path='/x/e.json', dry_run=True))
        info = {'sections': ['ports', 'automation', 'mcast']}
        form = model.import_form(info)
        form['selected']['mcast'] = False
        form['modes']['mcast'] = T.MODE_REPLACE                 # not chosen: the core refuses its mode
        form['modes']['ports'] = T.MODE_REPLACE
        args = model.preview_args('/x/e.json', form)
        self.assertEqual(args['sections'], ['ports', 'automation'])
        self.assertEqual(args['modes'], {'ports': T.MODE_REPLACE, 'automation': T.MODE_MERGE})
        self.assertTrue(args['dry_run'])
        self.assertEqual(model.import_args('/x/e.json', form), dict(args, dry_run=False))
        self.assertEqual(model.PREVIEW_DEPENDS_ON, ('ports',))

    def test_job_errors(self):
        cases = {
            'cfg_export_path: an absolute file path': ('cfg_err_path', ()),
            'cfg_export_data_dir: never into the PoPT data folder': ('cfg_err_data_dir', ()),
            'cfg_export_exists: not a PoPT export, never replaced': ('cfg_err_exists_foreign', ()),
            'cfg_export_write: Permission denied': ('cfg_err_write', ('Permission denied',)),
            'cfg_import_read: No such file or directory': ('cfg_err_read', ('No such file or directory',)),
            'cfg_import_invalid: not a PoPT export': ('cfg_err_invalid', ('not a PoPT export',)),
            'cfg_import_sections: unknown nope': ('cfg_err_refused', ('unknown nope',)),
            'cfg.import: unknown command': ('cfg_err_refused', ('cfg.import: unknown command',)),
            model.NO_CORE: ('cfg_err_no_core', ()),
            '': ('cfg_err_no_core', ()),
        }
        for error, (key, args) in cases.items():
            with self.subTest(error=error):
                self.assertEqual(model.job_errors(error), [('file', key, args)])
                self.assertIn(key, STR_TABLE_CONFIG)
                self.assertEqual(STR_TABLE[key][1].count('{}'), len(args))
        self.assertTrue(model.asks_overwrite('cfg_export_exists: the file exists', False))
        self.assertFalse(model.asks_overwrite('cfg_export_exists: the file exists', True))   # second time: foreign
        self.assertFalse(model.asks_overwrite('cfg_export_write: x', False))

    def test_rows_from_the_cores_preview(self):
        info = model.file_info({'created': '2026-12-24T10:00:00', 'popt_ver': '', 'with_secrets': False,
                                'sections': ['ports', 'aprs']})
        self.assertEqual((info['created'], info['popt_ver'], info['sections']),
                         ('2026-12-24 10:00:00', '?', ['ports', 'aprs']))
        form = model.import_form(info)
        form['modes']['aprs'] = T.MODE_REPLACE
        rows = model.import_rows([preview_row('ports', [('added', ('port_cfgs', 0))], restart=True, more=3),
                                  preview_row('aprs', kept_local=['aprs_ais.ais_host'])], form)
        self.assertEqual([r['name'] for r in rows], ['ports', 'aprs'])
        self.assertEqual(rows[0]['details'], ['+ port_cfgs › 0'])
        self.assertEqual((rows[0]['changes'], rows[0]['restart'], rows[0]['more']), (1, True, 3))
        self.assertEqual(rows[0]['label_key'], 'cfg_sec_ports')
        self.assertEqual(rows[1]['mode'], T.MODE_REPLACE)           # the form's mode
        self.assertEqual(rows[1]['kept_local'], ['aprs_ais.ais_host'])
        self.assertEqual(model.import_rows(None, form), [])

    def test_kept_local_text_and_import_errors(self):
        self.assertEqual(model.kept_local_text(['a', 'b', 'c'], limit=2), 'a, b, … (+1)')
        self.assertEqual(model.kept_local_text([]), '')
        for row in STR_TABLE['cfg_import_kept_local']:
            self.assertIn('{}', row)
        self.assertEqual(model.import_errors(None, {}), [('file', 'cfg_err_no_file', ())])
        form = model.import_form({'sections': ['ports']})
        form['selected']['ports'] = False
        self.assertEqual(model.import_errors({}, form), [('sections', 'cfg_err_no_section', ())])

    def test_change_lines_cut(self):
        changes = [('changed', ('a', i)) for i in range(model.MAX_DETAIL_LINES + 5)]
        lines = model.change_lines(changes)
        self.assertEqual(len(lines), model.MAX_DETAIL_LINES)
        self.assertEqual(lines[0], '~ a › 0')
        self.assertEqual(model.path_text(()), '–')


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TabTest(TmpDataDirMixin, unittest.TestCase):
    """ the tab against the real commands cfg.export / cfg.import (core/ui_port/cfg_transfer_port.py) over a
    LocalClient and the main window's TkUiCollector: the answers come in the Tk thread """

    def setUp(self):
        super().setUp()
        import threading
        import tkinter as tk
        from types import SimpleNamespace
        from core.ui_port import LocalClient
        from core.ui_port import cfg_transfer_port as P
        from gui.guiMain.ui_events_tk import TkUiCollector
        from test_ui_port_s2_facade import fake_core
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = filled_cfg()
        for patcher in (patch('gui.settings.cfg_transfer.tab.POPT_CFG', self.cfg),
                        patch.object(P, '_cfg', return_value=self.cfg)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.client = LocalClient(self.core)
        self.addCleanup(self.client.close)
        self.col = TkUiCollector(SimpleNamespace(), self.core.ui_events, name='test-tk')
        self.addCleanup(self.col.close)
        from tkinter import ttk
        from gui.settings.cfg_transfer.tab import ConfigTransferTab
        self.reinit_calls = []
        self.messages = []
        test = self
        self.main = SimpleNamespace(ui_client=self.client, ui_collector=self.col,
                                    sysMsg_to_monitor=lambda text: test.messages.append(text))

        class FakeSettingsWin:
            def reinit_tabs(self):
                test.reinit_calls.append(1)

            def after_idle(self, fn):
                fn()

            def get_root_gui(self):
                return test.main

        notebook = ttk.Notebook(self.root)
        self.tab = ConfigTransferTab(notebook, FakeSettingsWin())
        notebook.add(self.tab, text='x')
        notebook.pack()
        self.root.update()
        self.addCleanup(self.root.destroy)

    def wait(self):
        """ the main window's loop: drain the collector until the tab got its answer """
        import time
        end = time.monotonic() + 10.0
        while time.monotonic() < end:
            self.col.drain()
            self.root.update()
            if not self.tab._busy:
                return
            time.sleep(0.01)
        self.fail('no answer from the core')

    def export(self, path, ask=None, **form):
        for key, value in form.items():
            getattr(self.tab, key).set(value)
        ask = ask if ask is not None else True
        with patch('gui.settings.cfg_transfer.tab.filedialog.asksaveasfilename', return_value=path), \
                patch('gui.settings.cfg_transfer.tab.messagebox.askyesno', return_value=ask) as question:
            self.tab._export()
            self.wait()
            self.wait()                             # a second request after the question
        return question

    def test_modes_hint_behind_the_info_icon_at_the_mode_choice(self):
        from tkinter import ttk
        """ GUI-2>WEB-3 (R72): the modes hint is no line of its own, an info icon right after the mode box """
        hint = self.tab._get('cfg_modes_hint')
        row_ctl = self.tab._mode_box.master
        icons = [w for w in row_ctl.winfo_children() if getattr(w, 'info_text', None) == hint]
        self.assertEqual(len(icons), 1)
        self.assertEqual(int(icons[0].grid_info()['column']), int(self.tab._mode_box.grid_info()['column']) + 1)
        labels = []
        stack = [self.tab]
        while stack:
            w = stack.pop()
            stack += w.winfo_children()
            if isinstance(w, ttk.Label) and w.cget('text') == hint:
                labels.append(w)
        self.assertEqual(labels, [])

    def test_export_via_the_core(self):
        path = os.path.abspath('exp.json')
        self.tab._secrets_var.set(True)
        self.root.update()
        self.assertTrue(self.tab._secrets_warn.cget('text'))
        question = self.export(path)
        self.assertEqual(self.tab.errors, [])
        question.assert_not_called()
        doc = T.load_export(path)
        self.assertTrue(doc['with_secrets'])
        self.assertNotIn('gui', doc['sections'])                # the GUI's own section stays here
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)  # written by the core (write_private)
        self.assertIn(path, self.tab._export_state.cget('text'))
        self.assertEqual(str(self.tab._export_btn.cget('state')), 'normal')

    def test_existing_file_is_asked_about(self):
        path = os.path.abspath('exp.json')
        self.export(path)
        self.assertFalse(T.load_export(path)['strip_addresses'])
        question = self.export(path, ask=False, _strip_var=True)          # no: the old file stays
        question.assert_called_once()
        self.assertIn('exp.json', question.call_args[0][1])
        self.assertFalse(T.load_export(path)['strip_addresses'])
        self.export(path, ask=True, _strip_var=True)                      # yes: overwrite=True
        self.assertEqual(self.tab.errors, [])
        self.assertTrue(T.load_export(path)['strip_addresses'])
        with open('foreign.json', 'w') as f:                               # not a PoPT export: never replaced
            f.write('{"other": 1}')
        self.export(os.path.abspath('foreign.json'), ask=True)
        self.assertEqual(self.tab.errors, [('file', 'cfg_err_exists_foreign', ())])
        with open('foreign.json', encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"other": 1}')

    def test_export_refusals_of_the_core(self):
        self.export(os.path.abspath(os.path.join('data', 'x.json')))
        self.assertEqual(self.tab.errors, [('file', 'cfg_err_data_dir', ())])
        self.export(os.path.abspath(os.path.join('no_such_dir', 'x.json')))
        self.assertEqual(self.tab.errors, [('file', 'cfg_err_path', ())])
        self.assertTrue(self.tab._export_state.cget('text'))
        self.assertFalse(os.path.exists(os.path.join('data', 'x.json')))

    def test_without_core_nothing_is_written(self):
        """ counter-check: no client, no work (the tab never writes itself) """
        self.main.ui_client = None
        with patch('gui.settings.cfg_transfer.tab.filedialog.asksaveasfilename',
                   return_value=os.path.abspath('exp.json')), self.assertLogs('PoPT', 'WARNING'):
            self.tab._export()
        self.assertEqual(self.tab.errors, [('file', 'cfg_err_no_core', ())])
        self.assertFalse(os.path.exists('exp.json'))
        self.assertFalse(self.tab._busy)

    def test_export_cancel_and_no_section(self):
        with patch('gui.settings.cfg_transfer.tab.filedialog.asksaveasfilename', return_value=''):
            self.tab._export()
        self.assertEqual(os.listdir('.'), ['data'])
        self.tab._set_all_sections(False)
        self.tab._export()
        self.assertEqual(self.tab.errors, [('sections', 'cfg_err_no_section', ())])
        self.assertTrue(self.tab._export_state.cget('text'))

    def load(self, path):
        self.tab.load_file(path)
        self.wait()

    def test_toggling_ports_asks_the_core_again(self):
        path = os.path.abspath('exp.json')
        self.export(path)
        self.load(path)
        with patch('gui.settings.cfg_transfer.tab.call_result', wraps=call_result_of_tab()) as call:
            self.tab.select_row('aprs')
            self.tab._sel_var.set(False)
            self.tab._on_sel_change()
            self.assertEqual(call.call_count, 0)                # no other section depends on 'aprs'
            self.tab.select_row('ports')
            self.tab._sel_var.set(False)
            self.tab._on_sel_change()
            self.wait()
            self.assertEqual(call.call_count, 1)
        self.assertNotIn('ports', call.call_args[1]['sections'])
        self.assertTrue(call.call_args[1]['dry_run'])
        self.assertEqual(self.tab._tree.selection(), ('ports',))
        self.assertEqual(self.tab._tree.set('ports', 'sel'), '☐')
        self.assertFalse(self.tab._import_form['selected']['ports'])

    def test_preview_then_import(self):
        path = os.path.abspath('exp.json')
        self.export(path)
        st = self.cfg.get_stat_CFGs()['MD1ABC']
        self.cfg.set_stat_CFG_fm_conf(dict(st, stat_parm_Name='Lokal'))     # the import shows and undoes it
        self.load(path)
        self.assertEqual(self.tab.errors, [])
        sections = [n for n in T.SECTIONS if n != 'gui']
        self.assertEqual(list(self.tab._tree.get_children()), sections)
        self.assertIn('exp.json', self.tab._file_label.cget('text'))
        self.assertEqual(str(self.tab._import_btn.cget('state')), 'normal')
        self.tab.select_row('stations')
        self.root.update()
        self.assertIn('stat_parm_Name', self.tab._details.get('1.0', 'end'))
        self.tab._mode_var.set(self.tab._mode_text(T.MODE_REPLACE))
        self.tab._on_mode_change()
        self.wait()
        self.assertEqual(self.tab._import_form['modes']['stations'], T.MODE_REPLACE)
        self.assertEqual(self.tab._tree.selection(), ('stations',))
        self.assertEqual(self.tab._tree.set('stations', 'mode'), self.tab._mode_text(T.MODE_REPLACE))
        for name in sections:
            self.tab._import_form['selected'][name] = name == 'stations'
        with patch('gui.settings.cfg_transfer.tab.messagebox.askyesno', return_value=True) as ask, \
                patch('gui.settings.cfg_transfer.tab.messagebox.showinfo') as info:
            self.tab._import()
            self.wait()
        self.assertEqual(self.tab.errors, [])
        self.assertIn(self.tab._get('cfg_sec_stations'), ask.call_args[0][1])
        info.assert_called_once()
        self.assertEqual(self.cfg.get_stat_CFGs()['MD1ABC']['stat_parm_Name'], 'Alpha')
        self.assertEqual(self.reinit_calls, [1])
        self.assertTrue(self.messages)
        self.assertTrue(os.path.isdir(os.path.join('data', 'backup')))

    def test_gui_section_of_a_file_stays_here(self):
        path = os.path.abspath('old.json')
        T.save_export(path, T.build_export(self.cfg, sections=['gui', 'aprs']))   # a file of an older PoPT
        self.load(path)
        self.assertEqual(list(self.tab._tree.get_children()), ['aprs'])
        self.assertIn(self.tab._get('cfg_sec_gui'), self.tab._file_label.cget('text'))

    def test_import_declined_changes_nothing(self):
        path = os.path.abspath('exp.json')
        self.export(path)
        st = self.cfg.get_stat_CFGs()['MD1ABC']
        self.cfg.set_stat_CFG_fm_conf(dict(st, stat_parm_Name='Lokal'))
        self.load(path)
        with patch('gui.settings.cfg_transfer.tab.messagebox.askyesno', return_value=False):
            self.tab._import()
        self.assertFalse(self.tab._busy)
        self.assertEqual(self.cfg.get_stat_CFGs()['MD1ABC']['stat_parm_Name'], 'Lokal')
        self.assertEqual(self.reinit_calls, [])
        self.assertFalse(os.path.exists(os.path.join('data', 'backup')))

    def test_bad_file(self):
        with open('bad.json', 'w') as f:
            f.write('not json')
        self.load(os.path.abspath('bad.json'))
        self.assertEqual(self.tab.errors[0][:2], ('file', 'cfg_err_invalid'))
        self.assertEqual(self.tab._tree.get_children(), ())
        self.assertEqual(str(self.tab._import_btn.cget('state')), 'disabled')
        self.assertTrue(self.tab._import_state.cget('text'))
        self.load(os.path.abspath('missing.json'))
        self.assertEqual(self.tab.errors[0][:2], ('file', 'cfg_err_read'))


def call_result_of_tab():
    from gui.settings.cfg_transfer import facade
    return facade.call_result


if __name__ == '__main__':
    unittest.main()
