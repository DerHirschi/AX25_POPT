"""PRIO 86 E7 address book: window (list, search, editor, remove asks, mail to), 'sender into the address book'
from the center's row menu, fit at 1280x720 / 1536x810 in 11 languages, built-in themes, +10 % fonts. The data
side of DEV-UserDB (UserDB/addressbook.py) is replaced by a small in-memory book. Calls MD<n>xxx only.
Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
import test_bbs_settings_bs3 as _bs3
import test_gui_msgcenter_window as _cw

THEMES = _cw.THEMES


class FakeBook:
    """ the functions of UserDB/addressbook the windows use """
    def __init__(self):
        self.book = {'MD2ABC': dict(call='MD2ABC', name='Max', route='MD2BBS.#HH.DEU.EU',
                                    prmail='MD2ABC@MD2BBS.#HH.DEU.EU', note='', fav=True, in_book=True),
                     'MD3XYZ': dict(call='MD3XYZ', name='Eva', route='', prmail='', note='Antenne', fav=False,
                                    in_book=True)}

    def address_book(self, prefix='', fav_only=False, limit=50, udb=None):
        prefix = prefix.strip().upper()
        out = [r for r in self.book.values()
               if (not prefix or r['call'].startswith(prefix) or prefix in r['name'].upper())
               and (r['fav'] or not fav_only)]
        return sorted(out, key=lambda r: (not r['fav'], r['call']))[:limit]

    def save(self, udb=None, call='', name=None, route=None, note=None, fav=None):
        call = call.split('-')[0]
        if not call.startswith('MD'):
            return False
        row = self.book.setdefault(call, dict(call=call, name='', route='', prmail='', note='', fav=False,
                                              in_book=True))
        row.update(name=name, route=route, note=note, fav=bool(fav), prmail=f'{call}@{route}' if route else '')
        return True

    def remove(self, udb=None, call=''):
        return self.book.pop(call, None) is not None

    def add_sender(self, udb=None, from_address=''):
        call, _s, route = from_address.partition('@')
        self.book.setdefault(call, dict(call=call, name='', route=route, prmail=from_address, note='', fav=False,
                                        in_book=True))
        return True

    @staticmethod
    def split_address(address):
        call, _s, route = str(address).upper().partition('@')
        return call, route

    def address_of(self, udb, call):
        route = self.book.get(call, {}).get('route', '')
        return f'{call} @ {route}' if route else call


class _Base(_cw._Base):
    def setUp(self):
        super().setUp()
        self.fake = FakeBook()
        from UserDB import addressbook as ab
        for name in ('address_book', 'save', 'remove', 'add_sender', 'split_address', 'address_of'):
            patch = mock.patch.object(ab, name, getattr(self.fake, name))
            patch.start()
            self.addCleanup(patch.stop)
        self.manager.addressbook_win = None

    def open_book(self, on_mail_to=None):
        from gui.msgcenter.addressbook_win import AddressBookWin
        win = AddressBookWin(self.root_win, on_mail_to=on_mail_to)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win.update()
        return win


class TestBook(_Base):
    def test_list_search_fav(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.open_book()
        self.assertIs(self.manager.addressbook_win, win)
        self.assertEqual(list(win._tree.get_children()), ['MD2ABC', 'MD3XYZ'])      # favourites first
        self.assertEqual(win._tree.item('MD2ABC', 'values')[0], '★')
        win._query.set('eva')
        self.assertEqual(list(win._tree.get_children()), ['MD3XYZ'])
        win._query.set('')
        win._fav_only.set(True)
        win.refresh()
        self.assertEqual(list(win._tree.get_children()), ['MD2ABC'])

    def test_edit_new_and_bad_call(self):
        win = self.open_book()
        win._tree.selection_set('MD3XYZ')
        win.update()
        self.assertEqual(win._vars['note'].get(), 'Antenne')
        win._vars['route'].set('MD5BBS.#BY.DEU.EU')
        win._save()
        self.assertEqual(self.fake.book['MD3XYZ']['route'], 'MD5BBS.#BY.DEU.EU')
        self.assertEqual(win.selected_call(), 'MD3XYZ')
        win._new()
        self.assertEqual(win._vars['call'].get(), '')
        win._vars['call'].set('XX9')
        win._save()
        self.assertEqual(win._state.cget('text'), win._getTabStr('mc_ab_bad_call'))
        win._vars['call'].set('md6new-7')
        win._save()
        self.assertIn('MD6NEW', self.fake.book)

    def test_remove_asks_first(self):
        win = self.open_book()
        win._tree.selection_set('MD3XYZ')
        win.update()
        with mock.patch('gui.msgcenter.addressbook_win.messagebox.askyesno', return_value=False) as ask:
            win._remove()
        ask.assert_called_once()
        self.assertIn('MD3XYZ', self.fake.book)
        with mock.patch('gui.msgcenter.addressbook_win.messagebox.askyesno', return_value=True):
            win._remove()
        self.assertNotIn('MD3XYZ', self.fake.book)

    def test_mail_to(self):
        sent = []
        win = self.open_book(on_mail_to=sent.append)
        self.assertTrue(win._btn['mc_ab_mail_to'].instate(['disabled']))           # nothing selected
        win._tree.selection_set('MD2ABC')
        win.update()
        win._mail_to()
        self.assertEqual(sent, ['MD2ABC@MD2BBS.#HH.DEU.EU'])


class TestCenter(_Base):
    def test_add_sender_and_mail_to(self):
        win = self.open()
        win._add_sender('MD9NEW@MD9BBS')
        self.assertIn('MD9NEW', self.fake.book)
        self.assertIn('MD9NEW', win._status.cget('text'))
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.BBS_newMSG') as compose:
            win.mail_to('MD2ABC@MD2BBS.#HH.DEU.EU')
        msg = compose.call_args[0][1]
        self.assertEqual((msg['flag'], msg['to_call'], msg['to_bbs']), ('E', 'MD2ABC', 'MD2BBS.#HH.DEU.EU'))

    def test_row_menu_only_files_away(self):
        from gui.gui_classes.guiCL_row_menu import _ATTR
        win = self.open()
        menu = getattr(win._list, _ATTR)
        actions = [e for e in menu._entries if e[0] == 'action']
        self.assertEqual([e[1] for e in actions], ['mc_ab_add_sender'])              # N5: no send, no delete

    def test_open_book_once(self):
        win = self.open()
        win.open_address_book()
        book = self.manager.addressbook_win
        self.addCleanup(lambda: book.winfo_exists() and book.destroy_win())
        win.open_address_book()
        self.assertIs(self.manager.addressbook_win, book)


class TestFit(_Base):
    def test_fits_all_languages_themes_wider_fonts(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            with _bs3.wider_fonts(self.root):
                for theme in [t for t in THEMES if t in style.theme_names()]:
                    style.theme_use(theme)
                    for lang in sorted(LANG_IND.values()):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = self.open_book()
                            bad += [dict(r, theme=theme, lang=lang)
                                    for r in guiCL_fit.fit_report(win, sizes=((780, 520),) + guiCL_fit.SIZES)]
                            win.destroy_win()
        finally:
            style.theme_use(theme0)
        self.assertEqual(bad, [], bad[:5])


if __name__ == '__main__':
    unittest.main()
