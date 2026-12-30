"""
R73 (user): the window of the stored converse user data (gui/converse_win/user_store.py) through the real click way:
the real settings window (tests/test_gui_settings_nav) with the page Services > Converse and its button "User data
...", gui/settings/open_from_page, the real ToplevelManager.open_converse_store_win, the window asking over a real
LocalClient and its collector (fake_core) the real facade (converse.user_store / _set / _del of
converse/converse_ui_port) of a real LocalConverse with its store in a temporary file. The converse window's button
the same way. Local and net, search, pages, save only what changed, delete with a question, the reasons (no
converse, refused, no core) instead of silence; the window fits 1280x720 in 11 languages without a scroll bar but
the list's. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import converse.converse_ui_port  # noqa: F401  (registers converse.*)
from core.ui_port import LocalClient
from gui.converse_win import user_store as us
from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
from gui.guiMain.ui_events_tk import TkUiCollector
from test_ui_port_s2_facade import fake_core
from tests.display_ok import display_ok

try:
    from tests.test_gui_settings_nav import _Window
except ImportError:
    from test_gui_settings_nav import _Window


class _World(_Window):
    ROLE = 'admin'

    def setUp(self):
        super().setUp()
        self.root.deiconify()
        self.addCleanup(self.root.withdraw)
        from cli.LocalConverse import LocalConverse
        from converse import pers_store as ps
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sec = mock.patch('core.security.get_security', return_value=mock.Mock())
        sec.start()
        self.addCleanup(sec.stop)
        self.lc = LocalConverse(None, hostname='md1aaa')
        self.lc.engine.set_pers_path(os.path.join(tmp.name, ps.FILE_NAME))
        self.addCleanup(self.lc.engine.shutdown)
        eng = self.lc.engine
        eng.pers_set('md2abc', '', nick='Ali', pers='at home')
        eng.pers_set('md3def', '', nick='', pers='portable')
        eng.pers_set('md5xyz', 'md2bbb', nick='Xy', pers='far away')
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.get_loConverse = lambda: self.lc
        self.warn = mock.patch('gui.settings.open_from_page.messagebox.showwarning')
        self.warned = self.warn.start()
        self.addCleanup(self.warn.stop)

    def connect(self, main):
        """ the main window as the windows see it: a real client and collector, the real manager """
        main.ui_client = LocalClient(self.core, role=self.ROLE)
        main.ui_collector = TkUiCollector(main, self.core.ui_events)
        self.addCleanup(main.ui_collector.close)
        del main.open_converse_store_win            # as the real main window: on its manager only
        manager = ToplevelManager.__new__(ToplevelManager)
        manager.converse_store_win = None
        manager._gui_root = main
        main.toplevel_manager = manager
        return manager

    def drain(self, until, budget=5.0):
        end = time.time() + budget
        while time.time() < end and not until():
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            for obj in (self.main.ui_collector,):
                obj.drain()
            self.root.update()
            time.sleep(0.01)
        return until()

    def open_by_settings(self):
        win = self.window()
        self.main = win._root_win
        manager = self.connect(self.main)
        win._tabControl.select('converse_settings')
        win.update()
        page = win._tab_list['converse_settings']
        page._store_btn.invoke()
        store = manager.converse_store_win
        self.assertIsNotNone(store)
        self.addCleanup(lambda: store.winfo_exists() and store.destroy())
        self.drain(lambda: bool(store._rows) or bool(store._state.cget('text')))
        return win, store

    def names(self, store):
        return [store._tree.item(i, 'values')[:2] for i in store._tree.get_children()]

    def choose(self, store, name, host=''):
        for iid in store._tree.get_children():
            if tuple(store._tree.item(iid, 'values')[:2]) == (name, host):
                store._tree.selection_set(iid)
                self.root.update()
                return iid
        self.fail(f'{name}@{host} not in the list')


class TestRealClickWay(_World):

    def test_settings_button_opens_the_window_in_front_with_the_local_entries(self):
        win, store = self.open_by_settings()
        self.warned.assert_not_called()
        self.assertEqual(sorted(self.names(store)), [('md2abc', ''), ('md3def', '')])
        self.assertNotIn('host', store._tree.cget('displaycolumns'))
        order = [str(w) for w in self.root.tk.splitlist(self.root.tk.call('wm', 'stackorder', '.'))]
        self.assertGreater(order.index(str(store)), order.index(str(win)))      # above the settings window
        self.assertEqual(store._page_lbl.cget('text'), store._tr('cus_page').format(1, 2, 2))
        store._kind.set('net')
        store._kind_changed()
        self.drain(lambda: self.names(store) == [('md5xyz', 'md2bbb')])
        self.assertEqual(self.names(store), [('md5xyz', 'md2bbb')])
        self.assertIn('host', store._tree.cget('displaycolumns'))

    def test_save_sends_only_what_changed(self):
        _win, store = self.open_by_settings()
        self.choose(store, 'md2abc')
        self.assertEqual((store._nick.get(), store._pers.get()), ('Ali', 'at home'))
        sent = []
        real = us.core_call_result_try
        with mock.patch.object(us, 'core_call_result_try',
                               side_effect=lambda o, n, d, **kw: sent.append((n, kw)) or real(o, n, d, **kw)):
            store._pers.set('on the road')
            store._save.invoke()
            self.drain(lambda: self.lc.engine.pers_store.local('md2abc')[1] == 'on the road'
                       and store._state_key == 'cus_saved')
        self.assertEqual(sent, [('converse.user_store_set', {'name': 'md2abc', 'host': '', 'pers': 'on the road'})])
        self.assertEqual(self.lc.engine.pers_store.local('md2abc'), ('Ali', 'on the road'))     # nick kept
        self.assertEqual(store._state.cget('text'), store._tr('cus_saved').format('md2abc'))
        self.drain(lambda: store._ticket == 0 and (store._chosen_row() or {}).get('pers') == 'on the road')
        self.assertEqual(store._pers.get(), 'on the road')                                   # read again, kept
        store._save.invoke()
        self.assertEqual(store._state_key, 'cus_unchanged')

    def test_delete_asks_first(self):
        _win, store = self.open_by_settings()
        self.choose(store, 'md3def')
        with mock.patch('gui.converse_win.user_store.messagebox.askyesno', return_value=False):
            store._del.invoke()
        self.assertEqual(self.lc.engine.pers_store.local('md3def'), ('', 'portable'))
        with mock.patch('gui.converse_win.user_store.messagebox.askyesno', return_value=True) as ask:
            store._del.invoke()
            self.drain(lambda: self.names(store) == [('md2abc', '')])
        self.assertIn('md3def', ask.call_args.args[1])
        self.assertEqual(self.lc.engine.pers_store.local('md3def'), ('', ''))
        self.assertEqual(self.names(store), [('md2abc', '')])
        self.assertIn('md3def', store._state.cget('text'))

    def test_delete_all_net_asks_and_only_on_net(self):
        _win, store = self.open_by_settings()
        self.assertEqual(store._clear.winfo_manager(), '')                # local: not there
        self.lc.engine.pers_set('md6abc', 'md2ccc', nick='', pers='more')
        store._kind.set('net')
        store._kind_changed()
        self.drain(lambda: len(self.names(store)) == 2)
        self.assertEqual(store._clear.winfo_manager(), 'grid')
        with mock.patch('gui.converse_win.user_store.messagebox.askyesno', return_value=False) as ask:
            store._clear.invoke()
        self.assertIn('2', ask.call_args.args[1])
        self.assertEqual(len(self.names(store)), 2)
        with mock.patch('gui.converse_win.user_store.messagebox.askyesno', return_value=True):
            store._clear.invoke()
            self.drain(lambda: self.names(store) == [] and store._state_key == 'cus_cleared')
        self.assertEqual(self.names(store), [])
        self.assertEqual(store._state.cget('text'), store._tr('cus_cleared').format(2))
        self.assertEqual(self.lc.engine.pers_store.local('md2abc'), ('Ali', 'at home'))     # local entries stay
        self.assertIn('disabled', store._clear.state())                   # nothing left to delete

    def test_search_and_a_bad_search(self):
        _win, store = self.open_by_settings()
        store._match.set('md3')
        store._search_now()
        self.drain(lambda: self.names(store) == [('md3def', '')])
        self.assertEqual(self.names(store), [('md3def', '')])
        store._match.set('md 3!')
        store._search_now()
        self.assertEqual(store._state_key, 'cus_bad_search')
        self.assertEqual(store._ticket, 0)                  # not sent: the facade would refuse it

    def test_pages(self):
        for i in range(150):
            self.lc.engine.pers_set(f'md4a{i:02d}', '', nick='', pers=f'p{i}')
        _win, store = self.open_by_settings()
        self.drain(lambda: len(store._rows) == us.PAGE)
        self.assertEqual(store._page_lbl.cget('text'), store._tr('cus_page').format(1, 100, 152))
        self.assertIn('disabled', store._prev.state())
        store._next.invoke()
        self.drain(lambda: len(store._rows) == 52)
        self.assertEqual(store._page_lbl.cget('text'), store._tr('cus_page').format(101, 152, 152))
        self.assertIn('disabled', store._next.state())

    def test_converse_window_button_the_same_way(self):
        from gui.converse_win.window import ConverseWin
        win = self.window()
        self.main = win._root_win
        manager = self.connect(self.main)
        conv = ConverseWin.__new__(ConverseWin)
        conv._root_win, conv._tr = self.main, (lambda k: k)
        conv._open_user_store()
        self.assertIsNotNone(manager.converse_store_win)
        self.addCleanup(manager.converse_store_win.destroy)
        self.warned.assert_not_called()
        conv._open_user_store()                             # open already: lifted, the same window
        self.assertEqual(len([w for w in self.root.winfo_children() if isinstance(w, us.ConverseUserStoreWin)]), 1)
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               'gui', 'converse_win', 'window.py'), encoding='utf-8') as fh:
            self.assertIn("self._button(row, 'cus_open', self._open_user_store", fh.read())

    def test_no_converse_says_so(self):
        self.core.get_loConverse = lambda: None
        _win, store = self.open_by_settings()
        self.drain(lambda: store._state_key == 'cus_no_conv')
        self.assertEqual(store._state.cget('text'), store._tr('cus_no_conv'))
        self.assertEqual(self.names(store), [])

    def test_a_refused_command_shows_the_core_text(self):
        _win, store = self.open_by_settings()
        self.choose(store, 'md2abc')
        self.lc.engine.pers_store.delete('md2abc')          # gone meanwhile (another sysop)
        with mock.patch('gui.converse_win.user_store.messagebox.askyesno', return_value=True):
            store._del.invoke()
            self.drain(lambda: store._state_key == 'cus_failed')
        self.assertEqual(store._state.cget('text'), store._tr('cus_failed').format('no such entry'))


class TestRefusedRead(_World):
    ROLE = 'operator'

    def test_operator_gets_the_reason_and_it_is_asked_again(self):
        _win, store = self.open_by_settings()
        self.drain(lambda: store._state_key == 'cus_asking')
        self.assertEqual(store._state_key, 'cus_asking')
        self.assertTrue(store._again.pending)               # asked again later (gui/guiMain/ask_again)
        self.assertNotEqual(store._state.cget('text'), store._tr('cus_asking').format('?'))   # the core's reason


class TestNoCore(_World):
    def test_without_client_the_reason(self):
        win = self.window()
        main = win._root_win
        manager = ToplevelManager.__new__(ToplevelManager)
        manager.converse_store_win, manager._gui_root = None, main
        main.toplevel_manager = manager
        del main.ui_client
        store = us.ConverseUserStoreWin(main)
        self.addCleanup(store.destroy)
        self.assertEqual(store._state_key, 'cus_asking')
        self.assertIn(store._tr('cus_no_core'), store._state.cget('text'))


class TestModel(unittest.TestCase):
    def test_changed_sends_none_for_kept_fields(self):
        self.assertEqual(us.changed('Ali', 'x', 'Ali', 'y'), {'pers': 'y'})
        self.assertEqual(us.changed('Ali', 'x', '', 'x'), {'nick': ''})        # '' clears
        self.assertEqual(us.changed(None, None, '', ''), {})

    def test_match_as_the_facade(self):
        for ok in ('', 'md2', 'md2abc@md2bbb', 'a.b_c-d'):
            self.assertTrue(us.match_ok(ok), ok)
        for bad in ('a b', 'x!', 'ä', 'x' * 40):
            self.assertFalse(us.match_ok(bad), bad)

    def test_limits_as_the_facade(self):
        from converse import converse_ui_port as cup
        from converse.commands import NAME_MAX
        self.assertEqual((us.NICK_MAX, us.PERS_MAX), (NAME_MAX, cup.STORE_TEXT_MAX))     # nick: 9 shown
        self.assertLessEqual(us.PAGE, cup.STORE_ROWS_MAX)

    def test_texts_in_all_languages(self):
        from cfg.string_tab_converse import _USER_STORE
        for key, row in _USER_STORE.items():
            self.assertEqual(len(row), 11, key)
            self.assertEqual(len({r.count('{}') for r in row}), 1, key)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFits(_World):
    def test_fits_1280x720_every_language(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        import tkinter.font as tkfont
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        win = self.window()
        main = win._root_win
        self.main = main
        self.connect(main)
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in range(len(LANG_IND)):
                with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', return_value=lang):
                    store = us.ConverseUserStoreWin(main, kind='net')
                    store.geometry('1280x720+0+0')
                    self.drain(lambda: bool(store._rows))
                    bad += [(lang, r) for r in guiCL_fit.fit_report(store)]
                    store.geometry(f'{us.SIZE[0]}x{us.SIZE[1]}+0+0')
                    self.root.update()
                    bad += [(lang, 'own size', r) for r in guiCL_fit.fit_report(store)]
                    store.destroy_win()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])


if __name__ == '__main__':
    unittest.main()
