"""
PRIO 52 P52-4: settings tab "Text variants" of a station (gui/settings/station_text_model.py, Tk-free,
and gui/settings/guiStationTextTab.py in the station window). Review conditions DEV-GUI (GUI>CLI-6):
files are only written/deleted when the station is saved (delete -> cancel -> files still there),
errors block the save like an invalid call, strings in 11 languages (cfg/string_tab_stationtext.py).
The Tk tests need a display: run headless with xvfb-run -a (skipped without DISPLAY). Invented calls only.
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from datetime import datetime
from tkinter import ttk
from unittest.mock import patch

from cfg.station_text_cfg import STAT_KEY
from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT, _DE_EN
from gui.settings import station_text_model as M
from tests.display_ok import display_ok

CALL = 'MD1NODE'
NOON = datetime(2026, 12, 22, 12, 0)
NIGHT = datetime(2026, 12, 22, 23, 0)
CFG = {'variants': ['kurz', 'nacht'], 'port_variant': {1: '-', 2: 'kurz'},
       'schedule': [{'variant': 'nacht', 'from': '22:00', 'to': '06:00', 'days': 'all'}]}
FILES = {'MD1NODE.kurz.ctx': 'Kurz', 'MD1NODE.nacht.ctx': 'Nacht', 'MD1NODE.nacht.btx': 'Gute Nacht'}


def form():
    return M.form_from_cfg(CFG, FILES.get, CALL)


class TestModel(unittest.TestCase):
    def test_round_trip_unchanged(self):
        f = form()
        self.assertEqual(M.names(f), ['kurz', 'nacht'])
        self.assertEqual(f['variants'][1]['texts']['btx'], 'Gute Nacht')
        self.assertEqual(f['schedule'][0]['days'], list(range(7)))
        cfg, writes, deletes, errors = M.collect(f, CALL)
        self.assertEqual(errors, [])
        self.assertEqual(cfg, CFG)
        self.assertEqual(writes, FILES)
        self.assertNotIn('MD1NODE.kurz.ctx', deletes)
        self.assertIn('MD1NODE.kurz.btx', deletes)          # empty text: no file

    def test_empty_form_gives_no_cfg(self):
        f = M.form_from_cfg({}, FILES.get, CALL)
        self.assertEqual(M.collect(f, CALL), ({}, {}, [], []))

    def test_add_rename_remove(self):
        f = form()
        self.assertEqual(M.add_variant(f, 'DX'), '')
        self.assertEqual(M.names(f)[-1], 'dx')
        self.assertEqual(M.add_variant(f, 'dx'), 'stx_err_dup')
        self.assertEqual(M.add_variant(f, '../x'), 'stx_err_name')
        self.assertEqual(M.rename_variant(f, 'kurz', 'knapp'), '')
        self.assertEqual(f['ports'][2], 'knapp')
        self.assertEqual(M.rename_variant(f, 'knapp', 'nacht'), 'stx_err_dup')
        M.remove_variant(f, 'nacht')
        self.assertEqual(f['schedule'], [])
        cfg, writes, deletes, errors = M.collect(f, CALL)
        self.assertEqual(cfg['variants'], ['knapp', 'dx'])
        self.assertEqual(cfg['port_variant'], {1: '-', 2: 'knapp'})
        self.assertIn('MD1NODE.knapp.ctx', writes)
        for gone in ('MD1NODE.kurz.ctx', 'MD1NODE.nacht.ctx', 'MD1NODE.nacht.btx'):
            self.assertIn(gone, deletes)

    def test_limits(self):
        f = M.form_from_cfg({}, FILES.get, CALL)
        self.assertEqual(M.add_window(f), 'stx_err_no_variant')
        for i in range(8):
            self.assertEqual(M.add_variant(f, f'v{i}'), '')
            self.assertEqual(M.add_window(f), '')
        self.assertEqual(M.add_variant(f, 'zu'), 'stx_err_max')
        self.assertEqual(M.add_window(f), 'stx_err_max_win')

    def test_errors_block_collect(self):
        f = form()
        f['schedule'].append({'variant': 'kurz', 'from': '7:00', 'to': '25:00', 'days': []})
        f['ports'][3] = 'fremd'
        cfg, writes, deletes, errors = M.collect(f, CALL)
        self.assertIsNone(cfg)
        self.assertEqual((writes, deletes), ({}, []))
        keys = [k for _f, k, _a in errors]
        self.assertEqual(keys.count('stx_err_win_time'), 2)
        self.assertIn('stx_err_win_days', keys)
        self.assertIn('stx_err_port_variant', keys)

    def test_days_and_whole_week(self):
        f = form()
        f['schedule'][0]['days'] = [5, 6]
        self.assertEqual(M.to_cfg(f)['schedule'][0]['days'], [5, 6])
        f['schedule'][0]['days'] = list(range(7))
        self.assertEqual(M.to_cfg(f)['schedule'][0]['days'], 'all')

    def test_preview(self):
        f = form()
        normal = {'ctx': 'Normal'}
        self.assertEqual(M.preview(f, CALL, 'ctx', 0, NOON, '', normal), ('Normal', 'normal'))
        self.assertEqual(M.preview(f, CALL, 'ctx', 2, NOON, '', normal), ('Kurz', 'port:kurz'))
        self.assertEqual(M.preview(f, CALL, 'ctx', 2, NIGHT, '', normal), ('Nacht', 'schedule:nacht'))
        self.assertEqual(M.preview(f, CALL, 'ctx', 1, NOON, '', normal), ('', 'off'))
        self.assertEqual(M.preview(f, CALL, 'ctx', 0, NOON, 'kurz', normal), ('Kurz', 'state:kurz'))
        f['port_mode'] = 'append'
        self.assertEqual(M.preview(f, CALL, 'ctx', 2, NIGHT, '', normal)[0], 'Nacht\nKurz')
        f['variants'][0]['texts']['ctx'] = ''              # unsaved edit counts: falls through
        f['port_mode'] = 'replace'
        self.assertEqual(M.preview(f, CALL, 'ctx', 2, NOON, '', normal), ('Normal', 'port:kurz'))

    def test_preview_ignores_the_running_state(self):
        from cli import station_texts
        station_texts.set_active_variant(CALL, 'nacht')
        self.addCleanup(station_texts.set_active_variant, CALL, '')
        self.assertEqual(M.preview(form(), CALL, 'ctx', 2, NOON, '', {'ctx': 'N'}), ('Kurz', 'port:kurz'))


class TestStrings(unittest.TestCase):
    def test_eleven_languages_and_placeholders(self):
        for key, row in STR_TABLE_STATIONTEXT.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(isinstance(t, str) and t for t in row), key)
            for text in row:
                self.assertEqual(text.count('{}'), _DE_EN[key][1].count('{}'), (key, text))
        for row in STR_TABLE_STATIONTEXT['stx_weekdays']:
            self.assertEqual(len(row.split()), 7, row)

    def test_merged_and_every_used_key_exists(self):
        from cfg.string_tab import STR_TABLE
        import re
        for key in STR_TABLE_STATIONTEXT:
            self.assertIn(key, STR_TABLE)
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        used = set()
        for name in ('gui/settings/guiStationTextTab.py', 'gui/settings/station_text_model.py',
                     'gui/settings/guiStationSettings.py'):
            with open(os.path.join(here, name), encoding='utf-8') as fh:
                used |= set(re.findall(r"'(stx_[a-z_]+)'", fh.read()))
        used |= {f'stx_reason_{w}' for w in ('off', 'state', 'schedule', 'port', 'normal')}
        self.assertEqual(sorted(used - set(STR_TABLE_STATIONTEXT)), [])


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.settings.guiStationTextTab import StationTextTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.tab = StationTextTab(nb, CALL, CFG, FILES.get, [(0, 'P0'), (1, 'P1'), (2, 'P2')],
                                  normal_texts=lambda: {'ctx': 'Normal'})
        nb.add(self.tab, text='x')
        self.saved, self.deleted = {}, []

    def _apply(self):
        return self.tab.apply(CALL, lambda n, t: self.saved.__setitem__(n, t), self.deleted.append)

    def test_shows_cfg_and_saves_unchanged(self):
        self.assertEqual(list(self.tab._var_list.get(0, 'end')), ['kurz', 'nacht'])
        self.assertEqual(self.tab._editor.get('1.0', 'end-1c'), 'Kurz')
        self.assertEqual(len(self.tab._sched_rows), 1)
        self.assertEqual(self.tab.errors(), [])
        self.assertEqual(self._apply(), CFG)
        self.assertEqual(self.saved, FILES)

    def test_edit_new_variant_port_off_and_mode(self):
        self.assertEqual(self.tab._new_variant('dx'), '')
        self.tab._editor.insert('1.0', 'DX hier')
        self.tab._port_vars[0].set('dx')
        self.tab._port_vars[2].set(self.tab._port_display()[1])         # no C-text
        self.tab._mode_var.set('append')
        cfg = self._apply()
        self.assertEqual(cfg['port_variant'], {0: 'dx', 1: '-', 2: '-'})
        self.assertEqual(cfg['port_mode'], 'append')
        self.assertEqual(self.saved['MD1NODE.dx.ctx'], 'DX hier')

    def test_delete_writes_nothing_until_save(self):
        self.tab._var_list.selection_clear(0, 'end')
        self.tab._var_list.selection_set(1)
        self.tab._select_variant()
        self.assertTrue(self.tab._delete_variant(ask=False))
        self.assertEqual((self.saved, self.deleted), ({}, []))         # cancel now: nothing happened
        cfg = self._apply()
        self.assertEqual(cfg['variants'], ['kurz'])
        self.assertNotIn('schedule', cfg)
        self.assertIn('MD1NODE.nacht.ctx', self.deleted)
        self.assertIn('MD1NODE.nacht.btx', self.deleted)

    def test_schedule_errors_and_rows(self):
        self.assertEqual(self.tab._add_window(), '')
        self.assertEqual(len(self.tab._sched_rows), 2)
        self.tab._sched_rows[1]['from'].set('25:00')
        self.tab._changed()
        self.assertIn('stx_err_win_time', [k for _f, k, _a in self.tab.errors()])
        self.assertIn('✕', self.tab._state_label.cget('text'))
        self.assertIsNone(self._apply())
        self.assertEqual((self.saved, self.deleted), ({}, []))
        self.tab._remove_window(1)
        self.assertEqual(self.tab.errors(), [])

    def test_preview_in_the_tab(self):
        self.tab._prev_port.set('2  P2')
        self.tab._prev_time.set('12:00')
        self.assertEqual(self.tab.show_preview(), ('Kurz', 'port:kurz'))
        self.tab._prev_time.set('23:00')
        self.assertEqual(self.tab.show_preview(), ('Nacht', 'schedule:nacht'))
        self.tab._prev_port.set('1  P1')
        self.assertEqual(self.tab.show_preview(), ('', 'off'))
        self.tab._prev_time.set('x')
        self.assertEqual(self.tab.show_preview(), (None, None))


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestStationWindow(unittest.TestCase):
    """ The real station settings tab: save writes/deletes, cancel (no save) leaves the files """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, 'u', CALL))
        for name, text in FILES.items():
            with open(os.path.join(self.tmp, 'u', CALL, name), 'w') as fh:
                fh.write(text)
        from settings_fake import station_texts_over_core
        station_texts_over_core(self, self.tmp, [CALL])         # R58: the texts go over the core
        for p in (patch('gui.settings.guiStationSettings.POPT_CFG.get_station_text_cfg', return_value=CFG),
                  patch('gui.settings.guiStationSettings.POPT_CFG.get_port_CFGs',
                        return_value={0: {'parm_PortName': 'P0'}, 2: {'parm_PortName': 'P2'}})):
            p.start()
            self.addCleanup(p.stop)
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.root.style_name = 'default'
        self.stat = StatSetTab({'stat_parm_Call': CALL, 'stat_parm_cli': 'NODE'}, nb, self.root)

    def _files(self):
        return sorted(os.listdir(os.path.join(self.tmp, 'u', CALL)))

    def test_tab_is_in_the_text_notebook(self):
        tabs = [self.stat._textTab.tab(t, 'text') for t in self.stat._textTab.tabs()]
        news = tabs.index(self.stat._getTabStr('st_tab_news'))     # GUI-295 short labels
        self.assertEqual(tabs[news + 2], self.stat._getTabStr('st_tab_variants'))    # after 'Unknown'
        self.assertEqual(sorted(p for p, _n in self.stat.text_variant_tab._ports), [0, 1, 2])   # 1 from the cfg

    def test_delete_then_cancel_keeps_files(self):
        tab = self.stat.text_variant_tab
        tab._var_list.selection_clear(0, 'end')
        tab._var_list.selection_set(1)
        tab._select_variant()
        tab._delete_variant(ask=False)
        self.assertEqual(self._files(), sorted(FILES))        # cancel: the window is just closed

    def test_delete_then_save(self):
        tab = self.stat.text_variant_tab
        tab._var_list.selection_clear(0, 'end')
        tab._var_list.selection_set(1)
        tab._select_variant()
        tab._delete_variant(ask=False)
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat.set_vars_to_cfg()
        files = self._files()
        self.assertIn('MD1NODE.kurz.ctx', files)
        self.assertNotIn('MD1NODE.nacht.ctx', files)
        self.assertNotIn('MD1NODE.nacht.btx', files)
        self.assertEqual(self.stat.get_new_stat_sett()[STAT_KEY]['variants'], ['kurz'])

    def test_errors_block_the_save(self):
        from types import SimpleNamespace
        from gui.settings.guiStationSettings import StationSettingsWin
        tab = self.stat.text_variant_tab
        tab._add_window()
        tab._sched_rows[-1]['to'].set('9')
        win = SimpleNamespace(_tab_list=[self.stat], _tabControl=self.stat._textTab, _getTabStr=self.stat._getTabStr)
        with patch('gui.settings.guiStationSettings.messagebox.showerror') as err:
            self.assertFalse(StationSettingsWin._text_vali(win))
        self.assertIn(CALL, err.call_args[0][1])
        tab._remove_window(len(tab._sched_rows) - 1)
        self.assertTrue(StationSettingsWin._text_vali(win))

    def test_unknown_command_text(self):
        """ U1 decision 3: own tab after News; text saved as <Call>.utx, empty deletes the file """
        tabs = [self.stat._textTab.tab(t, 'text') for t in self.stat._textTab.tabs()]
        news = tabs.index(self.stat._getTabStr('st_tab_news'))     # GUI-295 short labels
        self.assertEqual(tabs[news + 1], self.stat._getTabStr('st_tab_unknown'))
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat._unknown_text_ent.insert('1.0', 'Kenne ich nicht.')
            self.stat.set_vars_to_cfg()
            self.assertIn('MD1NODE.utx', self._files())
            self.stat._unknown_text_ent.delete('1.0', 'end')
            self.stat.set_vars_to_cfg()
            self.assertNotIn('MD1NODE.utx', self._files())

    def test_prompt_template(self):
        """ U1 decision 2: prompt per station; the PoPT preset and '' store no key """
        from types import SimpleNamespace
        from cli import cli_prompt
        from gui.settings.guiStationSettings import StationSettingsWin
        self.assertEqual(self.stat._prompt_var.get(), cli_prompt.PROMPT_POPT)
        self.assertEqual(tuple(self.stat._prompt['values']), cli_prompt.PRESETS)
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat._prompt_var.set(cli_prompt.PROMPT_TNN)
            self.stat.set_vars_to_cfg()
            self.assertEqual(self.stat.get_new_stat_sett()[cli_prompt.PROMPT_KEY], cli_prompt.PROMPT_TNN)
            self.stat._prompt_var.set(cli_prompt.PROMPT_POPT)
            self.stat.set_vars_to_cfg()
            self.assertNotIn(cli_prompt.PROMPT_KEY, self.stat.get_new_stat_sett())
        win = SimpleNamespace(_tab_list=[self.stat], _tabControl=self.stat._textTab, _getTabStr=self.stat._getTabStr)
        self.stat._prompt_var.set('x' * 61)
        with patch('gui.settings.guiStationSettings.messagebox.showerror') as err:
            self.assertFalse(StationSettingsWin._text_vali(win))
        self.assertIn('60', err.call_args[0][1])
        self.stat._prompt_var.set('')
        self.assertTrue(StationSettingsWin._text_vali(win))

    def test_winstop_switches(self):
        """ WinSTOP name exchange: five switches; the key is stored only when it differs from the defaults """
        from cli import cli_winstop
        self.assertEqual({k: v.get() for k, v in self.stat._ws_vars.items()}, cli_winstop.DEFAULTS)
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat._ws_vars['si_answer'].set(False)
            self.stat.set_vars_to_cfg()
            self.assertEqual(self.stat.get_new_stat_sett()[cli_winstop.WINSTOP_KEY],
                             dict(cli_winstop.DEFAULTS, si_answer=False))
            self.stat._ws_vars['si_answer'].set(True)
            self.stat.set_vars_to_cfg()
            self.assertNotIn(cli_winstop.WINSTOP_KEY, self.stat.get_new_stat_sett())

    def test_all_variants_gone_removes_the_key(self):
        tab = self.stat.text_variant_tab
        for _ in range(2):
            tab._var_list.selection_set(0)
            tab._select_variant()
            tab._delete_variant(ask=False)
        self.stat._new_station_setting[STAT_KEY] = CFG
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat.set_vars_to_cfg()
        self.assertEqual(self.stat.get_new_stat_sett()[STAT_KEY], {'port_variant': {1: '-'}})   # port 1 stays off
        tab._port_vars[1].set(tab._port_display()[0])
        with patch('gui.settings.guiStationSettings.POPT_CFG.del_pipe_CFG'):
            self.stat.set_vars_to_cfg()
        self.assertNotIn(STAT_KEY, self.stat.get_new_stat_sett())


if __name__ == '__main__':
    unittest.main()
