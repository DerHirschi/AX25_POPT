import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Gap audit R42 U2 (DEV-DB): settings page "Database" for db_cfg (backend, MySQL login) and db_maint_cfg (nightly
job). Tk-free model gui/settings/db_model.py, the page gui/settings/guiDBSettings.py (MySQL fields only with
MySQL, masked password, save, errors) and the rule B-0400 (no scrolling, all languages, MySQL layout too).
All values are invented (RFC 5737 addresses, MD<n> calls).
"""
import os
import tkinter as tk
import unittest
from unittest import mock

from cfg.db_cfg import getNew_db_cfg, getNew_db_maint_cfg
from cfg.string_tab_db import STR_TABLE_DB
from gui.settings import db_model as dm
from settings_fit_base import PageFitTest, all_langs
from tests.display_ok import display_ok

PW = ' geheim x7 '          # invented; a password keeps its spaces
BACKUP_DIR = os.path.abspath(os.path.join(os.sep, 'srv', 'popt-backup'))


def mysql_form(form):
    form.update(backend='mysql', host='192.0.2.10', port='3307', name='popt', user='md1abc', password=PW)
    return form


class TestModel(unittest.TestCase):
    def setUp(self):
        self.db = dict(getNew_db_cfg(), backend='sqlite')
        self.maint = getNew_db_maint_cfg()
        self.form = dm.form_from_cfg(self.db, self.maint)

    def test_every_key_has_a_field(self):
        keys = [key for fields in dm.TABS.values() for key, _typ in fields]
        self.assertEqual(sorted(keys), sorted(list(getNew_db_cfg()) + list(getNew_db_maint_cfg())))
        for tab in dm.TABS:
            self.assertIn(tab, STR_TABLE_DB)
        for key in keys:
            self.assertTrue(dm.label(key, 0) and dm.label(key, 1), key)

    def test_peer_params_max(self):
        """ R43 (CONFIG>DB-9): range 100..50000 from MAINT_LIMITS, saved as a number """
        for text, ok in (('99', False), ('100', True), ('50000', True), ('50001', False), ('x', False)):
            form = dict(self.form, peer_params_max=text)
            _db, maint, errors = dm.collect(form, self.db, self.maint)
            self.assertEqual(not errors, ok, text)
            if ok:
                self.assertEqual(maint['peer_params_max'], int(text))
            else:
                self.assertEqual(errors[0][:2], ('peer_params_max', 'db_err_range'))

    def test_peer_params_switch(self):
        """ R43 (CONFIG>DB-10): the off switch is saved as a bool, factory on """
        self.assertIs(self.form['peer_params'], True)
        _db, maint, errors = dm.collect(dict(self.form, peer_params=False), self.db, self.maint)
        self.assertEqual(errors, [])
        self.assertIs(maint['peer_params'], False)
        self.assertEqual(maint, dict(self.maint, peer_params=False))

    def test_unchanged(self):
        self.assertEqual(dm.collect(self.form, self.db, self.maint), (self.db, self.maint, []))
        self.assertFalse(dm.has_changes(self.form, self.db, self.maint))

    def test_old_config_without_the_sections(self):
        form = dm.form_from_cfg({}, {})
        db, maint, errors = dm.collect(form, {}, {})
        self.assertEqual(errors, [])
        self.assertEqual(maint, getNew_db_maint_cfg())

    def test_mysql_values(self):
        db, maint, errors = dm.collect(mysql_form(self.form), self.db, self.maint)
        self.assertEqual(errors, [])
        self.assertEqual((db['backend'], db['host'], db['port'], db['name'], db['user'], db['password']),
                         ('mysql', '192.0.2.10', 3307, 'popt', 'md1abc', PW))
        self.assertEqual(maint, self.maint)
        self.assertTrue(dm.has_changes(self.form, self.db, self.maint))

    def test_mysql_needs_its_login(self):
        mysql_form(self.form).update(host='', name=' ', user='')
        db, maint, errors = dm.collect(self.form, self.db, self.maint)
        self.assertEqual((db, maint), (self.db, self.maint))
        self.assertEqual(sorted((f, k) for f, k, _a in errors),
                         [('host', 'db_err_needed'), ('name', 'db_err_needed'), ('user', 'db_err_needed')])

    def test_sqlite_keeps_the_hidden_login(self):
        stored = dict(self.db, host='192.0.2.20', user='md2xyz', password=PW)
        form = dm.form_from_cfg(stored, self.maint)
        form.update(port='x', host='a b')                  # hidden with SQLite: not read
        db, _maint, errors = dm.collect(form, stored, self.maint)
        self.assertEqual(errors, [])
        self.assertEqual(db, stored)
        form['backend'] = 'mysql'
        _db, _maint, errors = dm.collect(form, stored, self.maint)
        self.assertEqual(sorted(f for f, _k, _a in errors), ['host', 'port'])

    def test_maint_values(self):
        weekday = next(t for t, v in dm.choice_texts('check_weekday', 1).items() if v == 2)
        self.form.update(backup_on=True, time='02:15', backup_dir=BACKUP_DIR, keep_daily='7', keep_weekly='4',
                         check_on=False, check_weekday=2, conn_hist_keep_days='0', bbs_hold_log_keep_days='30',
                         net_inventory_purge_on=False)
        self.assertTrue(weekday)
        db, maint, errors = dm.collect(self.form, self.db, self.maint)
        self.assertEqual(errors, [])
        self.assertEqual(db, self.db)
        self.assertEqual(maint, dict(self.maint, backup_on=True, time='02:15', backup_dir=BACKUP_DIR, keep_daily=7,
                                     keep_weekly=4, check_on=False, check_weekday=2, conn_hist_keep_days=0,
                                     bbs_hold_log_keep_days=30, net_inventory_purge_on=False))

    def test_errors_keep_old_and_never_show_the_password(self):
        mysql_form(self.form).update(time='25:00', backup_dir='relative/dir', keep_daily='0',
                                     conn_hist_keep_days='-1', host='a b', port='70000',
                                     password='geheim\nzweite', check_weekday='9')
        db, maint, errors = dm.collect(self.form, self.db, self.maint)
        self.assertEqual((db, maint), (self.db, self.maint))
        self.assertEqual(sorted(f for f, _k, _a in errors),
                         ['backup_dir', 'check_weekday', 'conn_hist_keep_days', 'host', 'keep_daily', 'password',
                          'port', 'time'])
        for _f, key, args in errors:
            self.assertIn(key, STR_TABLE_DB)
            self.assertNotIn('geheim', repr(args))

    def test_unknown_keys_are_kept(self):
        maint = dict(self.maint, future_key=5)
        db = dict(self.db, future_db=1)
        new_db, new_maint, errors = dm.collect(dm.form_from_cfg(db, maint), db, maint)
        self.assertEqual(errors, [])
        self.assertEqual((new_db['future_db'], new_maint['future_key']), (1, 5))

    def test_visible_fields(self):
        self.assertFalse(dm.visible_fields('sqlite') & set(dm.MYSQL_FIELDS))
        self.assertTrue(set(dm.MYSQL_FIELDS) <= dm.visible_fields('mysql'))

    def test_strings_complete(self):
        for key, row in STR_TABLE_DB.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        for key in ('db_err_range', 'db_err_field', 'db_err_needed', 'db_err_time', 'db_err_path'):
            for text in STR_TABLE_DB[key]:
                self.assertEqual(text.count('{}'), 3 if key == 'db_err_range' else 1, (key, text))


class TestPageListed(unittest.TestCase):
    def test_page_in_the_settings_window(self):
        from test_gui_settings_pages_fit import window_pages
        self.assertEqual(window_pages()['db_settings'], ('gui.settings.guiDBSettings', 'DBSettings'))


class GuiCase(unittest.TestCase):
    def setUp(self):
        if not display_ok():
            self.skipTest('no display (use xvfb-run)')
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        self.stored = {'db': dict(getNew_db_cfg(), backend='sqlite'), 'maint': getNew_db_maint_cfg()}
        from cfg.popt_config import POPT_CFG
        self.patches = [mock.patch.object(POPT_CFG, 'get_db_cfg', lambda: dict(self.stored['db'])),
                        mock.patch.object(POPT_CFG, 'set_db_cfg', lambda c: self.stored.update(db=c)),
                        mock.patch.object(POPT_CFG, 'get_db_maint_cfg', lambda: dict(self.stored['maint'])),
                        mock.patch.object(POPT_CFG, 'set_db_maint_cfg', lambda c: self.stored.update(maint=c))]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tk.destroy()

    def page(self, parent=None):
        from gui.settings.guiDBSettings import DBSettings
        tab = DBSettings(parent or self.tk)
        tab.pack(fill='both', expand=True)
        return tab

    def set_choice(self, tab, key, value):
        text = next(t for t, v in tab._choice[key].items() if v == value)
        tab._vars[key].set(text)


class TestPage(GuiCase):

    def test_mysql_fields_only_with_mysql(self):
        tab = self.page()
        self.tk.update_idletasks()
        self.assertFalse(tab._rows['host'][0].winfo_manager())
        self.assertTrue(tab._sqlite_hint.winfo_manager())
        self.set_choice(tab, 'backend', 'mysql')
        self.assertTrue(tab._rows['host'][0].winfo_manager())
        self.assertTrue(tab._rows['password'][0].winfo_manager())
        self.assertFalse(tab._sqlite_hint.winfo_manager())
        tab.destroy_win()

    def test_password_masked_until_shown(self):
        self.stored['db'].update(backend='mysql', host='192.0.2.10', name='popt', user='md1abc', password=PW)
        tab = self.page()
        from gui.settings.guiDBSettings import MASK
        self.assertEqual(tab._password_entry.cget('show'), MASK)
        tab._show_pw.set(True)
        tab._toggle_password()
        self.assertEqual(tab._password_entry.cget('show'), '')
        tab._show_pw.set(False)
        tab._toggle_password()
        self.assertTrue(tab._password_entry.cget('show'))
        tab.destroy_win()

    def test_change_save_error(self):
        tab = self.page()
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        tab._vars['backup_on'].set(True)
        tab._vars['keep_daily'].set('5')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual((self.stored['maint']['backup_on'], self.stored['maint']['keep_daily']), (True, 5))
        self.assertEqual(self.stored['db']['backend'], 'sqlite')
        self.assertFalse(tab.has_changes())
        tab._vars['time'].set('3 Uhr')
        self.assertFalse(tab.save_config())
        self.assertTrue(tab._error_label.cget('text'))
        self.assertEqual(self.stored['maint']['time'], getNew_db_maint_cfg()['time'])
        tab.destroy_win()

    def test_switch_to_mysql_is_saved(self):
        tab = self.page()
        self.set_choice(tab, 'backend', 'mysql')
        for key, value in (('host', '192.0.2.10'), ('name', 'popt'), ('user', 'md1abc'), ('password', PW)):
            tab._vars[key].set(value)
        self.assertTrue(tab.save_config())
        self.assertEqual((self.stored['db']['backend'], self.stored['db']['password']), ('mysql', PW))
        tab.destroy_win()


class TestFit(PageFitTest):
    """ B-0400: also with MySQL (all login rows) and the error lines shown """

    def test_fits_with_mysql_and_errors(self):
        from gui.settings.guiDBSettings import DBSettings

        def prepare(page):
            text = next(t for t, v in page._choice['backend'].items() if v == 'mysql')
            page._vars['backend'].set(text)
            for key in ('host', 'name', 'user'):
                page._vars[key].set('')
            for key in ('time', 'keep_daily', 'keep_weekly', 'conn_hist_keep_days', 'peer_params_max'):
                page._vars[key].set('x' * 30)
            page.save_config()
            assert len(page.errors) >= 7
        self.assertFits(DBSettings, prepare=prepare, langs=all_langs())


if __name__ == '__main__':
    unittest.main()
