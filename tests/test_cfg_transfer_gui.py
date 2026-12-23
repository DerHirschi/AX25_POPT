import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K6: settings tab Export/Import – Tk-free model and the tab itself
(plus the check of all cfg_ string keys of the DEV-Config tabs).

The tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY).
Each test works in its own temporary data/ dir with a fresh Main_CFG patched in.
Addresses are documentation examples (RFC 5737), the port is the usual example 10093.
"""
import ast
import json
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
                    'gui/settings/ftext_model.py', 'gui/settings/guiRxEchoSettings.py',
                    'gui/settings/rx_echo_model.py', 'gui/settings/guiDigiSettings.py',
                    'gui/settings/digi_model.py', 'gui/settings/gui1WireSettings.py',
                    'gui/settings/onewire_model.py', 'gui/settings/guiGPIO_Settings.py',
                    'gui/settings/gpio_model.py', 'gui/settings/guiMonColorSettings.py',
                    'cfg/cfg_schema.py',      # validation errors of the central schema (SC1)
                    'cfg/cfg_fnc.py', 'cfg/cfg_writer.py', 'cfg/popt_config.py',   # notices L3/L4
                    'cfg/logger_config.py',    # monitor note of the log archive at an update (U-4)
                    'cfg/cfg_migrate.py'):     # notice auto_conn off (U-5)
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                used |= set(re.findall(r"'(cfg_[a-z0-9_]+)'", f.read()))
        used -= {'cfg_schema', 'cfg_steps_done'}     # config keys in cfg_migrate, no texts
        used -= {'cfg_sec_', 'cfg_gen_log_', 'cfg_gen_log_retention_days', 'cfg_gen_log_max_mb', 'cfg_gen_log_files'}
        used |= {model.section_label_key(name) for name in T.SECTIONS}
        from cfg.logger_config import LOG_LIMITS
        used |= {'cfg_gen_log_' + key for key in LOG_LIMITS}     # built in the general tab
        used.add('cfg_transfer_tab')
        self.assertEqual(sorted(used - set(STR_TABLE_CONFIG)), [])
        self.assertEqual(sorted(set(STR_TABLE_CONFIG) - used), [])

    def test_model_is_tk_free(self):
        with open(os.path.join(ROOT, 'gui/settings/cfg_transfer/model.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        names = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                 for alias in node.names}
        modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertFalse({n for n in names | modules if n and n.startswith('tk')})


class ModelTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = filled_cfg()

    def test_export_form_and_errors(self):
        form = model.export_form()
        self.assertEqual(model.chosen_sections(form), list(T.SECTIONS))
        self.assertFalse(form['with_secrets'] or form['strip_addresses'])
        self.assertEqual(model.export_errors(form), [])
        form['sections'] = {name: False for name in T.SECTIONS}
        self.assertEqual(model.export_errors(form), [('sections', 'cfg_err_no_section', ())])
        self.assertEqual(model.run_export(self.cfg, form, 'x.json'), [('sections', 'cfg_err_no_section', ())])
        self.assertFalse(os.path.exists('x.json'))

    def test_default_filename(self):
        import datetime
        self.assertEqual(model.default_filename(datetime.datetime(2026, 12, 19, 6, 5)),
                         'popt_config_20261219-0605.json')

    def test_export_writes_file_with_options(self):
        form = model.export_form()
        form['sections'] = {name: name in ('ports', 'general') for name in T.SECTIONS}
        form['strip_addresses'] = True
        self.assertEqual(model.run_export(self.cfg, form, 'out/e.json'), [])
        with open('out/e.json', encoding='utf-8') as f:
            raw = json.load(f)
        self.assertEqual(list(raw['sections']), ['ports', 'general'])
        self.assertTrue(raw['strip_addresses'])
        self.assertNotIn('203.0.113.7', json.dumps(raw))

    def test_export_write_error(self):
        os.makedirs('blocked')
        errors = model.run_export(self.cfg, model.export_form(), 'blocked')     # a directory
        self.assertEqual(errors[0][:2], ('file', 'cfg_err_write'))

    def test_load_errors(self):
        self.assertEqual(model.load_file(''), (None, [('file', 'cfg_err_no_file', ())]))
        doc, errors = model.load_file('missing.json')
        self.assertIsNone(doc)
        self.assertEqual(errors[0][:2], ('file', 'cfg_err_read'))
        with open('bad.json', 'w') as f:
            f.write('{"format": "other"}')
        doc, errors = model.load_file('bad.json')
        self.assertEqual(errors[0][:2], ('file', 'cfg_err_invalid'))
        self.assertTrue(errors[0][2][0])

    def test_rows_info_and_import(self):
        model.run_export(self.cfg, model.export_form(), 'e.json')
        doc, errors = model.load_file('e.json')
        self.assertEqual(errors, [])
        info = model.file_info(doc)
        self.assertFalse(info['with_secrets'])
        self.assertEqual(info['sections'], list(T.SECTIONS))
        form = model.import_form(doc)
        rows = model.import_rows(self.cfg, doc, form)
        self.assertEqual([r['name'] for r in rows], list(T.SECTIONS))
        self.assertTrue(all(r['changes'] == 0 and not r['restart'] for r in rows))
        # into another installation: ports and stations are new
        other = Main_CFG()
        other._config['port_cfgs'] = {}
        other._config['stat_cfgs'] = {}
        rows = {r['name']: r for r in model.import_rows(other, doc, form)}
        self.assertTrue(rows['ports']['restart'])
        self.assertIn('+ port_cfgs › 0', rows['ports']['details'])
        form['selected'] = {name: name == 'ports' for name in form['selected']}
        result, errors = model.run_import(other, doc, form)
        self.assertEqual(errors, [])
        self.assertEqual(result['sections'], ['ports'])
        self.assertTrue(result['restart'])
        self.assertTrue(os.path.isdir(result['backup']))
        self.assertEqual(other.get_port_CFG_fm_id(0)['parm_PortName'], 'P0')
        self.assertEqual(other.get_stat_CFGs(), {})

    def test_kept_local_in_rows_and_text(self):
        # pipe finding M10: the dialog names the local fields the import does not take
        src = Main_CFG()
        ais = src.get_CFG_aprs_ais()
        ais['ais_host'] = ('aprs.example.org', 10093)
        src.set_CFG_aprs_ais(ais)
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['aprs'])))
        ais['ais_host'] = ('aprs.example.net', 10094)
        src.set_CFG_aprs_ais(ais)
        rows = model.import_rows(src, doc, model.import_form(doc))
        self.assertEqual(rows[0]['kept_local'], ['aprs_ais.ais_host'])
        self.assertEqual(model.kept_local_text(['a', 'b', 'c'], limit=2), 'a, b, … (+1)')
        self.assertEqual(model.kept_local_text([]), '')
        for row in STR_TABLE['cfg_import_kept_local']:
            self.assertIn('{}', row)

    def test_rows_follow_the_chosen_sections(self):
        # PLAN-AUTOMATION>CONFIG-9 KANN 1: the preview passes the chosen sections (automation rules on ports of
        # the same file); toggling 'ports' computes the rows again (TabTest.test_toggling_ports_refreshes_rows)
        doc = T.loads_export(T.dumps_export(T.build_export(Main_CFG(), sections=['ports', 'automation'])))
        form = model.import_form(doc)
        form['selected'] = {'ports': False, 'automation': True}
        with patch.object(T, 'preview_import', wraps=T.preview_import) as preview:
            model.import_rows(Main_CFG(), doc, form)
        self.assertEqual(preview.call_args[1]['sections'], ['automation'])
        self.assertEqual(model.PREVIEW_DEPENDS_ON, ('ports',))

    def test_import_reloads_the_running_mcast_server(self):
        # MULTICAST>CONFIG-6: the server keeps its own copy and wrote it back at shutdown
        self.cfg.set_MCast_CFG(dict(self.cfg.get_MCast_CFG(), mcast_member_timeout=77))
        model.run_export(self.cfg, model.export_form(), 'e.json')
        doc, _ = model.load_file('e.json')
        other = Main_CFG()
        other.set_MCast_CFG(dict(other.get_MCast_CFG(), mcast_member_timeout=5))
        seen = []

        class Server:
            def reinit_mcast_cfgs(self):
                seen.append(other.get_MCast_CFG()['mcast_member_timeout'])      # imported state already there

        class Handler:
            def get_mcast_server(self):
                return Server()

        form = model.import_form(doc)
        form['selected'] = {name: name in ('mcast', 'gui') for name in form['selected']}
        result, errors = model.run_import(other, doc, form, popt_handler=Handler())
        self.assertEqual(errors, [])
        self.assertEqual(seen, [77])                    # once, only for mcast
        # without a handler (tests, no core) the import still works
        result, errors = model.run_import(other, doc, form)
        self.assertEqual((errors, result['sections']), ([], ['mcast', 'gui']))

    def test_reload_running(self):
        calls = []

        class Server:
            def reinit_mcast_cfgs(self):
                calls.append('reinit')

        class Handler:
            def __init__(self, server):
                self.server = server

            def get_mcast_server(self):
                return self.server

        self.assertTrue(model.reload_running(Handler(Server()), 'mcast'))
        self.assertEqual(calls, ['reinit'])
        self.assertFalse(model.reload_running(Handler(Server()), 'gui'))        # nothing keeps a copy
        self.assertFalse(model.reload_running(None, 'mcast'))
        self.assertFalse(model.reload_running(Handler(None), 'mcast'))

        class Broken:
            def reinit_mcast_cfgs(self):
                raise RuntimeError('boom')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(model.reload_running(Handler(Broken()), 'mcast'))   # never raises
        self.assertEqual(calls, ['reinit'])

    def test_import_errors(self):
        self.assertEqual(model.import_errors(None, {}), [('file', 'cfg_err_no_file', ())])
        model.run_export(self.cfg, model.export_form(), 'e.json')
        doc, _ = model.load_file('e.json')
        form = model.import_form(doc)
        form['selected'] = {name: False for name in form['selected']}
        self.assertEqual(model.run_import(self.cfg, doc, form), (None, [('sections', 'cfg_err_no_section', ())]))

    def test_change_lines_cut(self):
        changes = [('changed', ('a', i)) for i in range(model.MAX_DETAIL_LINES + 5)]
        lines = model.change_lines(changes)
        self.assertEqual(len(lines), model.MAX_DETAIL_LINES)
        self.assertEqual(lines[0], '~ a › 0')
        self.assertEqual(model.path_text(()), '–')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TabTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = filled_cfg()
        self._patch = patch('gui.settings.cfg_transfer.tab.POPT_CFG', self.cfg)
        self._patch.start()
        from tkinter import ttk
        from gui.settings.cfg_transfer.tab import ConfigTransferTab
        self.reinit_calls = []
        self.messages = []
        test = self

        class FakeSettingsWin:
            def reinit_tabs(self):
                test.reinit_calls.append(1)

            def after_idle(self, fn):
                fn()

            def get_root_gui(self):
                class Root:
                    def sysMsg_to_monitor(self, text):
                        test.messages.append(text)
                return Root()

        notebook = ttk.Notebook(self.root)
        self.tab = ConfigTransferTab(notebook, FakeSettingsWin())
        notebook.add(self.tab, text='x')
        notebook.pack()
        self.root.update()

    def tearDown(self):
        self._patch.stop()
        self.root.destroy()
        super().tearDown()

    def test_export_via_dialog(self):
        path = os.path.abspath('exp.json')
        self.tab._secrets_var.set(True)
        self.root.update()
        self.assertTrue(self.tab._secrets_warn.cget('text'))
        with patch('gui.settings.cfg_transfer.tab.filedialog.asksaveasfilename', return_value=path):
            self.tab._export()
        self.assertEqual(self.tab.errors, [])
        self.assertTrue(T.load_export(path)['with_secrets'])
        self.assertIn(path, self.tab._export_state.cget('text'))

    def test_export_cancel_and_no_section(self):
        with patch('gui.settings.cfg_transfer.tab.filedialog.asksaveasfilename', return_value=''):
            self.tab._export()
        self.assertEqual(os.listdir('.'), ['data'])
        self.tab._set_all_sections(False)
        self.tab._export()
        self.assertEqual(self.tab.errors, [('sections', 'cfg_err_no_section', ())])
        self.assertTrue(self.tab._export_state.cget('text'))

    def test_toggling_ports_refreshes_rows(self):
        path = os.path.abspath('exp.json')
        model.run_export(self.cfg, model.export_form(), path)
        self.tab.load_file(path)
        self.root.update()
        with patch.object(model, 'import_rows', wraps=model.import_rows) as rows:
            self.tab.select_row('gui')
            self.tab._sel_var.set(False)
            self.tab._on_sel_change()
            self.assertEqual(rows.call_count, 0)                # no other section depends on 'gui'
            self.tab.select_row('ports')
            self.tab._sel_var.set(False)
            self.tab._on_sel_change()
            self.assertEqual(rows.call_count, 1)
        self.assertEqual(self.tab._tree.selection(), ('ports',))
        self.assertEqual(self.tab._tree.set('ports', 'sel'), '☐')
        self.assertFalse(self.tab._import_form['selected']['ports'])

    def test_load_select_mode_and_import(self):
        path = os.path.abspath('exp.json')
        model.run_export(self.cfg, model.export_form(), path)
        # change the local config so the import shows a change
        gui = self.cfg.load_guiPARM_main()
        gui['gui_cfg_qth'] = 'Lokal'
        self.cfg.set_guiPARM_main(gui)
        self.tab.load_file(path)
        self.root.update()
        self.assertEqual(self.tab.errors, [])
        self.assertEqual(len(self.tab._tree.get_children()), len(T.SECTIONS))
        self.assertIn('exp.json', self.tab._file_label.cget('text'))
        self.assertEqual(str(self.tab._import_btn.cget('state')), 'normal')
        # select the GUI row: details list the change
        self.tab.select_row('gui')
        self.root.update()
        self.assertIn('gui_cfg_qth', self.tab._details.get('1.0', 'end'))
        # mode replace for this row
        self.tab._mode_var.set(self.tab._mode_text(T.MODE_REPLACE))
        self.tab._on_mode_change()
        self.root.update()
        self.assertEqual(self.tab._import_form['modes']['gui'], T.MODE_REPLACE)
        self.assertEqual(self.tab._tree.selection(), ('gui',))
        # only the GUI section
        for name in T.SECTIONS:
            self.tab._import_form['selected'][name] = name == 'gui'
        with patch('gui.settings.cfg_transfer.tab.messagebox.askyesno', return_value=True) as ask, \
                patch('gui.settings.cfg_transfer.tab.messagebox.showinfo') as info:
            self.tab._import()
        self.assertEqual(self.tab.errors, [])
        self.assertIn(self.tab._get('cfg_sec_gui'), ask.call_args[0][1])
        info.assert_called_once()
        self.assertEqual(self.cfg.get_guiCFG_qth(), '')
        self.assertEqual(self.reinit_calls, [1])
        self.assertTrue(self.messages)
        self.assertTrue(os.path.isdir(os.path.join('data', 'backup')))

    def test_import_declined_changes_nothing(self):
        path = os.path.abspath('exp.json')
        model.run_export(self.cfg, model.export_form(), path)
        self.cfg.set_guiCFG_qth('Lokal')
        self.tab.load_file(path)
        with patch('gui.settings.cfg_transfer.tab.messagebox.askyesno', return_value=False):
            self.tab._import()
        self.assertEqual(self.cfg.get_guiCFG_qth(), 'Lokal')
        self.assertEqual(self.reinit_calls, [])
        self.assertFalse(os.path.exists(os.path.join('data', 'backup')))

    def test_bad_file(self):
        with open('bad.json', 'w') as f:
            f.write('not json')
        self.tab.load_file('bad.json')
        self.root.update()
        self.assertEqual(self.tab.errors[0][:2], ('file', 'cfg_err_invalid'))
        self.assertEqual(self.tab._tree.get_children(), ())
        self.assertEqual(str(self.tab._import_btn.cget('state')), 'disabled')
        self.assertTrue(self.tab._import_state.cget('text'))


if __name__ == '__main__':
    unittest.main()
