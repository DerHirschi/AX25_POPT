"""Fern-GUI S4 secret_read, GUI side part A1 / A4 (fern_gui.md 4.5, 5.1, 5.2; GUI>WEB-10): ui_access asks with reveal
only over the network (locally the plain query as before), never through a cache, never logs a value; the step-up
dialog sends the password at once, clears it, keeps it nowhere and asks again once accepted. Against a fake of DEV-Web's
client in the agreed form (query_async / call_async with reveal, step_up_async). Values invented. Tk part needs a
display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import os
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.guiMain import ui_access

SECRET = 'Zx9-test-only-q7'
PASSWORD = 'pw-test-only-4711'


from core.ui_port.client import UiClient
from tests.display_ok import display_ok


class FakeClient(UiClient):
    """ DEV-Web's network client as agreed (GUI>WEB-10) """

    def __init__(self, origin='net', reveal_ok=True):
        self.origin = origin
        self.asked, self.calls, self.step_ups = [], [], []
        self._reveal_ok = reveal_ok
        self.tickets = 0

    def query_async(self, name, args=None, done=None, owner=None, **kw):
        if 'reveal' in kw and not self._reveal_ok:
            raise TypeError("query_async() got an unexpected keyword argument 'reveal'")
        self.tickets += 1
        self.asked.append((name, dict(args or {}), kw.get('reveal', False), done))
        return self.tickets

    def call_async(self, name, args=None, done=None, owner=None, **kw):
        self.tickets += 1
        self.calls.append((name, dict(args or {}), kw.get('reveal', False), done))
        return self.tickets

    def step_up_async(self, password, done):
        self.tickets += 1
        self.step_ups.append((password, done))
        return self.tickets


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class _Base(unittest.TestCase):
    def setUp(self):
        self.logs = _Logs()
        for name in ('', 'PoPT'):
            logging.getLogger(name).addHandler(self.logs)
            self.addCleanup(logging.getLogger(name).removeHandler, self.logs)

    def owner(self, client):
        return SimpleNamespace(ui_client=client)

    def no_secret_logged(self):
        self.assertFalse([line for line in self.logs.lines if SECRET in line or PASSWORD in line])


class TestReveal(_Base):
    def test_remote_asks_with_reveal_no_cache(self):
        client = FakeClient()
        owner = self.owner(client)
        got = []
        self.assertTrue(ui_access.remote(owner))
        ticket = ui_access.core_query_reveal(owner, 'userdb.access', lambda *a: got.append(a), call='MD2ABC')
        self.assertEqual(ticket, 1)
        name, args, reveal, done = client.asked[0]
        self.assertEqual((name, args, reveal), ('userdb.access', {'call': 'MD2ABC'}, True))
        done(True, '', {'auth_password': SECRET})
        self.assertEqual(got, [(True, '', {'auth_password': SECRET})])
        self.assertNotIn('_gui_snapshots', vars(client))                # not in the snapshot cache
        self.no_secret_logged()

    def test_command_with_reveal(self):
        client = FakeClient()
        ui_access.core_call_reveal(self.owner(client), 'udbsync.key_new', None, peer='MD3ABC')
        self.assertEqual(client.calls[0][:3], ('udbsync.key_new', {'peer': 'MD3ABC'}, True))

    def test_local_asks_plainly(self):
        client = FakeClient(origin='local')
        owner = self.owner(client)
        self.assertFalse(ui_access.remote(owner))
        ui_access.core_query_reveal(owner, 'cfg.get', lambda *a: None, area='mh_limits')
        self.assertEqual(client.asked[0][:3], ('cfg.get', {'area': 'mh_limits'}, False))

    def test_client_without_reveal_sends_nothing(self):
        client = FakeClient(reveal_ok=False)
        self.assertEqual(ui_access.core_query_reveal(self.owner(client), 'cfg.get', lambda *a: None, area='x'), 0)
        self.assertTrue(any('cannot reveal' in line for line in self.logs.lines))

    def test_no_client(self):
        owner = SimpleNamespace()
        self.assertFalse(ui_access.remote(owner))
        self.assertEqual(ui_access.core_query_reveal(owner, 'cfg.get', lambda *a: None), 0)
        self.assertEqual(ui_access.core_step_up(owner, PASSWORD, lambda *a: None), 0)

    def test_step_up_password_never_logged(self):
        client = FakeClient()

        def boom(password, done):
            raise OSError(f'connection reset while sending {password}')
        client.step_up_async = boom
        self.assertEqual(ui_access.core_step_up(self.owner(client), PASSWORD, lambda *a: None), 0)
        self.assertTrue(self.logs.lines)
        self.no_secret_logged()

    def test_step_up_only_remote(self):
        client = FakeClient(origin='local')
        self.assertEqual(ui_access.core_step_up(self.owner(client), PASSWORD, lambda *a: None), 0)
        self.assertEqual(client.step_ups, [])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStepUpDialog(_Base):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.client = FakeClient()
        self.again = []

    def dialog(self, tr=lambda k: k):
        from gui.gui_classes.step_up_dialog import StepUpDialog
        dlg = StepUpDialog(self.root, self.owner(self.client), lambda: self.again.append(1), tr)
        self.root.update()
        return dlg

    def test_accepted_closes_and_asks_again(self):
        dlg = self.dialog()
        dlg._pw.insert(0, PASSWORD)
        dlg.send()
        self.assertEqual(dlg._pw.get(), '')                         # out of the entry at once
        self.assertEqual([p for p, _d in self.client.step_ups], [PASSWORD])
        dlg.send()                                                    # one on its way: nothing more
        self.assertEqual(len(self.client.step_ups), 1)
        self.client.step_ups[0][1](True, '', 600)
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(self.again, [1])
        self.assertNotIn(PASSWORD, repr(vars(dlg)))
        self.no_secret_logged()

    def test_refused_stays_and_says_so(self):
        dlg = self.dialog()
        dlg._pw.insert(0, PASSWORD)
        dlg.send()
        self.client.step_ups[0][1](False, 'Refused: step-up failed', None)
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(dlg._state.cget('text'), 'secret_step_up_failed')
        self.assertEqual(self.again, [])
        dlg._pw.insert(0, PASSWORD)
        dlg.send()                                                    # may try again
        self.assertEqual(len(self.client.step_ups), 2)

    def test_at_most_max_tries(self):
        from gui.gui_classes.step_up_dialog import MAX_TRIES
        dlg = self.dialog()
        for _i in range(MAX_TRIES):
            dlg._pw.insert(0, PASSWORD)
            dlg.send()
            self.client.step_ups[-1][1](False, 'Refused: step-up failed', None)
        self.assertTrue(dlg._send.instate(['disabled']))
        dlg._pw.state(['!disabled'])
        dlg._pw.insert(0, PASSWORD)
        dlg.send()                                                    # no further try reaches the core
        self.assertEqual(len(self.client.step_ups), MAX_TRIES)

    def test_no_answer_is_no_try(self):
        dlg = self.dialog()
        for _i in range(3):
            dlg._pw.insert(0, PASSWORD)
            dlg.send()
            self.client.step_ups[-1][1](False, 'no connection to the core', None)
        self.assertEqual(dlg._state.cget('text'), 'secret_failed')
        self.assertTrue(dlg._send.instate(['!disabled']))

    def test_empty_password_not_sent(self):
        dlg = self.dialog()
        dlg.send()
        self.assertEqual(self.client.step_ups, [])

    def test_answer_after_close(self):
        dlg = self.dialog()
        dlg._pw.insert(0, PASSWORD)
        dlg.send()
        dlg.destroy()
        self.client.step_ups[0][1](True, '', 600)                   # no TclError
        self.assertEqual(self.again, [])

    def test_fits_every_language(self):
        """ no scroll, nothing cut: 11 languages, built-in themes, fonts +10 % """
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        import test_bbs_settings_bs3 as _bs3
        bad = []
        with _bs3.wider_fonts(self.root):
            for lang in sorted(LANG_IND.values()):
                dlg = self.dialog(tr=lambda k, lang=lang: get_strTab(k, lang))
                guiCL_fit.settle(dlg)                                # its own size: not resizable
                bad += [dict(r, lang=lang) for r in guiCL_fit.overflow(dlg)]
                dlg.destroy()
        self.assertEqual(bad, [], bad[:5])

    def test_reveal_refused_routes(self):
        from unittest import mock
        from gui.gui_classes import step_up_dialog as sd
        retry = mock.Mock()
        dlg = sd.reveal_refused(self.root, self.owner(self.client), 'step_up', retry, lambda k: k)
        self.assertIsInstance(dlg, sd.StepUpDialog)
        dlg.destroy()
        with mock.patch.object(sd.messagebox, 'showwarning') as warn:
            self.assertIsNone(sd.reveal_refused(self.root, None, 'refused', retry, lambda k: k))
            sd.reveal_refused(self.root, None, 'failed', retry, lambda k: k)
        self.assertEqual([c[1]['message'] for c in warn.call_args_list], ['secret_refused', 'secret_failed'])


if __name__ == '__main__':
    unittest.main()
