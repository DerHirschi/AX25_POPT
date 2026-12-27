import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #11, fern_gui.md 5.2b): commands without waiting for the job id in the
Tk thread (over a network one round trip each). ui_access.core_call_result and settings core_link.call_result send
over the client's call_async with their done (failures still reach the user); plain core_call only for
FIRE_AND_FORGET (alarm.reset, chan.bell_ack - Security: never cfg.set, userdb.*, security.*). call_async refused at
once (a command of the same name and key still waiting, the limit) or a client without it: the old way."""
import unittest
from types import SimpleNamespace

from core.ui_port.async_tickets import AsyncTickets
from core.ui_port.events import UiEvents
from gui.guiMain import ui_access
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.settings import core_link
from test_gui_query_then import SlowClient

BASE = 1 << 40


class CallClient(SlowClient):
    """ call gives a job id (old way); call_async issues a ticket from its own book (5.2b) """

    def __init__(self, events, refuse_async=False):
        super().__init__(events)
        self.book = AsyncTickets(8)
        self.called, self.async_calls = [], []
        self.refuse_async = refuse_async

    def call(self, name, /, **args):
        self.called.append(name)
        return 77

    def call_async(self, name, args=None, done=None, owner=None):
        self.async_calls.append((name, dict(args or {}), done is not None, owner))
        if self.refuse_async:
            return 0
        no = self.book.new(name, done if done is not None else (lambda *_a: None), owner)
        return BASE + no if no else 0

    def poll(self):
        return self.book.poll()

    def cancel_owner(self, owner):
        self.book.cancel_owner(owner)


class Base(unittest.TestCase):
    refuse = False

    def setUp(self):
        self.events = UiEvents()
        self.client = CallClient(self.events, refuse_async=self.refuse)
        self.col = TkUiCollector(SimpleNamespace(), self.events)
        self.addCleanup(self.col.close)
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        self.col.results_of(self.client)        # the result subscription of the client (as at start-up)
        self.got = []

    def done(self, ok, error, result=None):
        self.got.append((ok, error, result))


class TestCallAsync(Base):

    def test_result_command_no_job_id(self):
        ticket = ui_access.core_call_result(self.gui, 'sound.speak', self.done, text='hi', wait=False)
        self.assertGreaterEqual(ticket, BASE)
        self.assertEqual(self.client.called, [])
        self.assertEqual(self.client.async_calls[0][:3], ('sound.speak', {'text': 'hi', 'wait': False}, True))
        self.client.book.answer(ticket - BASE, True, '', {'queued': True})
        self.col.drain()
        self.assertEqual(self.got, [(True, '', {'queued': True})])

    def test_collector_without_poll_old_way(self):
        """ R68 red full run (PRP admin download): a stand-in collector that never polls the client - a ticket's
        done would never come, so the command goes the old way over job_done """
        col = SimpleNamespace(job_waiters={}, result_waiters={}, results_of=lambda _client: True)
        gui = SimpleNamespace(ui_client=self.client, ui_collector=col)
        job = ui_access.core_call_result(gui, 'sound.speak', self.done, text='hi', wait=False)
        self.assertEqual(self.client.async_calls, [])
        self.assertEqual(self.client.called, ['sound.speak'])
        self.assertIn(job, col.result_waiters)

    def test_failure_reaches_done(self):
        ticket = ui_access.core_call_result(self.gui, 'cfg.import', self.done)
        self.client.book.answer(ticket - BASE, False, 'RESULT_UNKNOWN', None)
        self.col.drain()
        self.assertEqual(self.got, [(False, 'RESULT_UNKNOWN', None)])

    def test_settings_call_result(self):
        job, why = core_link.call_result(self.gui, 'notify.popup_take', self.done)
        self.assertGreaterEqual(job, BASE)
        self.assertEqual(why, '')
        self.assertEqual(self.client.called, [])

    def test_fire_and_forget_only_listed(self):
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), BASE)
        self.assertGreaterEqual(ui_access.core_call(self.gui, 'chan.bell_ack', ch_id=2), BASE)
        # PRIO 98 R71: its done only frees the hold-back of the same command (nothing reaches the user)
        self.assertEqual(len(self.client.async_calls), 2)
        self.assertEqual(ui_access.core_call(self.gui, 'cfg.set', area='x'), 77)     # never without done
        self.assertEqual(self.client.called, ['cfg.set'])

    def test_security_rule_in_the_list(self):
        for name in ui_access.FIRE_AND_FORGET:
            self.assertFalse(name == 'cfg.set' or name.startswith(('userdb.', 'security.')), name)

    def test_closed_window_gets_nothing(self):
        ticket = ui_access.core_call_result(self.gui, 'sound.speak', self.done, text='x', wait=False)
        ui_access.core_queries_forget(self.gui)
        self.client.book.answer(ticket - BASE, True, '', {})
        self.col.drain()
        self.assertEqual(self.got, [])


class TestRefusedGoesOldWay(Base):
    refuse = True

    def test_same_name_waiting_old_way(self):
        self.assertEqual(ui_access.core_call_result(self.gui, 'sound.speak', self.done, text='x', wait=False), 77)
        # PRIO 98 R71: an idempotent FIRE_AND_FORGET refused at once is dropped, never the waiting old way
        self.assertEqual(ui_access.core_call(self.gui, 'alarm.reset', name='dx'), 0)
        self.assertEqual(core_link.call_result(self.gui, 'notify.popup_take', self.done), (77, ''))
        self.assertEqual(self.client.called, ['sound.speak', 'notify.popup_take'])


class TestWithoutCallAsync(unittest.TestCase):

    def test_base_not_implemented_silent(self):
        from log_assert import assert_no_logs
        events = UiEvents()
        client = SlowClient(events)                 # call_async of the UiClient base: NotImplementedError
        col = TkUiCollector(SimpleNamespace(), events)
        self.addCleanup(col.close)
        gui = SimpleNamespace(ui_client=client, ui_collector=col)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(ui_access.core_call(gui, 'alarm.reset', name='dx'), 0)

    def test_old_client_as_before(self):
        events = UiEvents()
        client = SlowClient(events)
        col = TkUiCollector(SimpleNamespace(), events)
        self.addCleanup(col.close)
        gui = SimpleNamespace(ui_client=client, ui_collector=col)
        col.results_of(client)
        self.assertEqual(ui_access.core_call(gui, 'alarm.reset', name='dx'), 0)    # SlowClient.call gives 0


if __name__ == '__main__':
    unittest.main()
