"""KOORDINATION>GUI-2-160 (R82, user wish): the dialog 'Guestbook entries' (gui/settings/guestbook_window.py).

The dialog talks to the real facade handlers (cli/guestbook_ui_port) on a fake core with a SQLite guestbook - the
link answers at once (as a local core) or holds the answer (busy()).
  * the list: newest first, all pages (600 entries = 3 pages), count / keep / 'off' in the head
  * delete one and several (the question names the count), cancel = nothing deleted, all of the selected call
  * an injection text is shown as text: no control character, no variable filled, nothing run
  * a remote login without the query (viewer / operator): the reason, no question to the core, no delete
  * busy() while a question is out; the buttons are off meanwhile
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
from test_guestbook_ui_port import START, core_with, filled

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
                      mock.patch('gui.guiMain.ui_access.login_offers', return_value=None)):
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
        self.assertEqual([int(v[0]) for v in self.shown(win)], [6, 5, 4, 3, 2, 1])
        self.assertEqual(self.shown(win)[0][1:], ('2026-12-24 12:05', 'MD2SPM', 'Eintrag 6'))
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
        text = self.shown(win)[0][3]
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
        self.assertEqual([int(v[0]) for v in self.shown(win)], [6, 5, 3, 1])
        self.assertEqual(len([c for c in self.sec.audit.call_args_list if c.args[1] == 'entries_deleted']), 1)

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
        self.assertEqual({v[2] for v in self.shown(win)}, {'MD1ABC'})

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
        for btn in (win.btn_delete, win.btn_call, win.btn_refresh):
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


class TestFit(_Tk):
    """ 11 languages x 6 themes (awthemes on the test hosts), fonts 1.0 / +10 %, both sizes; long texts """

    def test_fits(self):
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        db = filled(30, calls=('MD1ABCDEF', 'MD2SPMXYZ'))
        db.gb_add('MD3LONGXY', 'W' * 140, START + timedelta(hours=1), 1000)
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
