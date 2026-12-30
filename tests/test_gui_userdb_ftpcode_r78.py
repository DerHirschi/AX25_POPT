"""
R78 A1 (KOORDINATION>USERDB-93): the FTP one-time code row of the User DB rights tab (gui/UserDB/guiUserDB_ftpcode)
- state, make (secret shown once), delete, local only. Invented calls only (MD<n>xxx).
"""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin  # noqa: F401 - data dir of the test run
from tests.display_ok import display_ok

SECRET = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'       # RFC-style example text, no real secret


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class FtpCodeRowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.UserDB import guiUserDB_ftpcode as fc
        from gui.guiMain import ui_access
        self.fc, self.ua = fc, ui_access
        self.asked, self.sent = [], []
        self.patch(ui_access, 'remote', lambda _o: self.is_remote)
        self.is_remote = False
        self.patch(ui_access, 'core_query_async', self.query)
        self.patch(ui_access, 'core_call_result', self.call_result)
        self.patch(ui_access, 'core_call_then', self.call_then)
        self.patch(fc.messagebox, 'askyesno', lambda *a, **k: True)
        self.errors = []
        self.patch(fc.messagebox, 'showerror', lambda *a, **k: self.errors.append(a))

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def query(self, _owner, name, done, **args):
        self.asked.append((name, args, done))
        return len(self.asked)

    def call_result(self, _owner, name, done, **args):
        self.sent.append((name, args))
        done(True, '', {'call': args['call'], 'secret': SECRET})
        return 1

    def call_then(self, _owner, name, done, **args):
        self.sent.append((name, args))
        done(True, '')
        return 1

    def row(self):
        row = self.fc.FtpCodeRow(self.root, self.root)
        row.frame.pack()
        return row

    def test_state_of_the_base_call(self):
        row = self.row()
        row.load('MD2xxx-7')
        name, args, done = self.asked[-1]
        self.assertEqual((name, args), ('userdb.ftp_code_state', {'call': 'MD2XXX'}))
        done(True, '', {'call': 'MD2XXX', 'set': True, 'ready': True})
        self.assertEqual(row.state_var.get(), row._get('ftp_code_set'))
        row.load('MD2xxx')
        self.asked[-1][2](True, '', {'call': 'MD2XXX', 'set': False, 'ready': True})
        self.assertEqual(row.state_var.get(), row._get('ftp_code_unset'))

    def test_no_answer_or_not_ready_is_unknown(self):
        row = self.row()
        for answer in ((False, 'timeout', None), (True, '', {'set': True, 'ready': False})):
            row.load('MD2xxx')
            self.asked[-1][2](*answer)
            self.assertEqual(row.state_var.get(), row._get('ftp_code_unknown'))

    def test_an_older_answer_is_dropped(self):
        row = self.row()
        row.load('MD2xxx')
        old = self.asked[-1][2]
        row.load('MD3xxx')
        old(True, '', {'set': True, 'ready': True})
        self.assertEqual(row.state_var.get(), '…')

    def test_make_shows_the_secret_once(self):
        row = self.row()
        row.load('MD2xxx-1')
        row.make()
        self.assertIn(('userdb.ftp_code_make', {'call': 'MD2XXX'}), self.sent)
        self.assertIsNotNone(row.dialog)
        texts = [w.get('1.0', 'end-1c') for w in row.dialog.winfo_children() if isinstance(w, tk.Text)]
        self.assertEqual(texts[0], SECRET)
        self.assertTrue(texts[1].startswith('otpauth://totp/PoPT:MD2XXX?secret=' + SECRET))
        self.assertNotIn(SECRET, row.state_var.get())
        self.assertNotIn(SECRET, repr(vars(row)))      # nothing kept in the row
        row._close_dialog()
        self.assertIsNone(row.dialog)
        self.assertEqual(self.asked[-1][0], 'userdb.ftp_code_state', 'state asked again after making')

    def test_another_entry_closes_the_secret(self):
        row = self.row()
        row.load('MD2xxx')
        row.make()
        win = row.dialog
        row.load('MD3xxx')
        self.assertIsNone(row.dialog)
        self.assertFalse(win.winfo_exists())

    def test_secret_window_closes_itself(self):
        row = self.row()
        row.load('MD2xxx')
        with mock.patch.object(self.fc, 'SHOW_S', 0.05):
            row.make()
            first = row.dialog
            text = [w for w in first.winfo_children() if isinstance(w, ttk.Label)][0].cget('text')
        self.assertNotIn('{}', text)
        import time
        end = time.monotonic() + 3
        while row.dialog is not None and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(row.dialog)
        self.assertFalse(first.winfo_exists())

    def test_old_timer_leaves_a_new_window(self):
        row = self.row()
        row.load('MD2xxx')
        row.make()
        first = row.dialog
        row.make()
        row._close_if(first)
        self.assertIsNotNone(row.dialog)

    def test_make_refused_shows_error_no_window(self):
        row = self.row()
        row.load('MD2xxx')

        def refused(_o, name, done, **args):
            done(False, 'ftp_code_failed', None)
            return 1
        with mock.patch.object(self.ua, 'core_call_result', refused):
            row.make()
        self.assertIsNone(row.dialog)
        self.assertEqual(len(self.errors), 1)

    def test_not_confirmed_nothing_sent(self):
        row = self.row()
        row.load('MD2xxx')
        with mock.patch.object(self.fc.messagebox, 'askyesno', lambda *a, **k: False):
            row.make()
            row.delete()
        self.assertEqual(self.sent, [])

    def test_delete(self):
        row = self.row()
        row.load('MD2xxx-3')
        row.delete()
        self.assertEqual(self.sent, [('userdb.ftp_code_delete', {'call': 'MD2XXX'})])

    def test_remote_gui_same_row_make_with_reveal(self):
        """ KOORDINATION>USERDB-121: the remote row has the buttons; make goes with reveal, delete as locally """
        self.is_remote = True
        revealed = []

        def reveal(_owner, name, done, **args):
            revealed.append((name, args))
            done(True, '', {'call': args['call'], 'secret': SECRET})
            return 1
        self.patch(self.ua, 'core_call_reveal', reveal)
        row = self.row()
        self.assertIsNotNone(row.make_btn)
        row.load('MD2xxx')
        self.assertEqual(self.asked[-1][0], 'userdb.ftp_code_state', 'the state is asked remotely too')
        row.make()
        self.assertEqual(revealed, [('userdb.ftp_code_make', {'call': 'MD2XXX'})])
        self.assertEqual(self.sent, [], 'never without reveal from the net')
        self.assertIsNotNone(row.dialog, 'shown once')
        row._close_dialog()
        row.delete()
        self.assertEqual(self.sent, [('userdb.ftp_code_delete', {'call': 'MD2XXX'})])

    def test_remote_make_refused_shows_the_gates_text_and_step_up_retries(self):
        self.is_remote = True
        calls = []
        answers = ['CommandRefused: userdb.ftp_code_make: secrets are shown only over TLS', 'StepUpRequired: x']

        def reveal(_owner, name, done, **args):
            calls.append(name)
            done(False, answers.pop(0) if answers else 'x', None)
            return 1
        self.patch(self.ua, 'core_call_reveal', reveal)
        retried = []
        self.patch(self.ua, 'ask_step_up', lambda owner, retry, cancel: retried.append(retry) or True)
        row = self.row()
        row.load('MD2xxx')
        row.make()
        self.assertIn('TLS', repr(self.errors[-1]), "the gate's text is shown")
        self.assertIsNone(row.dialog)
        row.make()
        self.assertEqual(len(retried), 1, 'step-up: the dialog')
        self.assertTrue(row._busy, 'waits for the step-up: no second make meanwhile')
        retried[0]()
        self.assertEqual(len(calls), 3, 'after the step-up the same request again')
        self.assertFalse(row._busy)


    def test_remote_step_up_cancelled_no_retry_row_free(self):
        """ SECURITY>USERDB-61 KANN: the step-up dialog closed without a password - no retry, the row is free """
        self.is_remote = True
        calls = []

        def reveal(_owner, name, done, **args):
            calls.append(name)
            done(False, 'StepUpRequired: x', None)
            return 1
        self.patch(self.ua, 'core_call_reveal', reveal)
        self.patch(self.ua, 'ask_step_up', lambda owner, retry, cancel: cancel() or True)
        row = self.row()
        row.load('MD2xxx')
        row.make()
        self.assertEqual(calls, ['userdb.ftp_code_make'], 'not sent again')
        self.assertFalse(row._busy)
        self.assertIsNone(row.dialog)


class OtpauthLine(unittest.TestCase):
    def test_same_as_ftp_auth(self):
        from ax25.ax25_ft.ftp import ftp_auth
        from gui.UserDB.guiUserDB_ftpcode import otpauth_text
        raw = bytes(range(20))
        self.assertEqual(otpauth_text('MD2XXX', ftp_auth.secret_text(raw)), ftp_auth.otpauth_line(raw, 'MD2XXX'))


class HelpTopic(unittest.TestCase):
    def test_de_en(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'help')
        for lang in ('de', 'en'):
            with open(os.path.join(root, lang, 'topics', 'ftp_code.txt'), encoding='utf-8') as fh:
                text = fh.read()
            self.assertIn('UserDB.json', text)
            self.assertTrue(all(len(line) <= 79 for line in text.splitlines()))


if __name__ == '__main__':
    unittest.main()


class OtpConstantsTest(unittest.TestCase):
    """ USERDB-104: the GUI keeps its own copy of the TOTP parameters (no runtime core import) """

    def test_same_as_ftp_auth(self):
        from ax25.ax25_ft.ftp import ftp_auth
        import gui.UserDB.guiUserDB_ftpcode as fc
        self.assertEqual((fc.OTP_DIGITS, fc.OTP_STEP_S), (ftp_auth.DIGITS, ftp_auth.STEP_S))


class ButtonTextTest(unittest.TestCase):
    """ KOORDINATION>USERDB-107: the FTP code buttons must not carry the window's own button texts """

    def test_not_the_window_buttons(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            own = {get_strTab(k, lang) for k in ('ftp_code_make', 'ftp_code_delete')}
            window = {get_strTab(k, lang) for k in ('OK', 'save', 'cancel', 'new', 'delete')}
            self.assertFalse(own & window, lang)
