"""KOORDINATION>GUI-2-160 / GUI-2-164 (R82, user wish): the dialog 'Guestbook entries' (gui/settings/guestbook_window.py).

The dialog talks to the real facade handlers (cli/guestbook_ui_port) on a fake core with a SQLite guestbook - the
link answers at once (as a local core) or holds the answer (busy()).
  * the list: newest first, all pages (600 entries = 3 pages), count / keep / 'off' in the head
  * delete one and several (the question names the count), cancel = nothing deleted, all of the selected call
  * an injection text is shown as text: no control character, no variable filled, nothing run
  * a remote login without the query (viewer / operator): the reason, no question to the core, no delete
  * busy() while a question is out; the buttons are off meanwhile
  * GUI-2-164 (DB-52's mixin on SQLite): kept first with the mark, 'x of 50' in the head, keep / no longer keep,
    at 50 a clear message and no question; a new entry under an own call (at most 140 characters, keep at once),
    one audit line each; no own call: no adding
  * Settings > General > Guestbook has the button 'Entries ...' that opens the dialog
  * fit: 11 languages x 6 themes, fonts 1.0 / +10 %, 1280x720 and 1536x810 - nothing cut, no form scroll; the
    tightest rest to 1280x720 in px goes to the log (FIT-REST)
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import tkinter.font as tkfont
import unittest
from datetime import timedelta
from tkinter import ttk
from unittest import mock

from tests.display_ok import display_ok
from test_guestbook_ui_port import OWN, START, core_with, filled, has_pins, pin_db

def mapped(win, seconds=3.0):
    """ wait (at most seconds) until the window manager shows the window """
    import time
    end = time.monotonic() + seconds
    while not win.winfo_ismapped() and time.monotonic() < end:
        win.update()
        time.sleep(0.02)
    return bool(win.winfo_ismapped())


INJECT = 'a\x1b[31mb\r\nc $ver {call} %s <script>x</script> ‮evil'


class Link:
    """ the facade handlers in this process; hold=True keeps the answers until release() """

    def __init__(self, core, hold=False):
        from cli import guestbook_ui_port as port
        self.port, self.core, self.hold = port, core, hold
        self.held, self.asked, self.calls = [], [], []

    def _answer(self, fnc, done, args):
        try:
            res = (True, '', fnc(self.core, **args))
        except Exception as ex:         # noqa: BLE001  as job_done.error
            res = (False, str(ex), None)
        if self.hold:
            self.held.append((done, res))
        else:
            done(*res)
        return 7

    def entries(self, done, offset, limit):
        args = {'offset': offset, 'limit': limit}
        self.asked.append(('guestbook.entries', args))
        return self._answer(self.port._entries, done, args)

    def delete(self, done, ids):
        args = {'ids': list(ids)}
        self.calls.append(('guestbook.delete', args))
        return self._answer(self.port._delete, done, args)

    def pin(self, done, ids, on):
        args = {'ids': list(ids), 'on': bool(on)}
        self.calls.append(('guestbook.pin', args))
        return self._answer(self.port._pin, done, args)

    def add(self, done, call, text, pinned):
        args = {'call': call, 'text': text, 'pinned': bool(pinned)}
        self.calls.append(('guestbook.add', args))
        return self._answer(self.port._add, done, args)

    def release(self):
        held, self.held = self.held, []
        for done, res in held:
            done(*res)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Tk(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.sec = mock.Mock()
        for patch in (mock.patch('core.security.get_security', return_value=self.sec),
                      mock.patch('cli.cli_commands.cli_cmd_guestbook.guestbook_cfg',
                                 return_value={'on': False, 'keep': 1000, 'flood_interval_min': 0,
                                               'flood_per_day': 0}),
                      mock.patch('gui.guiMain.ui_access.login_offers', return_value=None),
                      mock.patch('cli.guestbook_admin.own_calls', return_value=list(OWN))):
            patch.start()
            self.addCleanup(patch.stop)

    def window(self, db=None, hold=False, tr=lambda k: k):
        from gui.settings.guestbook_window import GuestbookWindow
        self.db = db or filled(6)
        self.link = Link(core_with(self.db), hold=hold)
        owner = tk.Toplevel(self.root)          # as the settings window: shown (a transient of a hidden one hides)
        owner.geometry('200x100+0+0')
        self.addCleanup(lambda: owner.winfo_exists() and owner.destroy())
        win = GuestbookWindow(owner, tr=tr, link=self.link)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        return win

    @staticmethod
    def shown(win):
        return [win.tree.item(i, 'values') for i in win.tree.get_children()]


class TestList(_Tk):
    def test_newest_first_head_says_off(self):
        win = self.window()
        self.assertEqual([int(v[1]) for v in self.shown(win)], [6, 5, 4, 3, 2, 1])
        self.assertEqual(self.shown(win)[0], ('', '6', '2026-12-24 12:05', 'MD2SPM', 'Eintrag 6'))
        self.assertIn('gbw_count', win._head.cget('text'))
        self.assertIn('gbw_off', win._head.cget('text'))

    def test_all_pages(self):
        win = self.window(filled(600))
        self.assertEqual(len(self.shown(win)), 600)
        self.assertEqual([a[1]['offset'] for a in self.link.asked], [0, 250, 500])

    def test_injection_is_only_text(self):
        db = filled(1)
        db.gb_add('MD3XSS', INJECT, START + timedelta(hours=1), 1000)
        win = self.window(db)
        text = self.shown(win)[0][4]
        self.assertEqual(text, 'a [31mb c $ver {call} %s <script>x</script> evil')
        self.assertFalse(any(ord(ch) < 32 or 0x202a <= ord(ch) <= 0x202e for ch in text))


class TestDelete(_Tk):
    def ask(self, answer):
        patch = mock.patch('gui.settings.guestbook_window.messagebox.askyesno', return_value=answer)
        self.addCleanup(patch.stop)
        return patch.start()

    def test_several_with_the_count_in_the_question(self):
        win = self.window()
        ask = self.ask(True)
        win.tree.selection_set(('2', '4'))
        win.update()
        win.delete_selected()
        win.update()
        self.assertEqual(ask.call_args.args[1], 'gbw_ask_delete')        # tr is the key: the text with format below
        self.assertEqual(sorted(self.link.calls[-1][1]['ids']), [2, 4])
        self.assertEqual([int(v[1]) for v in self.shown(win)], [6, 5, 3, 1])
        self.assertEqual(len([c for c in self.sec.audit.call_args_list if c.args[1] == 'gb_delete']), 1)

    def test_one(self):
        win = self.window()
        self.ask(True)
        win.tree.selection_set(('5',))
        win.delete_selected()
        win.update()
        self.assertEqual(self.db.gb_total(), 5)
        self.assertIn('gbw_deleted', win._msg.cget('text'))

    def test_cancel_deletes_nothing(self):
        win = self.window()
        self.ask(False)
        win.tree.selection_set(('2', '3'))
        win.delete_selected()
        win.delete_call()
        win.update()
        self.assertEqual(self.link.calls, [])
        self.assertEqual(self.db.gb_total(), 6)

    def test_all_of_the_selected_call(self):
        win = self.window()
        self.ask(True)
        win.tree.selection_set(('4',))                                  # MD2SPM: 6, 4, 2
        win.delete_call()
        win.update()
        self.assertEqual(self.link.calls[-1][1]['ids'], [6, 4, 2])
        self.assertEqual({v[3] for v in self.shown(win)}, {'MD1ABC'})

    def test_question_text_names_count_and_call(self):
        from fnc.str_fnc import get_strTab
        win = self.window(tr=lambda k: get_strTab(k, 1))
        ask = self.ask(False)
        win.tree.selection_set(('4',))
        win.delete_call()
        self.assertEqual(ask.call_args.args[1], 'Really delete all 3 entries of MD2SPM?')


class TestRemoteAndBusy(_Tk):
    def test_remote_without_the_query_no_question_no_delete(self):
        with mock.patch('gui.guiMain.ui_access.login_offers', return_value=False):
            win = self.window()
        self.assertEqual(self.link.asked, [])
        self.assertEqual(self.shown(win), [])
        self.assertIn('win_need_admin', win._msg.cget('text'))
        for btn in (win.btn_delete, win.btn_call, win.btn_refresh, win.btn_pin, win.btn_unpin, win.btn_add):
            self.assertTrue(btn.instate(['disabled']))
        win.delete_selected()
        win.refresh()
        self.assertEqual((self.link.asked, self.link.calls), ([], []))

    def test_busy_while_out(self):
        win = self.window(hold=True)
        self.assertTrue(win.busy())
        self.assertTrue(win.btn_refresh.instate(['disabled']))
        self.link.release()
        win.update()
        self.assertFalse(win.busy())
        self.assertTrue(win.btn_refresh.instate(['!disabled']))
        self.assertEqual(len(self.shown(win)), 6)

    def test_refused_job_shows_the_error(self):
        from fnc.str_fnc import get_strTab
        win = self.window(tr=lambda k: get_strTab(k, 1))
        win._failed('role too low')
        self.assertIn('role too low', win._msg.cget('text'))


@unittest.skipUnless(has_pins(), 'needs gb_pin of DEV-DB (DB-52)')
class TestKeep(_Tk):
    def test_kept_first_with_mark_and_count(self):
        db = pin_db()
        db.gb_pin(2, True)
        win = self.window(db, tr=lambda k: __import__('fnc.str_fnc', fromlist=['x']).get_strTab(k, 1))
        self.assertEqual([(v[0], int(v[1])) for v in self.shown(win)][:3], [('●', 2), ('', 6), ('', 5)])
        self.assertIn('1 of 50 kept for good', win._head.cget('text'))

    def test_keep_and_no_longer(self):
        win = self.window(pin_db())
        win.tree.selection_set(('3', '5'))
        win.update()
        self.assertTrue(win.btn_pin.instate(['!disabled']))
        self.assertTrue(win.btn_unpin.instate(['disabled']))
        win.pin_selected(True)
        win.update()
        self.assertEqual(self.link.calls[-1], ('guestbook.pin', {'ids': [5, 3], 'on': True}))
        self.assertEqual([int(v[1]) for v in self.shown(win) if v[0]], [5, 3])
        self.assertIn('gbw_pinned_done', win._msg.cget('text'))
        win.tree.selection_set(('5',))
        win.update()
        self.assertTrue(win.btn_pin.instate(['disabled']))
        win.pin_selected(False)
        win.update()
        self.assertEqual([int(v[1]) for v in self.shown(win) if v[0]], [3])
        actions = [c.args[1] for c in self.sec.audit.call_args_list]
        self.assertEqual((actions.count('gb_pin'), actions.count('gb_unpin')), (1, 1))

    def test_fifty_says_so_and_asks_nothing(self):
        from fnc.str_fnc import get_strTab
        db = pin_db(52)
        for nr in range(1, 51):
            db.gb_pin(nr, True)
        win = self.window(db, tr=lambda k: get_strTab(k, 1))
        self.assertIn('50 of 50', win._head.cget('text'))
        win.tree.selection_set(('52',))
        win.pin_selected(True)
        self.assertEqual([c for c in self.link.calls if c[0] == 'guestbook.pin'], [])
        self.assertIn('50 entries are kept for good already', win._msg.cget('text'))

    def test_delete_question_names_the_kept_ones(self):
        db = pin_db()
        db.gb_pin(4, True)
        win = self.window(db)
        with mock.patch('gui.settings.guestbook_window.messagebox.askyesno', return_value=False) as ask:
            win.tree.selection_set(('4', '5'))
            win.delete_selected()
        self.assertIn('gbw_ask_kept', ask.call_args.args[1])


@unittest.skipUnless(has_pins(), 'needs gb_pin of DEV-DB (DB-52)')
class TestAdd(_Tk):
    def test_own_call_text_max_and_keep(self):
        win = self.window(pin_db())
        self.assertEqual(list(win.call_box.cget('values')), OWN)
        self.assertEqual(win._call_var.get(), 'MD1SYS')
        self.assertTrue(win.btn_add.instate(['disabled']))              # no text yet
        win._text_var.set('x' * 150)
        self.assertEqual(len(win._text_var.get()), 140)
        self.assertEqual(win._count.cget('text'), '140/140')
        win._text_var.set('Gruss an alle')
        win._call_var.set('MD2SYS')
        win._keep_var.set(True)
        win.update()
        self.assertTrue(win.btn_add.instate(['!disabled']))
        win.add_entry()
        win.update()
        self.assertEqual(self.link.calls[-1], ('guestbook.add', {'call': 'MD2SYS', 'text': 'Gruss an alle',
                                                                 'pinned': True}))
        self.assertEqual(self.shown(win)[0][::3], ('●', 'MD2SYS'))
        self.assertEqual((win._text_var.get(), win._keep_var.get()), ('', False))
        self.assertIn('gbw_added', win._msg.cget('text'))
        line = [c for c in self.sec.audit.call_args_list if c.args[1] == 'gb_add']
        self.assertEqual((len(line), line[0].kwargs['calls']), (1, 'MD2SYS'))
        self.assertNotIn('Gruss', repr(self.sec.audit.call_args_list))

    def test_no_own_call_no_adding(self):
        with mock.patch('cli.guestbook_admin.own_calls', return_value=[]):
            win = self.window(pin_db())
        win._text_var.set('Hallo')
        win.update()
        self.assertTrue(win.btn_add.instate(['disabled']))
        self.assertIn('gbw_no_calls', win._msg.cget('text'))
        win.add_entry()
        self.assertEqual([c for c in self.link.calls if c[0] == 'guestbook.add'], [])

    def test_refusal_of_the_core_is_shown(self):
        win = self.window(pin_db())
        win._text_var.set('Hallo')
        win._call_var.set('MD2SPM')                                    # not an own call (the core checks)
        win.add_entry()
        win.update()
        self.assertIn('gbw_bad_call', win._msg.cget('text'))
        self.assertEqual(self.db.gb_total(), 6)

    def test_busy_while_adding(self):
        win = self.window(pin_db(), hold=True)
        self.link.release()
        win.update()
        win._text_var.set('Hallo')
        win.add_entry()
        self.assertTrue(win.busy())
        self.assertTrue(win.btn_add.instate(['disabled']))
        self.link.release()
        win.update()
        self.link.release()
        win.update()
        self.assertFalse(win.busy())
        self.assertEqual(self.db.gb_total(), 7)


class TestSettingsButton(_Tk):
    def test_general_page_opens_the_dialog(self):
        import inspect
        from gui.settings.guiGeneralSettings import GeneralSettings
        self.assertIn("'gbw_open'", inspect.getsource(GeneralSettings._build_guestbook))
        page = mock.Mock(winfo_toplevel=lambda: 'settings window')
        with mock.patch('gui.settings.guestbook_window.open_guestbook', return_value='dlg') as op:
            self.assertEqual(GeneralSettings._open_guestbook(page), 'dlg')
        op.assert_called_once_with('settings window')


class TestFit(_Tk):
    """ 11 languages x 6 themes (awthemes on the test hosts), fonts 1.0 / +10 %, both sizes; long texts """

    def test_fits(self):
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        db = pin_db(30, calls=('MD1ABCDEF', 'MD2SPMXYZ')) if has_pins() else filled(30, calls=('MD1ABCDEF', 'MD2SPMXYZ'))
        db.gb_add('MD3LONGXY', 'W' * 140, START + timedelta(hours=1), 1000)
        if has_pins():
            db.gb_pin(3, True)
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        from fit_rest import Tracker
        track = Tracker('Guestbook entries (rest to 1280x720)')
        bad, seen, want = [], 0, 0
        try:
            for factor in (1.0, 1.1):
                for font, size in sizes.items():
                    tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for theme in __import__('fit_themes').ready(style):
                    want += len(LANG_IND)
                    style.theme_use(theme)
                    for lang in range(len(LANG_IND)):
                        win = self.window(db, tr=lambda k, n=lang: get_strTab(k, n))
                        mapped(win)
                        bad += [(factor, theme, lang, guiCL_fit.fit_line('guestbook', r))
                                for r in guiCL_fit.fit_report(win)]
                        bad += [(factor, theme, lang, 'scroll', r['where']) for r in guiCL_fit.scroll_report(win)
                                if r['scrolls']]
                        win.update_idletasks()
                        track.rows.append((1280 - win.winfo_reqwidth(), 720 - win.winfo_reqheight(),
                                           f'{theme} lang {lang} x{factor}'))
                        win.master.destroy()
                        seen += 1
        finally:
            style.theme_use(theme0)
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        track.report()
        self.assertEqual([], bad)
        self.assertEqual(seen, want)
        self.assertGreaterEqual(seen, 2 * len(LANG_IND))           # at least one theme, both font sizes


if __name__ == '__main__':
    unittest.main()
