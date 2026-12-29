"""core_only (KOORDINATION>GUI-215): a network admin's command the core refuses with StepUpRequired (passwords,
accounts, rights openings, security lists ...) opens the step-up dialog and is sent again once accepted (O9); closed
without, its done gets the refusal - done stays exactly once. One dialog for all refused meanwhile. Central in
ui_access (core_call_then / core_call_result, also when the 403 comes later as the answer), the security window's
link and the rights editor; without a done (core_call) the dialog comes but nothing is sent again. Ratchet: no GUI
path sends a step-up command with plain core_call. Calls MD<n>xxx. Tk part needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import re
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from gui.guiMain import ui_access
from gui.gui_classes import step_up_dialog
from tests.display_ok import display_ok

REFUSAL = 'StepUpRequired: userdb.sys_password_set: enter the password again'


class Client(UiClient):
    origin = 'net'
    client_id = 'gui-test'

    def __init__(self, refuse=1):
        self.refuse = refuse            # how many calls are refused with StepUpRequired first
        self.sent = []

    def call(self, name, **args):
        self.sent.append((name, args))
        if self.refuse:
            self.refuse -= 1
            raise CommandRefused(REFUSAL)
        return 40 + len(self.sent)


class _Asked:
    def __init__(self, shown=True):
        self.calls, self.shown = [], shown

    def __call__(self, owner, retry=None, cancel=None):
        self.calls.append((owner, retry, cancel))
        return self.shown


def owner(client):
    return SimpleNamespace(ui_client=client, ui_collector=SimpleNamespace(job_waiters={}))


class TestUiAccess(unittest.TestCase):
    def setUp(self):
        self.asked = _Asked()
        p = mock.patch.object(ui_access, 'ask_step_up', self.asked)
        p.start()
        self.addCleanup(p.stop)

    def test_call_then_asks_and_sends_again(self):
        client, done = Client(), []
        win = owner(client)
        job = ui_access.core_call_then(win, 'userdb.sys_password_set', lambda *a: done.append(a), call='MD2ABC')
        self.assertEqual(job, ui_access.STEP_UP_PENDING)
        self.assertEqual(done, [])
        _owner, retry, _cancel = self.asked.calls[0]
        retry()                                                       # accepted: the same command again
        self.assertEqual(client.sent, [('userdb.sys_password_set', {'call': 'MD2ABC'})] * 2)
        waiters = win.ui_collector.job_waiters
        self.assertEqual(list(waiters), [42])
        waiters[42](True, '')
        self.assertEqual(done, [(True, '')])

    def test_cancel_gives_done_the_refusal_once(self):
        client, done = Client(), []
        ui_access.core_call_then(owner(client), 'userdb.sys_password_set', lambda *a: done.append(a), call='MD2ABC')
        self.asked.calls[0][2]()
        self.assertEqual(len(done), 1)
        self.assertFalse(done[0][0])
        self.assertTrue(ui_access.needs_step_up(done[0][1]))
        self.assertEqual(len(client.sent), 1)

    def test_no_dialog_refused_as_before(self):
        self.asked.shown = False
        done = []
        self.assertEqual(ui_access.core_call_then(owner(Client()), 'userdb.sys_password_set',
                                                  lambda *a: done.append(a), call='MD2ABC'), 0)
        self.assertEqual(done, [])                                    # 0: done never (the contract)

    def test_plain_call_asks_but_sends_nothing_again(self):
        client = Client()
        self.assertEqual(ui_access.core_call(owner(client), 'security.unban', ip='192.0.2.7'), 0)
        self.assertEqual(self.asked.calls[0][1:], (None, None))
        self.assertEqual(len(client.sent), 1)

    def test_later_refusal_in_the_answer(self):
        """ over the net the 403 may come as the answer: the dialog then too, a plain error goes through """
        client, done = Client(refuse=0), []
        win = owner(client)
        ui_access.core_call_then(win, 'userdb.sys_password_set', lambda *a: done.append(a), call='MD2ABC')
        guarded = win.ui_collector.job_waiters[41]
        guarded(False, REFUSAL)
        self.assertEqual((done, len(self.asked.calls)), ([], 1))
        self.asked.calls[0][1]()                                      # accepted: sent again
        self.assertEqual(len(client.sent), 2)
        win.ui_collector.job_waiters[42](False, 'StaleVersion: x')
        self.assertEqual(done, [(False, 'StaleVersion: x')])

    def test_other_refusal_untouched(self):
        client, done = Client(refuse=0), []

        def refuse(name, **args):
            raise CommandRefused('userdb.sys_password_set: role')
        client.call = refuse
        self.assertEqual(ui_access.core_call_then(owner(client), 'x', lambda *a: done.append(a)), 0)
        self.assertEqual(self.asked.calls, [])

    def test_call_result_over_call_async(self):
        client, done = Client(refuse=0), []

        def call_async(name, args=None, done=None, owner=None):
            raise CommandRefused(REFUSAL)
        client.call_async = call_async
        win = owner(client)
        win.ui_collector.poll_client = None
        win.ui_collector.result_waiters = {}
        win.ui_collector.results_of = lambda c: True
        got = ui_access.core_call_result(win, 'security.incoming_set', lambda *a: done.append(a), mode='open')
        self.assertEqual(got, ui_access.STEP_UP_PENDING)
        self.asked.calls[0][2]()
        self.assertEqual(done[0][0], False)
        self.assertEqual(len(done[0]), 3)


class TestSecurityLink(unittest.TestCase):
    def test_refused_then_sent_again(self):
        from gui.security.core_link import SecurityLink
        client = Client(refuse=2)
        client.subscribe = lambda *a, **k: SimpleNamespace(drain=lambda: None)
        link = SecurityLink(client)
        asked = _Asked()
        with mock.patch.object(ui_access, 'ask_step_up', asked):
            self.assertTrue(link._send('security.unban', lambda *a: None, 'call', {'ip': '192.0.2.7'}) is False)
            link.window = object()
            self.assertTrue(link._send('security.unban', lambda *a: None, 'call', {'ip': '192.0.2.7'}))
        asked.calls[0][1]()
        self.assertEqual(len(client.sent), 3)
        self.assertIn(41 + 2, link._waits)


class TestRightsEditor(unittest.TestCase):
    def test_command_again_with_its_hold(self):
        from gui.guiRightLevelEditor import FacadeWriter
        client = Client()
        errors = []
        with mock.patch('gui.guiRightLevelEditor.subscribe_or_none', return_value=None):
            writer = FacadeWriter(client, SimpleNamespace(), errors.append)
        writer.window = object()
        asked = _Asked()
        with mock.patch.object(ui_access, 'ask_step_up', asked):
            writer.command('rights.block_list_set', hold_area='glb_rights', blocked=['MD2ABC'])
        self.assertEqual((errors, writer._holds), ([], {}))
        asked.calls[0][1]()
        self.assertEqual(writer._holds, {42: 'glb_rights'})
        asked.calls[0][2]()                                          # (cancel of another one) says the refusal
        self.assertTrue(errors and 'StepUpRequired' in errors[0])

    def test_without_window_as_before(self):
        from gui.guiRightLevelEditor import FacadeWriter
        errors = []
        with mock.patch('gui.guiRightLevelEditor.subscribe_or_none', return_value=None):
            writer = FacadeWriter(Client(), SimpleNamespace(), errors.append)
        writer.command('rights.block_list_set', blocked=[])
        self.assertEqual(len(errors), 1)


class TestSettingsCallResult(unittest.TestCase):
    """ gui/settings/core_link.call_result (prp.ui_key_set / _remove): its own synchronous way """

    def test_refused_then_again_and_guarded(self):
        from gui.settings import core_link
        client, done = Client(), []
        win = owner(client)
        win.ui_collector.result_waiters = {}
        win.ui_collector.results_of = lambda c: True
        asked = _Asked()
        with mock.patch.object(ui_access, 'ask_step_up', asked):
            got = core_link.call_result(win, 'prp.ui_key_set', lambda *a: done.append(a), own='MD2ABC')
            self.assertEqual(got, (ui_access.STEP_UP_PENDING, ''))
            self.assertIs(asked.calls[0][0], win)
            asked.calls[0][1]()                                       # accepted: sent again
            self.assertEqual(list(win.ui_collector.result_waiters), [42])
            win.ui_collector.result_waiters[42](False, REFUSAL, None)   # a later 403: the dialog again
        self.assertEqual((done, len(asked.calls)), ([], 2))
        asked.calls[1][2]()
        self.assertEqual(done, [(False, REFUSAL, None)])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOneDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.addCleanup(setattr, step_up_dialog, '_OPEN', None)
        step_up_dialog._OPEN = None

    def test_two_refusals_one_dialog(self):
        log = []
        for i in (1, 2):
            self.assertTrue(step_up_dialog.ask(self.root, lambda i=i: log.append(('again', i)),
                                               lambda i=i: log.append(('cancel', i))))
        dialogs = [w for w in self.root.winfo_children() if isinstance(w, step_up_dialog.StepUpDialog)]
        self.assertEqual(len(dialogs), 1)
        dialogs[0]._accepted = True
        dialogs[0].destroy()
        self.assertEqual(log, [('again', 1), ('again', 2)])
        self.assertIsNone(step_up_dialog._OPEN)

    def test_closed_without_cancels_each(self):
        log = []
        step_up_dialog.ask(self.root, lambda: log.append('again'), lambda: log.append('cancel'))
        step_up_dialog.ask(self.root, lambda: log.append('again'), lambda: log.append('cancel'))
        step_up_dialog._OPEN.destroy()
        self.assertEqual(log, ['cancel', 'cancel'])

    def test_main_gui_object_shows_it_on_main_win(self):
        main = SimpleNamespace(ui_client=Client(), main_win=self.root)
        self.assertTrue(step_up_dialog.ask(main, lambda: None))
        self.assertIs(step_up_dialog._OPEN.master, self.root)
        step_up_dialog._OPEN.destroy()

    def test_no_window_no_dialog(self):
        self.assertFalse(step_up_dialog.ask(SimpleNamespace(), lambda: None))


class TestRatchet(unittest.TestCase):
    def test_no_step_up_command_over_plain_core_call(self):
        from core.ui_port.net_admin import STEP_UP
        names = sorted(STEP_UP)
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui')
        bad = []
        plain = re.compile(r"\bcore_call\(\s*[^,]+,\s*'([a-z0-9_.]+)'")
        for base, _dirs, files in os.walk(root):
            for fname in files:
                if not fname.endswith('.py'):
                    continue
                path = os.path.join(base, fname)
                with open(path, encoding='utf-8') as f:
                    for no, line in enumerate(f, 1):
                        for m in plain.finditer(line):
                            if m.group(1) in names or m.group(1).startswith('security.'):
                                bad.append(f'{os.path.relpath(path, root)}:{no} {m.group(1)}')
        self.assertEqual(bad, [])
        self.assertIn('userdb.sys_password_set', names)               # the list is the core's own


if __name__ == '__main__':
    unittest.main()
